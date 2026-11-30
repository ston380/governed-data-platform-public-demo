"""Daily ECB reference FX rates (base EUR) from the free Frankfurter API (no key needed)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import dlt
from dlt.sources.helpers import requests  # retries timeouts, 5xx and 429 with backoff

BASE_URL = "https://api.frankfurter.dev/v1"
DEFAULT_SYMBOLS = ("SEK", "DKK", "NOK", "GBP", "PLN", "CHF")


@dlt.source(name="frankfurter")
def frankfurter_source(start_date: date, symbols: tuple[str, ...] = DEFAULT_SYMBOLS):
    @dlt.resource(name="fx_rates", write_disposition="append", table_format="iceberg")
    def fx_rates():
        state = dlt.current.resource_state()
        last = state.get("last_rate_date")
        # first run: look back a week so a weekend/holiday start date still has a prior business-day rate
        first = date.fromisoformat(last) + timedelta(days=1) if last else start_date - timedelta(days=7)
        today = date.today()
        if first > today:
            return
        resp = requests.get(
            f"{BASE_URL}/{first.isoformat()}..{today.isoformat()}",
            params={"base": "EUR", "symbols": ",".join(symbols)},
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json()
        fetched_at = datetime.now(UTC)
        rows = [
            {
                "rate_date": date.fromisoformat(day),
                "base_currency": payload["base"],
                "quote_currency": cur,
                "rate": float(rate),
                "fetched_at": fetched_at,
            }
            for day, quotes in payload.get("rates", {}).items()
            for cur, rate in quotes.items()
            if date.fromisoformat(day) >= first  # API may return the previous business day
        ]
        if rows:
            state["last_rate_date"] = max(r["rate_date"] for r in rows).isoformat()
            yield rows

    return fx_rates
