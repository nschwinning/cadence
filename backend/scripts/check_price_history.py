"""Read-only check of how far back Alpaca's historical stock bars go.

Asks for the first 5-minute, hourly and daily bars of a few stocks on the IEX and SIP
feeds and prints the earliest dates plus the shape of one response. It uses the first
stored Alpaca key set, writes nothing and prints no key. Run it in the backend container:

    docker compose exec -T backend python - < backend/scripts/check_price_history.py
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import requests
from sqlalchemy import select

from cadence.accounts.models import User
from cadence.credentials.service import AlpacaKeys, key_set
from cadence.database import SessionLocal

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
SYMBOLS = ("AAPL", "JNJ", "BRK.B", "SPY", "MDY", "IJR")
FIRST_YEAR = 2016


def stored_alpaca_keys() -> AlpacaKeys:
    with SessionLocal() as session:
        owners = [None, *session.execute(select(User.id)).scalars()]
        for owner in owners:
            keys = key_set(session, owner).alpaca
            if keys is not None:
                return keys
    raise SystemExit("No stored Alpaca keys found.")


def fetch(keys: AlpacaKeys, **params: str | int) -> requests.Response:
    return requests.get(
        BARS_URL,
        headers={"APCA-API-KEY-ID": keys.key_id, "APCA-API-SECRET-KEY": keys.secret},
        params={"adjustment": "split", **params},
        timeout=60,
    )


def first_bar(keys: AlpacaKeys, symbol: str, timeframe: str, feed: str) -> str:
    # One symbol per request: with several, a page can be filled by the first one alone.
    end = datetime.now(UTC) - timedelta(days=1)
    response = fetch(
        keys,
        symbols=symbol,
        timeframe=timeframe,
        feed=feed,
        start=f"{FIRST_YEAR}-01-01T00:00:00Z",
        end=end.strftime("%Y-%m-%dT00:00:00Z"),
        limit=1,
    )
    if not response.ok:
        return f"HTTP {response.status_code}: {response.text[:120]}"
    bars = (response.json().get("bars") or {}).get(symbol) or []
    return bars[0]["t"] if bars else "no bars"


def main() -> None:
    keys = stored_alpaca_keys()
    for feed in ("iex", "sip"):
        for timeframe in ("5Min", "1Hour", "1Day"):
            for symbol in SYMBOLS:
                print(f"{feed:4} {timeframe:6} {symbol:6} {first_bar(keys, symbol, timeframe, feed)}")

    sample_end = datetime.now(UTC) - timedelta(days=7)
    sample = fetch(
        keys,
        symbols=",".join(SYMBOLS),
        timeframe="5Min",
        feed="iex",
        start=(sample_end - timedelta(days=7)).strftime("%Y-%m-%dT00:00:00Z"),
        end=sample_end.strftime("%Y-%m-%dT00:00:00Z"),
        limit=10_000,
    )
    print(f"\nSample request: HTTP {sample.status_code}")
    limits = {k: v for k, v in sample.headers.items() if k.lower().startswith("x-ratelimit")}
    print(f"Rate-limit headers: {limits}")
    if sample.ok:
        body = sample.json()
        print(f"Response fields: {sorted(body)}, next page: {body.get('next_page_token') is not None}")
        for symbol, bars in (body.get("bars") or {}).items():
            print(f"{symbol}: {len(bars)} bars, first {bars[0]}")


if __name__ == "__main__":
    main()
