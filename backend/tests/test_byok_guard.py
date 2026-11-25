"""Guard: provider keys are read from stored key sets, never from the deployment settings.

After the one-time import, only ``config.py`` (the field definitions) and the import
module may mention the old settings; anything else would keep a shared key in use.
"""

from __future__ import annotations

import re
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src" / "cadence"
_ALLOWED = {_SRC / "config.py", _SRC / "credentials" / "importer.py"}
_KEY_SETTINGS = re.compile(
    r"settings\.(ALPACA_API_KEY|ALPACA_SECRET_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY"
    r"|SERP_API_KEY|SERPER_API_KEY|WEB_SEARCH_PROVIDER|PUSHOVER_USER|PUSHOVER_TOKEN)\b"
)


def test_no_provider_key_is_read_from_settings() -> None:
    offenders = [
        f"{path.relative_to(_SRC)}:{number}: {line.strip()}"
        for path in sorted(_SRC.rglob("*.py"))
        if path not in _ALLOWED
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if _KEY_SETTINGS.search(line)
    ]
    assert offenders == []
