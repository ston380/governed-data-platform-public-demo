from datetime import date, timedelta

import pytest

from ingestion.mock.erp import LOAN_EUR, LOAN_REPAYMENT_EUR, PARENT_ID, ErpGenerator, entity_id
from ingestion.mock.generator import STORES

START = date(2026, 8, 1)


@pytest.fixture
def gen() -> ErpGenerator:
    return ErpGenerator(start_date=START)


def month_days(gen, first: date, last: date):
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


def test_one_parent_and_a_subsidiary_per_country(gen):
    entities = gen.legal_entities()
    parents = [e for e in entities if e["is_parent"]]
    assert [p["entity_id"] for p in parents] == [PARENT_ID]
    assert {e["entity_id"] for e in entities if not e["is_parent"]} == {entity_id(s[3]) for s in STORES}
    by_id = {e["entity_id"]: e for e in entities}
    for s in STORES:  # each subsidiary keeps its books in its stores' currency
        assert by_id[entity_id(s[3])]["currency_code"] == s[4]


def test_days_are_deterministic(gen):
    d = date(2026, 9, 30)
    other = ErpGenerator(start_date=START)
    assert gen.ap_invoices_on(d) == other.ap_invoices_on(d)
    assert gen.payroll_runs_on(d) == other.payroll_runs_on(d)
    assert gen.ap_invoices_on(d) != ErpGenerator(start_date=START, seed=7).ap_invoices_on(d)


def test_investments_equal_subsidiary_share_capital_in_eur(gen):
    rows = gen.opening_balances()
    investments = sum(r["amount_eur_historical"] for r in rows if r["account_code"] == "1300")
    capital = [r for r in rows if r["account_code"] == "2000" and r["entity_id"] != PARENT_ID]
    sub_capital = sum(r["amount_eur_historical"] for r in capital)
    assert investments == pytest.approx(-sub_capital)
    assert all(r["balance_date"] == START - timedelta(days=1) for r in rows)


def test_invoices_add_up_and_ids_are_unique(gen):
    rows = [r for d in month_days(gen, START, date(2026, 10, 31)) for r in gen.ap_invoices_on(d)]
    assert len({r["invoice_id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["gross_amount"] == pytest.approx(r["net_amount"] + r["vat_amount"], abs=0.01)
        assert r["due_date"] >= r["invoice_date"] and r["net_amount"] > 0
    rent = [r for r in rows if r["expense_type"] == "rent"]
    assert len(rent) == 3 * (
        len(STORES) + 1
    )  # Aug-Oct, every store and head office and all(r["vat_amount"] == 0 for r in rent)


def test_payroll_only_at_month_end_and_adds_up(gen):
    assert gen.payroll_runs_on(date(2026, 9, 29)) == []
    runs = gen.payroll_runs_on(date(2026, 9, 30))
    assert len(runs) == len(STORES) + 1
    for r in runs:
        assert r["net_pay"] == pytest.approx(r["gross_salaries"] - r["withholding_tax"], abs=0.01)


def test_loan_is_repaid_each_quarter_end(gen):
    assert gen.loan_balance(START) == LOAN_EUR
    sept = gen.financing_transactions_on(date(2026, 9, 30))
    assert {t["transaction_type"] for t in sept} == {"interest", "repayment"}
    assert gen.loan_balance(date(2026, 10, 1)) == LOAN_EUR - LOAN_REPAYMENT_EUR
    assert [t["transaction_type"] for t in gen.financing_transactions_on(date(2026, 10, 31))] == ["interest"]


def test_intercompany_fees_go_from_parent_to_each_subsidiary(gen):
    fees = gen.intercompany_charges_on(date(2026, 8, 31))
    assert {f["from_entity_id"] for f in fees} == {PARENT_ID}
    assert len(fees) == len({s[3] for s in STORES}) and all(f["amount_eur"] > 0 for f in fees)
    assert gen.intercompany_charges_on(date(2026, 8, 30)) == []


def test_opening_assets_cover_every_store(gen):
    assets = gen.opening_fixed_assets()
    assert {a["store_id"] for a in assets if a["store_id"]} == {s[0] for s in STORES}
    assert all(a["acquired_date"] < START for a in assets)
    capex = [a for d in month_days(gen, START, date(2027, 7, 31)) for a in gen.fixed_assets_acquired_on(d)]
    assert 0 < len(capex) < 3 * len(STORES)  # about one replacement per store a year
