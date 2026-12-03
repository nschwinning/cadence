"""Every cron-token endpoint must actually be scheduled by the compose cron sidecar.

Cron jobs are endpoints plus a crontab line in ``docker-compose.yml``; tests only ever
call the endpoint, so a job whose crontab line is forgotten passes CI yet never runs.
"""

from __future__ import annotations

import re
from pathlib import Path

from cadence.api.app import app

_COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"
_API_PREFIX = "/api/v1"


def _cron_endpoints() -> set[str]:
    """Paths of routes guarded by ``require_valid_cron_token`` (its header param)."""
    found: set[str] = set()
    for path, operations in app.openapi()["paths"].items():
        for operation in operations.values():
            params = operation.get("parameters", [])
            if any(
                p.get("in") == "header" and p.get("name", "").lower() == "x-cron-token"
                for p in params
            ):
                found.add(path.removeprefix(_API_PREFIX))
    return found


def _scheduled_endpoints() -> set[str]:
    """Endpoints whose generated trigger script is also registered in the crontab."""
    text = _COMPOSE.read_text()
    scripts = re.findall(r"\$\$B(/[\w/-]+) >/dev/null'\s*>\s*/usr/local/bin/([\w-]+\.sh)", text)
    in_crontab = set(re.findall(r'/usr/local/bin/([\w-]+\.sh)\\" >>? /etc/crontabs/root', text))
    return {endpoint for endpoint, script in scripts if script in in_crontab}


def test_cron_endpoints_are_discovered() -> None:
    endpoints = _cron_endpoints()
    assert "/ai-portfolio/rebalance-daily" in endpoints
    assert "/bots/tick" in endpoints


def test_every_cron_endpoint_is_scheduled() -> None:
    missing = _cron_endpoints() - _scheduled_endpoints()
    assert missing == set(), f"cron endpoints with no crontab entry in docker-compose.yml: {missing}"


def test_scheduled_paths_are_real_cron_endpoints() -> None:
    stale = _scheduled_endpoints() - _cron_endpoints()
    assert stale == set(), f"crontab entries pointing at no cron endpoint: {stale}"
