"""Every cron-token endpoint must actually be scheduled by the compose cron sidecar.

Cron jobs are endpoints plus a row in the job table of ``cron/entrypoint.sh`` whose
schedule variable ``docker-compose.yml`` sets; tests only ever call the endpoint, so a
job whose row or schedule is forgotten passes CI yet never runs.
"""

from __future__ import annotations

import re
from pathlib import Path

from cadence.api.app import app

_REPO = Path(__file__).resolve().parents[2]
_COMPOSE = _REPO / "docker-compose.yml"
_ENTRYPOINT = _REPO / "cron" / "entrypoint.sh"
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
    """Endpoints in the cron job table whose schedule variable compose sets."""
    jobs = re.findall(r"^[\w-]+\|(\w+)\|(/[\w/-]+)\|\d+$", _ENTRYPOINT.read_text(), re.MULTILINE)
    compose = _COMPOSE.read_text()
    return {path for var, path in jobs if re.search(rf"^\s+{var}:", compose, re.MULTILINE)}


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
