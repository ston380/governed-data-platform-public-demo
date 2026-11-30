from datetime import date, timedelta

import pytest

from ingestion.mock.generator import CATALOG, STORES, RetailGenerator

START = date(2026, 1, 1)


@pytest.fixture
def gen() -> RetailGenerator:
    return RetailGenerator(start_date=START)


def test_days_are_deterministic(gen):
    d = START + timedelta(days=10)
    assert gen.orders_on(d) == RetailGenerator(start_date=START).orders_on(d)
    assert gen.customers_on(d) == RetailGenerator(start_date=START).customers_on(d)


def test_seed_changes_output(gen):
    d = START + timedelta(days=3)
    assert gen.orders_on(d) != RetailGenerator(start_date=START, seed=7).orders_on(d)


def test_ids_unique_within_day(gen):
    orders, lines = gen.orders_on(START + timedelta(days=5))
    assert len({o["order_id"] for o in orders}) == len(orders)
    assert len({ln["order_line_id"] for ln in lines}) == len(lines)
    assert {ln["order_id"] for ln in lines} == {o["order_id"] for o in orders}


def test_order_totals_match_lines(gen):
    orders, lines = gen.orders_on(START + timedelta(days=2))
    for o in orders:
        total = sum(ln["line_amount"] for ln in lines if ln["order_id"] == o["order_id"])
        assert o["order_total"] == pytest.approx(total, abs=0.02)


def test_orders_reference_existing_customers(gen):
    d = START + timedelta(days=20)
    known = {c["customer_id"] for day in gen.days(START, d) for c in gen.customers_on(day)}
    orders, _ = gen.orders_on(d)
    referenced = {o["customer_id"] for o in orders if o["customer_id"]}
    assert referenced and referenced <= known


def test_customer_updates_reuse_existing_ids(gen):
    d = START + timedelta(days=15)
    rows = gen.customers_on(d)
    new_ids = {f"C{d:%Y%m%d}{i:03d}" for i in range(gen.new_customer_count(d))}
    updates = [r for r in rows if r["customer_id"] not in new_ids]
    assert updates, "expected some profile updates for earlier customers"
    assert all(r["signup_date"] < d and r["updated_at"].date() == d for r in updates)


def test_products_emitted_on_start_and_quarter_change(gen):
    n_products = sum(len(v) for v in CATALOG.values())
    assert len(gen.products_changed_on(START)) == n_products
    assert gen.products_changed_on(START + timedelta(days=1)) == []
    assert len(gen.products_changed_on(date(2026, 4, 1))) == n_products


def test_store_currencies(gen):
    orders, lines = gen.orders_on(START)
    currency_by_store = {s[0]: s[4] for s in STORES}
    assert all(o["currency_code"] == currency_by_store[o["store_id"]] for o in orders)
    assert len(gen.stores(START)) == len(STORES)


def test_store_list():
    from collections import Counter

    ids = [s[0] for s in STORES]
    assert len(ids) == len(set(ids))
    assert all(len(sid) == 4 for sid in ids)  # order IDs embed a two-digit store number
    per_country = Counter(s[3] for s in STORES)
    assert set(per_country) == {"FI", "SE", "DK", "NO", "GB", "DE", "PL", "CH"}
    assert max(per_country.values()) <= 10
    assert len(set(per_country.values())) >= 5  # store counts vary across countries
    assert any(n > 1 for n in Counter(s[2] for s in STORES).values())  # some cities have several
    assert len({s[3:5] for s in STORES}) == 8  # one currency per country


def test_store_traffic_follows_store_count_and_location(gen):
    from collections import Counter

    counts = Counter(
        o["store_id"] for day in gen.days(START, START + timedelta(days=30)) for o in gen.orders_on(day)[0]
    )
    assert set(counts) == {s[0] for s in STORES}  # every store gets orders
    by_country = Counter()
    for s in STORES:
        by_country[s[3]] += counts[s[0]]
    assert by_country["DE"] > by_country["PL"] > by_country["FI"] > by_country["NO"]
    assert counts["ST06"] > counts["ST31"] > counts["ST38"]  # flagship > capital > other city


def test_weather_covers_every_store():
    from ingestion.sources.open_meteo import city_location, stores_by_city

    groups = stores_by_city()
    assert sorted(sid for ids in groups.values() for sid in ids) == sorted(s[0] for s in STORES)
    assert len(groups) < len(STORES)  # stores in the same city share one API call
    # the original stores keep their exact weather location, so existing history stays consistent
    for _sid, _n, city, cc, _c, lat, lon, _l in STORES[:8]:
        assert city_location(groups[(cc, city)]) == (lat, lon)


def test_price_level_applied(gen):
    # same product, same day: Zurich (CHF) is dearer than Warsaw (PLN) once converted to EUR
    from ingestion.mock.generator import PRICE_FX

    _, lines = gen.orders_on(START)
    eur = {}
    for ln in lines:
        if ln["product_id"] == "P003":  # Cappuccino
            eur.setdefault(ln["currency_code"], ln["unit_price"] / PRICE_FX[ln["currency_code"]])
    if {"CHF", "PLN"} <= eur.keys():
        assert eur["CHF"] > eur["PLN"] * 1.5


def _share(gen, name, first, last):
    from collections import Counter

    ids = {pid: n for pid, n, *_ in gen._product_list()}
    c = Counter(ids[ln["product_id"]] for d in gen.days(first, last) for ln in gen.orders_on(d)[1])
    return c[name] / sum(c.values())


def test_seasonal_patterns():
    gen = RetailGenerator(start_date=date(2026, 8, 1))
    aug, nov = (date(2026, 8, 1), date(2026, 8, 31)), (date(2026, 11, 1), date(2026, 11, 30))
    assert _share(gen, "Cold Brew", *aug) > 1.5 * _share(gen, "Cold Brew", *nov)
    assert _share(gen, "Soup of the Day", *nov) > 1.5 * _share(gen, "Soup of the Day", *aug)
    assert _share(gen, "Oat Latte", *nov) > _share(gen, "Oat Latte", *aug)
    assert _share(gen, "Filter Coffee", *nov) < _share(gen, "Filter Coffee", *aug)


def test_limited_edition_window():
    gen = RetailGenerator(start_date=date(2026, 8, 1))
    assert _share(gen, "Pumpkin Spice Latte", date(2026, 8, 1), date(2026, 8, 31)) == 0
    assert _share(gen, "Pumpkin Spice Latte", date(2026, 10, 10), date(2026, 10, 20)) > 0.03
    assert _share(gen, "Pumpkin Spice Latte", date(2026, 12, 1), date(2026, 12, 10)) == 0
