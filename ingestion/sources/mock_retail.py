"""dlt source wrapping the deterministic mock retail generator.

It is incremental by day: the source state stores the last generated date. Each run produces
the days from the day after that up to ``end_date`` (default: yesterday). State is committed
together with the load package, so a failed load is simply regenerated on the next run.
"""

from __future__ import annotations

from datetime import date, timedelta

import dlt

from ingestion.erasures import drop_erased_customers, pseudonymise_orders
from ingestion.mock.generator import RetailGenerator

ICEBERG = {"write_disposition": "append", "table_format": "iceberg"}


@dlt.source(name="mock_retail")
def mock_retail_source(
    start_date: date,
    end_date: date | None = None,
    seed: int = 42,
    erased_customers: frozenset[str] = frozenset(),
):
    """``erased_customers``: ids on the erasure list. Their profiles are never loaded, and their
    orders load as guest orders, so a reload or a later profile update cannot bring them back."""
    gen = RetailGenerator(start_date=start_date, seed=seed)
    plan: dict = {}

    def planned_days() -> list[date]:
        """Work out the day range once, at extract time.

        By then dlt has restored state from the destination, which matters on fresh CI runners.
        """
        if "days" not in plan:
            state = dlt.current.source_state()
            last = state.get("last_generated_date")
            first_day = date.fromisoformat(last) + timedelta(days=1) if last else start_date
            last_day = end_date or (date.today() - timedelta(days=1))
            plan["first_run"] = last is None
            plan["days"] = [first_day + timedelta(days=i) for i in range((last_day - first_day).days + 1)]
            if plan["days"]:
                state["last_generated_date"] = last_day.isoformat()
        return plan["days"]

    @dlt.resource(name="stores", **ICEBERG)
    def stores():
        days = planned_days()
        if days and plan["first_run"]:  # static reference data: load once on the first run
            yield gen.stores(days[0])

    @dlt.resource(name="products", **ICEBERG)
    def products():
        for d in planned_days():
            yield gen.products_changed_on(d)

    @dlt.resource(name="customers", **ICEBERG)
    def customers():
        for d in planned_days():
            yield drop_erased_customers(gen.customers_on(d), erased_customers)

    # orders and lines come from the same deterministic call; regenerating is cheap (ms/day)
    @dlt.resource(name="orders", **ICEBERG)
    def orders():
        for d in planned_days():
            yield pseudonymise_orders(gen.orders_on(d)[0], erased_customers)

    @dlt.resource(name="order_lines", **ICEBERG)
    def order_lines():
        for d in planned_days():
            yield gen.orders_on(d)[1]

    return stores, products, customers, orders, order_lines
