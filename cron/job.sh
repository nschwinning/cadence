#!/bin/sh
# Runs one scheduled job: POSTs its backend endpoint and logs a start line and an
# ok/FAIL line with the HTTP status and duration.
# Usage: job.sh <name> <path under /api/v1> <time limit in seconds>

# busybox crond discards job output; write to crond's (PID 1) stdout, the container log.
exec >>/proc/1/fd/1 2>&1
set -u

name=$1
path=$2
max=$3
base=${CRON_BASE_URL:-http://backend:8000/api/v1}

now() { date +%Y-%m-%dT%H:%M:%S%z; }

started=$(date +%s)
request_id="cron-$name-$started"
body="/tmp/job-$name.body"
err="/tmp/job-$name.err"

echo "$(now) job=$name start request_id=$request_id"

status=$(curl -sS -o "$body" -w '%{http_code}' --max-time "$max" -X POST \
  -H @/tmp/cron.headers -H "X-Request-ID: $request_id" \
  "$base$path" 2>"$err")
rc=$?
duration=$(( $(date +%s) - started ))

if [ "$rc" -eq 0 ] && [ "$status" -ge 200 ] && [ "$status" -lt 300 ]; then
  echo "$(now) job=$name ok status=$status duration=${duration}s"
  exit 0
fi

if [ "$rc" -eq 28 ]; then
  status=timeout
fi
if [ "$rc" -ne 0 ]; then
  detail=$(head -c 200 "$err" | tr '\n' ' ')
else
  detail=$(head -c 200 "$body" | tr '\n' ' ')
fi
echo "$(now) job=$name FAIL status=$status duration=${duration}s detail=$detail"
exit 1
