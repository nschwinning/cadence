#!/usr/bin/env python3
"""Analyse a Cadence database dump and print a Markdown health report.

Restores the dump into a throwaway Postgres container (no published port, so it never
touches a running Cadence database), runs a fixed set of read-only checks and removes
the container again. Needs only Docker and Python 3.10+.

    scripts/analyse-dump.py cadence-qa-2026-12-22.dump
    scripts/analyse-dump.py cadence-qa-2026-12-22.dump --days 7 --out /tmp/qa-report.md
    scripts/analyse-dump.py cadence-qa-2026-12-22.dump --keep   # leave it up for ad-hoc SQL

The report holds real portfolio data: keep it out of the repository.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

CONTAINER = "cadence-dump-analysis"
DB_USER = "cadence"
DB_NAME = "cadence"
REPO_ROOT = Path(__file__).resolve().parent.parent
FALLBACK_IMAGE = "postgres:16-alpine"


@dataclass
class Check:
    title: str
    hint: str
    sql: str
    requires: list[str] = field(default_factory=list)


# `{ref}` is the dump's latest activity time and `{days}` the look-back window, so a
# dump analysed a week after it was taken still reports on its own last N days.
CHECKS: list[tuple[str, list[Check]]] = [
    (
        "AI portfolios",
        [
            Check(
                "Configuration",
                "Which signals and guardrails each portfolio runs with.",
                """
select left(s.id::text,8) id, left(p.name,28) portfolio, s.status,
  s.archived_at is not null archived, s.allocated_capital capital, s.model, s.benchmark,
  s.schedule_mode schedule, s.stop_loss_enabled stop_loss, s.risk_guardrails_enabled guardrails,
  to_jsonb(s)->>'churn_control_enabled' churn_ctl, s.learning_feedback_enabled learning,
  s.use_technical_indicators ti, s.use_price_ml ml, s.use_news_sentiment news,
  s.use_fundamentals fund, s.metadata->>'asset_scope' scope, s.created_at::date created
from paper_trading_sessions s join portfolios p on p.id = s.portfolio_id
order by s.created_at""",
            ),
            Check(
                "Performance since the first snapshot",
                "ret_pct counts added capital as invested; compare with bench_pct over the same "
                "dates. A high cash share means capital sits idle.",
                """
with s as (
  select session_id, snapshot_date d, total_value v, cash_value c from session_value_snapshots),
r as (select s.*, max(v) over (partition by session_id order by d) peak from s),
agg as (
  select session_id, min(d) d0, max(d) d1, count(*) n,
    min(v / nullif(peak, 0) - 1) mdd, avg(c / nullif(v, 0)) avg_cash
  from r group by 1),
e as (
  select a.*,
    (select v from s where s.session_id = a.session_id and d = a.d0) v0,
    (select v from s where s.session_id = a.session_id and d = a.d1) v1,
    (select c from s where s.session_id = a.session_id and d = a.d1) c1,
    coalesce((select sum(amount) from session_capital_events ce
              where ce.session_id = a.session_id and ce.effective_date > a.d0), 0) added
  from agg a)
select left(e.session_id::text,8) id, left(po.name,28) portfolio, p.status, e.d0 first, e.d1 last,
  e.n snaps, round(e.v0) start_value, round(e.added) added, round(e.v1) value,
  round(((e.v1 / nullif(e.v0 + e.added, 0) - 1) * 100)::numeric, 1) ret_pct,
  round(((b1.close / nullif(b0.close, 0) - 1) * 100)::numeric, 1) bench_pct,
  round((e.mdd * 100)::numeric, 1) max_dd_pct,
  round((e.avg_cash * 100)::numeric, 1) avg_cash_pct,
  round((e.c1 / nullif(e.v1, 0) * 100)::numeric, 1) cash_now_pct
from e
join paper_trading_sessions p on p.id = e.session_id
join portfolios po on po.id = p.portfolio_id
left join lateral (select close from benchmark_prices
  where benchmark = p.benchmark and price_date <= e.d0 order by price_date desc limit 1) b0 on true
left join lateral (select close from benchmark_prices
  where benchmark = p.benchmark and price_date <= e.d1 order by price_date desc limit 1) b1 on true
order by p.created_at""",
                requires=["session_capital_events"],
            ),
            Check(
                "Current holdings of active portfolios by asset class",
                "'(not in universe)' or unexpected tickers (e.g. CASH) point at agent mistakes.",
                """
select left(sp.session_id::text,8) id, coalesce(a.category, '(not in universe)') category,
  count(*) positions, round(sum(sp.quantity * sp.avg_cost)) cost,
  left(string_agg(sp.ticker, ',' order by sp.quantity * sp.avg_cost desc), 90) tickers
from session_positions sp
join paper_trading_sessions p on p.id = sp.session_id
left join assets a on a.ticker = sp.ticker
where p.status = 'active'
group by 1, 2 order by 1, 2""",
            ),
            Check(
                "Held tickers without a recent price",
                "A held ticker whose last close is older than the newest close in the table.",
                """
with latest as (select max(date) d from price_history)
select sp.ticker, count(distinct sp.session_id) portfolios, max(ph.date) last_close
from session_positions sp
left join assets a on a.ticker = sp.ticker
left join price_history ph on ph.asset_id = a.id
group by 1
having max(ph.date) is null or max(ph.date) < (select d from latest) - 3
order by 1""",
            ),
            Check(
                "Trading activity",
                "turnover_x = traded notional / capital. High turnover, many trades per day or "
                "many trades under $100 signal churn.",
                """
select left(t.session_id::text,8) id, count(*) trades,
  count(*) filter (where t.executed_at > '{ref}'::timestamptz - interval '{days} days') last_n_days,
  count(distinct t.executed_at::date) trade_days,
  round(count(*)::numeric / nullif(count(distinct t.executed_at::date), 0), 1) per_day,
  round(sum(t.notional)) notional,
  round((sum(t.notional) / nullif(max(p.allocated_capital), 0))::numeric, 1) turnover_x,
  round(100.0 * avg((t.notional < 100)::int)) pct_under_100,
  round(sum(t.fee)::numeric, 2) fees, max(t.executed_at)::date last_trade
from paper_trades t join paper_trading_sessions p on p.id = t.session_id
group by 1 order by min(t.executed_at)""",
            ),
            Check(
                "Trade order status",
                "Many 'pending' or 'submitted' rows long after the fact mean reconciliation "
                "is not running.",
                """
select coalesce(order_status, '(none)') order_status, count(*),
  min(executed_at)::date first, max(executed_at)::date last
from paper_trades group by 1 order by 2 desc""",
            ),
            Check(
                "Holding periods of closed positions",
                "Short median holds with a low win rate mean the agent trades noise.",
                """
select left(session_id::text,8) id, count(*) closed,
  round(avg(holding_days), 1) avg_hold_days,
  percentile_cont(0.5) within group (order by holding_days) median_hold_days,
  sum((holding_days <= 1)::int) held_1d_or_less,
  round(100.0 * avg((realized_pnl > 0)::int)) win_pct,
  round(sum(realized_pnl)) realized_pnl,
  round((avg(return_pct) * 100)::numeric, 2) avg_return_pct
from closed_positions group by 1 order by 1""",
            ),
            Check(
                "Most re-traded tickers",
                "Repeated round trips in the same ticker.",
                """
select left(session_id::text,8) id, ticker, count(*) round_trips, round(sum(realized_pnl)) pnl
from closed_positions group by 1, 2 having count(*) > 2 order by 3 desc limit 12""",
            ),
        ],
    ),
    (
        "AI runs (last {days} days)",
        [
            Check(
                "Runs by type and status",
                "Every scheduled portfolio should show completed rebalances; failed or partial "
                "runs are listed below.",
                """
select event_type, status, count(*), round(avg(duration_ms) / 1000.0) avg_seconds,
  max(created_at)::date last
from ai_portfolio_events
where created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1, 2 order by 1, 2""",
            ),
            Check(
                "Failed, partial and skipped runs",
                "",
                """
select left(coalesce(regexp_replace(error, '\\s+', ' ', 'g'), '(no error text)'), 110) error,
  status, count(*),
  max(created_at)::date last
from ai_portfolio_events
where status in ('partial', 'failed', 'skipped')
  and created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1, 2 order by 3 desc limit 15""",
            ),
            Check(
                "Trades the agent wanted but that did not execute",
                "'No price', 'would exceed' or refused sells repeat until fixed.",
                """
select left(regexp_replace(coalesce(t->>'reason', '?'), '[0-9]+(\\.[0-9]+)?', 'N', 'g'), 80) reason,
  count(*),
  left(string_agg(distinct t->>'ticker', ','), 60) tickers, max(e.created_at)::date last
from ai_portfolio_events e,
  jsonb_array_elements(case jsonb_typeof(e.run_stats->'trades')
                       when 'array' then e.run_stats->'trades' else '[]'::jsonb end) t
where (t->>'executed')::boolean is not true
  and e.created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1 order by 2 desc limit 15""",
            ),
            Check(
                "Learning snapshots",
                "Portfolios with learning on should get one snapshot per trading day.",
                """
select left(p.id::text,8) id, p.learning_feedback_enabled learning, count(d.id) snapshots,
  count(d.id) filter (where d.run_date > '{ref}'::date - {days}) last_n_days, max(d.run_date) last
from paper_trading_sessions p left join session_daily_run_snapshots d on d.session_id = p.id
where p.status = 'active' group by 1, 2 order by 1""",
            ),
        ],
    ),
    (
        "Strategy bots",
        [
            Check(
                "Bots",
                "Value is the latest daily snapshot. Finished bots have their capital returned.",
                """
with last as (
  select distinct on (bot_session_id) bot_session_id, total_value
  from bot_value_snapshots order by bot_session_id, snapshot_date desc)
select left(b.id::text,8) id, b.strategy_key, coalesce(b.preset_key, '-') preset, b.origin,
  left(coalesce(b.orchestrator_id::text, ''), 8) orch, b.status,
  b.capital_returned_at is not null finished, b.allocated_capital capital,
  round(coalesce(l.total_value, b.cash)) value,
  round(((coalesce(l.total_value, b.cash) / nullif(b.allocated_capital, 0) - 1) * 100)::numeric, 1) ret_pct,
  round(b.realised_pnl::numeric) realised, b.total_trades trades,
  (select count(*) from bot_positions bp where bp.bot_session_id = b.id) open_pos,
  b.created_at::date created, coalesce(b.stopped_at::date::text, '') stopped,
  coalesce(b.stop_reason, '') stop_reason
from bot_sessions b left join last l on l.bot_session_id = b.id
where b.archived_at is null
order by b.status, b.created_at""",
            ),
            Check(
                "Active bots without a trade in the last {days} days",
                "Idle capital. Orchestrator bots should be retired by idle retirement.",
                """
select left(b.id::text,8) id, b.strategy_key, b.origin, b.created_at::date created,
  max(t.created_at)::date last_trade, b.allocated_capital capital,
  left((select string_agg(s.ticker, ',') from bot_symbols s where s.bot_session_id = b.id), 60) tickers
from bot_sessions b left join bot_trades t on t.bot_session_id = b.id
where b.status = 'active'
group by b.id
having coalesce(max(t.created_at), b.created_at) < '{ref}'::timestamptz - interval '{days} days'
order by 4""",
            ),
            Check(
                "Bots with failures",
                "",
                """
select left(id::text,8) id, strategy_key, status, consecutive_failures,
  last_failure_at::date last_failure, left(coalesce(last_failure_error, ''), 100) error
from bot_sessions where last_failure_at is not null
order by last_failure_at desc limit 15""",
            ),
            Check(
                "Bot ticks (last {days} days)",
                "Failed or erroring ticks; ticks should run every few minutes while the market "
                "is open.",
                """
select ran_at::date as day, count(*) ticks, sum(market_open::int) market_open,
  sum(processed) processed, sum(failed) failed, sum(flattened) flattened,
  sum(reconciled) reconciled, count(error) errors
from bot_tick_runs where ran_at > '{ref}'::timestamptz - interval '{days} days'
group by 1 order by 1 desc""",
                requires=["bot_tick_runs"],
            ),
            Check(
                "Bot decision outcomes (last {days} days)",
                "Repeated 'rejected' or 'exit_blocked' outcomes need a look.",
                """
select kv.key outcome, sum(kv.value::int) count
from bot_tick_decisions d, jsonb_each_text(d.outcome_counts) kv
where d.ticked_at > '{ref}'::timestamptz - interval '{days} days'
group by 1 order by 2 desc""",
                requires=["bot_tick_decisions"],
            ),
        ],
    ),
    (
        "Orchestrators",
        [
            Check(
                "Orchestrators",
                "",
                """
select left(o.id::text,8) id, left(coalesce(o.label, ''), 24) label, o.status, o.capital,
  round(o.free_capital) free_capital, o.max_parallel_bots max_bots, o.cadence, o.model,
  (select count(*) from bot_sessions b where b.orchestrator_id = o.id and b.status = 'active') active,
  (select count(*) from bot_sessions b where b.orchestrator_id = o.id and b.capital_returned_at is not null) finished,
  o.created_at::date created
from bot_orchestrators o where o.archived_at is null order by o.created_at""",
            ),
            Check(
                "Decision runs (last {days} days)",
                "",
                """
select left(orchestrator_id::text,8) id, status, count(*) runs,
  sum(case jsonb_typeof(applied) when 'array' then jsonb_array_length(applied) else 0 end) applied,
  sum(case jsonb_typeof(rejected) when 'array' then jsonb_array_length(rejected) else 0 end) rejected,
  round(avg(duration_ms) / 1000.0) avg_seconds, max(created_at)::date last
from bot_orchestrator_runs where created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1, 2 order by 1, 2""",
            ),
            Check(
                "Rejected orchestrator actions (last {days} days)",
                "",
                """
select left(coalesce(r->>'reason', r::text), 110) reason, count(*)
from bot_orchestrator_runs o,
  jsonb_array_elements(case jsonb_typeof(o.rejected) when 'array' then o.rejected else '[]'::jsonb end) r
where o.created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1 order by 2 desc limit 10""",
            ),
        ],
    ),
    (
        "Broker orders",
        [
            Check(
                "Unbooked orders",
                "'refused' and 'not_submitted' are final. 'intent' or 'submitted' older than "
                "a day are stuck.",
                """
select owner_kind, state, coalesce(broker_status, '-') broker_status, count(*),
  min(created_at)::date first, max(created_at)::date last
from broker_orders where booked_at is null group by 1, 2, 3 order by 1, 4 desc""",
            ),
            Check(
                "Stuck orders",
                "",
                """
select left(id::text,8) id, owner_kind, left(owner_id::text,8) owner, ticker, side, quantity,
  state, coalesce(broker_status, '-') broker_status, created_at
from broker_orders
where booked_at is null and state in ('intent', 'submitted')
  and created_at < '{ref}'::timestamptz - interval '1 day'
order by created_at limit 20""",
            ),
            Check(
                "Refused orders (last {days} days)",
                "Usually the shared account holds less than the owner thinks it does.",
                """
select owner_kind, left(owner_id::text,8) owner, ticker, side, count(*),
  min(created_at)::date first, max(created_at)::date last,
  left((array_agg(error order by created_at desc))[1], 70) latest_error
from broker_orders
where state = 'refused' and created_at > '{ref}'::timestamptz - interval '{days} days'
group by 1, 2, 3, 4 order by 5 desc limit 15""",
            ),
        ],
    ),
    (
        "Asset universe",
        [
            Check(
                "Universe",
                "",
                """
select category, count(*) assets, sum(is_eligible::int) eligible from assets group by 1 order by 1""",
            ),
            Check(
                "Eligible assets with stale or missing prices",
                "",
                """
with latest as (select max(date) d from price_history)
select a.ticker, a.category, a.alpaca_symbol, max(ph.date) last_close
from assets a left join price_history ph on ph.asset_id = a.id
where a.is_eligible
group by a.id
having max(ph.date) is null or max(ph.date) < (select d from latest) - 3
order by 1 limit 30""",
            ),
        ],
    ),
]

# Latest row per data source: a source that stops advancing is a job that stopped running.
FRESHNESS = [
    ("price_history", "date", "daily prices"),
    ("benchmark_prices", "price_date", "benchmark closes"),
    ("session_value_snapshots", "snapshot_date", "portfolio daily snapshots"),
    ("session_daily_run_snapshots", "run_date", "learning snapshots"),
    ("ai_portfolio_events", "created_at", "AI portfolio runs"),
    ("bot_value_snapshots", "snapshot_date", "bot daily snapshots"),
    ("bot_tick_runs", "ran_at", "bot ticks"),
    ("bot_orchestrator_runs", "created_at", "orchestrator runs"),
    ("broker_orders", "created_at", "broker orders"),
    ("technical_indicator_run", "created_at", "technical indicator runs"),
    ("price_ml_signal", "computed_at", "price-ML signals"),
]
REF_SOURCES = {
    "ai_portfolio_events": "created_at",
    "broker_orders": "created_at",
    "bot_tick_runs": "ran_at",
    "bot_orchestrator_runs": "created_at",
}


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=False, **kwargs)


def psql(sql: str, *, tuples_only: bool = False) -> tuple[bool, str]:
    cmd = [
        "docker",
        "exec",
        "-i",
        CONTAINER,
        "psql",
        "-X",
        "-U",
        DB_USER,
        "-d",
        DB_NAME,
        "-v",
        "ON_ERROR_STOP=1",
        "-P",
        "pager=off",
        "-P",
        "footer=off",
    ]
    if tuples_only:
        cmd.append("-At")
    result = run(cmd, input=sql)
    if result.returncode != 0:
        return False, result.stderr.strip()
    return True, result.stdout.rstrip()


def postgres_image() -> str:
    compose = REPO_ROOT / "docker-compose.yml"
    if compose.exists():
        match = re.search(r"^\s*image:\s*(postgres:\S+)", compose.read_text(), re.MULTILINE)
        if match:
            return match.group(1)
    return FALLBACK_IMAGE


def ensure_docker() -> None:
    if run(["docker", "info"]).returncode != 0:
        sys.exit("Docker is not running.")
    if run(["docker", "inspect", CONTAINER]).returncode == 0:
        sys.exit(f"Container {CONTAINER} already exists. Remove it with: docker rm -f {CONTAINER}")


def start_container(image: str) -> None:
    started = run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            CONTAINER,
            "-e",
            f"POSTGRES_USER={DB_USER}",
            "-e",
            "POSTGRES_PASSWORD=analysis",
            "-e",
            f"POSTGRES_DB={DB_NAME}",
            image,
        ]
    )
    if started.returncode != 0:
        sys.exit(f"Could not start Postgres: {started.stderr.strip()}")
    for _ in range(60):
        # The image's init script restarts the server once; wait for a real query to work.
        if psql("select 1", tuples_only=True)[0]:
            return
        time.sleep(1)
    sys.exit("Postgres did not become ready within 60 seconds.")


def restore(dump: Path) -> list[str]:
    with dump.open("rb") as fh:
        custom_format = fh.read(5) == b"PGDMP"
    cmd = ["docker", "exec", "-i", CONTAINER]
    if custom_format:
        cmd += ["pg_restore", "-U", DB_USER, "-d", DB_NAME, "--no-owner", "--no-privileges"]
    else:
        cmd += ["psql", "-X", "-q", "-U", DB_USER, "-d", DB_NAME]
    with dump.open("rb") as fh:
        result = subprocess.run(cmd, stdin=fh, capture_output=True, check=False)
    errors = [
        line
        for line in result.stderr.decode(errors="replace").splitlines()
        if "error" in line.lower()
    ]
    psql("analyze")
    return errors


def existing_tables() -> set[str]:
    ok, out = psql(
        "select table_name from information_schema.tables where table_schema = 'public'",
        tuples_only=True,
    )
    return set(out.splitlines()) if ok else set()


def reference_time(tables: set[str]) -> str:
    parts = [
        f"select max({column}) t from {table}"
        for table, column in REF_SOURCES.items()
        if table in tables
    ]
    if not parts:
        return datetime.now().astimezone().isoformat()
    ok, out = psql(f"select max(t) from ({' union all '.join(parts)}) x", tuples_only=True)
    return out if ok and out else datetime.now().astimezone().isoformat()


def overview(dump: Path, tables: set[str], ref: str, restore_errors: list[str]) -> list[str]:
    lines = [f"# Cadence dump report: {dump.name}", ""]
    _, version = psql("select version_num from alembic_version", tuples_only=True)
    lines += [
        f"- Migration: `{version or 'unknown'}`",
        f"- Latest activity in the dump: {ref[:16]}",
        f"- Report generated: {datetime.now().astimezone():%Y-%m-%d %H:%M}",
    ]
    if restore_errors:
        lines.append(
            f"- Restore reported {len(restore_errors)} error line(s); first: "
            f"`{restore_errors[0][:160]}`"
        )
    lines += [
        "",
        "## Data freshness",
        "",
        "A source that stops advancing usually means its scheduled job stopped.",
        "",
    ]
    rows = []
    for table, column, label in FRESHNESS:
        if table not in tables:
            continue
        ok, latest = psql(f"select max({column})::text, count(*) from {table}", tuples_only=True)
        last, _, count = latest.partition("|") if ok else ("query failed", "", "")
        rows.append(f"| {label} | `{table}` | {last[:16] or '-'} | {count} |")
    lines += ["| Data | Table | Latest | Rows |", "|---|---|---|---|", *rows, ""]
    return lines


def report(tables: set[str], ref: str, days: int) -> list[str]:
    lines: list[str] = []
    for section, checks in CHECKS:
        lines += [f"## {section.format(days=days)}", ""]
        for check in checks:
            lines += [f"### {check.title.format(days=days)}", ""]
            if check.hint:
                lines += [check.hint, ""]
            missing = [t for t in check.requires if t not in tables]
            if missing:
                lines += [f"_Skipped: table {', '.join(missing)} is not in this dump._", ""]
                continue
            ok, out = psql(check.sql.format(ref=ref, days=days))
            if not ok:
                lines += [f"_Query failed (schema may differ): {out.splitlines()[0]}_", ""]
            elif not out.strip() or re.fullmatch(r"[^\n]*\n[-+]+", out.strip()):
                lines += ["_None._", ""]
            else:
                lines += ["```", out, "```", ""]
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dump", type=Path, help="pg_dump file (custom format or plain SQL)")
    parser.add_argument(
        "--days", type=int, default=14, help="look-back window for recent activity (default 14)"
    )
    parser.add_argument("--out", type=Path, help="also write the report to this file")
    parser.add_argument(
        "--keep", action="store_true", help="leave the container running for ad-hoc queries"
    )
    args = parser.parse_args()

    if not args.dump.is_file():
        sys.exit(f"No such file: {args.dump}")
    if args.out and args.out.resolve().is_relative_to(REPO_ROOT):
        print(f"Note: {args.out} is inside the repository; do not commit it.", file=sys.stderr)

    ensure_docker()
    print(f"Restoring {args.dump.name} into a scratch container...", file=sys.stderr)
    try:
        start_container(postgres_image())
        restore_errors = restore(args.dump)
        tables = existing_tables()
        if "alembic_version" not in tables:
            sys.exit("The restored database has no Cadence tables. Is this a Cadence dump?")
        ref = reference_time(tables)
        text = "\n".join(
            overview(args.dump, tables, ref, restore_errors) + report(tables, ref, args.days)
        )
        print(text)
        if args.out:
            args.out.write_text(text + "\n")
            print(f"Report written to {args.out}", file=sys.stderr)
    finally:
        if args.keep:
            print(
                f"\nContainer kept. Query it with:\n"
                f"  docker exec -it {CONTAINER} psql -U {DB_USER} -d {DB_NAME}\n"
                f"Remove it with:\n  docker stop {CONTAINER}",
                file=sys.stderr,
            )
        else:
            run(["docker", "stop", CONTAINER])


if __name__ == "__main__":
    main()
