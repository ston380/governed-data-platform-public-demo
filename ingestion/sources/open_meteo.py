"""Historical daily weather per store location from the free Open-Meteo archive API.

The archive (ERA5 reanalysis) runs a few days behind. Days that are still null are skipped,
and each store's state only advances to its last complete day, so later runs fill the gap.

Weather is fetched once per city, at the location of the city's first store in ``STORES``,
and copied to every store in that city. The model grid (~10-25 km) can't tell neighbourhoods
apart, so this saves API calls without losing detail. A new store has no state yet, so its
history is backfilled from ``start_date`` on the next run.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

import dlt
from dlt.sources.helpers import requests  # retries timeouts, 5xx and 429 with backoff

from ingestion.mock.generator import STORES

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
DAILY_VARS = ("temperature_2m_max", "temperature_2m_min", "temperature_2m_mean", "precipitation_sum")


def stores_by_city() -> dict[tuple[str, str], list[str]]:
    """(country_code, city) -> store IDs, in ``STORES`` order."""
    out: dict[tuple[str, str], list[str]] = defaultdict(list)
    for store_id, _name, city, cc, *_ in STORES:
        out[(cc, city)].append(store_id)
    return dict(out)


def city_location(store_ids: list[str]) -> tuple[float, float]:
    first = next(s for s in STORES if s[0] == store_ids[0])
    return first[5], first[6]


@dlt.source(name="open_meteo")
def open_meteo_source(start_date: date):
    @dlt.resource(name="weather_daily", write_disposition="append", table_format="iceberg")
    def weather_daily():
        state = dlt.current.resource_state().setdefault("last_date_by_store", {})
        end = date.today() - timedelta(days=1)
        fetched_at = datetime.now(UTC)
        for (_cc, city), store_ids in stores_by_city().items():
            # each store resumes after its own last day; fetch the range the furthest-behind one needs
            next_day = {
                sid: date.fromisoformat(state[sid]) + timedelta(days=1) if sid in state else start_date
                for sid in store_ids
            }
            first = min(next_day.values())
            if first > end:
                continue
            lat, lon = city_location(store_ids)
            resp = requests.get(
                ARCHIVE_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "start_date": first.isoformat(),
                    "end_date": end.isoformat(),
                    "daily": ",".join(DAILY_VARS),
                    "timezone": "UTC",
                },
                timeout=60,
            )
            resp.raise_for_status()
            daily = resp.json()["daily"]
            days = []
            for i, day in enumerate(daily["time"]):
                values = {v: daily[v][i] for v in DAILY_VARS}
                if values["temperature_2m_mean"] is not None:
                    days.append((date.fromisoformat(day), values))
            for sid in store_ids:
                rows = [
                    {
                        "store_id": sid,
                        "city": city,
                        "weather_date": d,
                        "latitude": lat,
                        "longitude": lon,
                        **values,
                        "fetched_at": fetched_at,
                    }
                    for d, values in days
                    if d >= next_day[sid]
                ]
                if rows:
                    state[sid] = rows[-1]["weather_date"].isoformat()
                    yield rows

    return weather_daily
