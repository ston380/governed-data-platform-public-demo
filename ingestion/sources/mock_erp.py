"""dlt source wrapping the deterministic mock ERP generator (finance data for the legal entities).

It works like ``mock_retail``: incremental by day, with the last generated date kept in the source
state. It has its own pipeline (``sde_erp``), so on its first run it backfills from the start date
even when the sales source has been running for a while. Master data (legal entities, the opening
balance sheet and the opening fixed-asset register) loads once, on that first run.

Tables land in bronze with an ``erp_`` prefix. They hold no personal data: payroll is per store.
"""

from __future__ import annotations

from datetime import date, timedelta

import dlt

from ingestion.mock.erp import ErpGenerator

ICEBERG = {"write_disposition": "append", "table_format": "iceberg"}


@dlt.source(name="mock_erp")
def mock_erp_source(start_date: date, end_date: date | None = None, seed: int = 42):
    gen = ErpGenerator(start_date=start_date, seed=seed)
    plan: dict = {}

    def planned_days() -> list[date]:
        """Work out the day range once, at extract time (after dlt has restored state)."""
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

    def first_run() -> bool:
        return bool(planned_days()) and plan["first_run"]

    @dlt.resource(name="erp_legal_entities", **ICEBERG)
    def legal_entities():
        if first_run():
            yield gen.legal_entities()

    @dlt.resource(name="erp_opening_balances", **ICEBERG)
    def opening_balances():
        if first_run():
            yield gen.opening_balances()

    @dlt.resource(name="erp_fixed_assets", **ICEBERG)
    def fixed_assets():
        if first_run():
            yield gen.opening_fixed_assets()
        for d in planned_days():
            yield gen.fixed_assets_acquired_on(d)

    @dlt.resource(name="erp_ap_invoices", **ICEBERG)
    def ap_invoices():
        for d in planned_days():
            yield gen.ap_invoices_on(d)

    @dlt.resource(name="erp_payroll_runs", **ICEBERG)
    def payroll_runs():
        for d in planned_days():
            yield gen.payroll_runs_on(d)

    @dlt.resource(name="erp_financing_transactions", **ICEBERG)
    def financing_transactions():
        for d in planned_days():
            yield gen.financing_transactions_on(d)

    @dlt.resource(name="erp_intercompany_charges", **ICEBERG)
    def intercompany_charges():
        for d in planned_days():
            yield gen.intercompany_charges_on(d)

    return (
        legal_entities,
        opening_balances,
        fixed_assets,
        ap_invoices,
        payroll_runs,
        financing_transactions,
        intercompany_charges,
    )
