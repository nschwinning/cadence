#!/bin/sh
# Scheduler sidecar: builds the crontab from the job table below and runs busybox
# crond as PID 1, so cron/job.sh can write each job's lines to the container log.
set -eu

apk add --no-cache curl tzdata >/dev/null
cp "/usr/share/zoneinfo/${TZ}" /etc/localtime 2>/dev/null || true

# The token goes into a header file read by curl, so it never shows in a process list.
umask 077
printf 'X-Cron-Token: %s\n' "${REBALANCE_CRON_TOKEN:-}" > /tmp/cron.headers
umask 022

# name | schedule variable (set in docker-compose.yml) | endpoint under /api/v1 | time limit (s)
JOBS='
rebalance|REBALANCE_SCHEDULE|/ai-portfolio/rebalance-daily|1800
crypto-rebalance|CRYPTO_REBALANCE_SCHEDULE|/ai-portfolio/rebalance-crypto-daily|1800
benchmark|BENCHMARK_SCHEDULE|/ai-portfolio/fetch-benchmarks|900
snapshot|SNAPSHOT_SCHEDULE|/ai-portfolio/snapshot-daily|900
indicators|INDICATORS_SCHEDULE|/technical-indicators/runs|900
price-ml|PRICE_ML_SCHEDULE|/price-ml/refresh|3600
fundamentals|FUNDAMENTALS_SCHEDULE|/assets/fundamentals/refresh|3600
bot-tick|BOT_TICK_SCHEDULE|/bots/tick|280
bot-snapshot|BOT_SNAPSHOT_SCHEDULE|/bots/snapshot-daily|900
orchestrator|ORCHESTRATOR_SCHEDULE|/bot-orchestrators/run-due|900
stop-loss|STOP_LOSS_SCHEDULE|/ai-portfolio/scan-stop-losses|280
reconcile|RECONCILE_SCHEDULE|/ai-portfolio/reconcile-daily|900
learning-snapshot|LEARNING_SNAPSHOT_SCHEDULE|/ai-portfolio/daily-run-snapshot|900
savings-plan|SAVINGS_PLAN_SCHEDULE|/savings-plans/book-due|900
watchlist-update|WATCHLIST_UPDATE_SCHEDULE|/watchlist/update-due|1800
universe-update|UNIVERSE_UPDATE_SCHEDULE|/universe/update-due|1800
'

# Schedules contain `*`; keep the shell from expanding them as file names.
set -f
: > /etc/crontabs/root
echo "$JOBS" | while IFS='|' read -r name var path max; do
  [ -n "$name" ] || continue
  eval "schedule=\${$var}"
  echo "$schedule sh /cron/job.sh $name $path $max" >> /etc/crontabs/root
  echo "cron: scheduled $name [$schedule] -> $path (limit ${max}s)"
done

exec crond -f -l 8
