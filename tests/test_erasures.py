from datetime import date, timedelta

from ingestion.erasures import drop_erased_customers, pseudonymise_orders
from ingestion.mock.generator import RetailGenerator
from scripts.privacy import CUSTOMER_ID, REFERENCE

START = date(2026, 8, 1)


def test_erased_customers_are_not_loaded_again():
    gen = RetailGenerator(start_date=START)
    rows = gen.customers_on(START)
    erased = frozenset({rows[0]["customer_id"]})
    kept = drop_erased_customers(rows, erased)
    assert len(kept) == len(rows) - 1
    assert all(r["customer_id"] not in erased for r in kept)


def test_orders_of_erased_customers_become_guest_orders():
    gen = RetailGenerator(start_date=START)
    orders, _ = gen.orders_on(START + timedelta(days=30))
    customer = next(o["customer_id"] for o in orders if o["customer_id"])
    out = pseudonymise_orders(orders, frozenset({customer}))
    assert len(out) == len(orders)
    assert all(o["customer_id"] != customer for o in out)
    assert [o["order_id"] for o in out] == [o["order_id"] for o in orders]


def test_empty_list_changes_nothing():
    rows = [{"customer_id": "C1"}]
    assert drop_erased_customers(rows, frozenset()) is rows
    assert pseudonymise_orders(rows, frozenset()) is rows


def test_inputs_that_reach_sql_are_validated():
    assert CUSTOMER_ID.match("C20260801001")
    assert not CUSTOMER_ID.match("C1' or '1'='1")
    assert REFERENCE.match("TICKET-123")
    assert not REFERENCE.match("x'); drop table y; --")
