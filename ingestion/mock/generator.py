"""Deterministic mock data for a small multi-country coffee & bakery retail chain.

Every value is derived from a hash of (seed, entity, date, index), so any day can be
regenerated on its own without stored state. The same day always yields the same rows,
which keeps backfills and reruns reproducible.

Entities: stores, products (re-priced quarterly), customers (new sign-ups plus profile
updates, so the gold layer can build SCD2), orders and order_lines. Prices are set in each
store's local currency; silver converts them to EUR using the real ECB rates (Frankfurter).
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from faker import Faker

# store_id, name, city, country_code, currency, latitude, longitude, faker locale
# ST01-ST08 are the original flagships, one in each capital (Zurich for CH). Store IDs are never
# reused: order IDs embed the two-digit store number.
STORES: list[tuple[str, str, str, str, str, float, float, str]] = [
    ("ST01", "Helsinki Central", "Helsinki", "FI", "EUR", 60.1699, 24.9384, "fi_FI"),
    ("ST02", "Stockholm Sodermalm", "Stockholm", "SE", "SEK", 59.3150, 18.0710, "sv_SE"),
    ("ST03", "Copenhagen Norrebro", "Copenhagen", "DK", "DKK", 55.6940, 12.5490, "da_DK"),
    ("ST04", "Oslo Grunerlokka", "Oslo", "NO", "NOK", 59.9230, 10.7590, "no_NO"),
    ("ST05", "London Shoreditch", "London", "GB", "GBP", 51.5260, -0.0780, "en_GB"),
    ("ST06", "Berlin Mitte", "Berlin", "DE", "EUR", 52.5200, 13.4050, "de_DE"),
    ("ST07", "Warsaw Srodmiescie", "Warsaw", "PL", "PLN", 52.2297, 21.0122, "pl_PL"),
    ("ST08", "Zurich Altstadt", "Zurich", "CH", "CHF", 47.3720, 8.5430, "de_CH"),
    # Finland (5)
    ("ST09", "Helsinki Kallio", "Helsinki", "FI", "EUR", 60.1841, 24.9497, "fi_FI"),
    ("ST10", "Espoo Tapiola", "Espoo", "FI", "EUR", 60.1756, 24.8050, "fi_FI"),
    ("ST11", "Tampere Keskusta", "Tampere", "FI", "EUR", 61.4978, 23.7610, "fi_FI"),
    ("ST12", "Turku Kauppatori", "Turku", "FI", "EUR", 60.4510, 22.2670, "fi_FI"),
    # Sweden (6)
    ("ST13", "Stockholm Ostermalm", "Stockholm", "SE", "SEK", 59.3380, 18.0790, "sv_SE"),
    ("ST14", "Stockholm Kungsholmen", "Stockholm", "SE", "SEK", 59.3320, 18.0300, "sv_SE"),
    ("ST15", "Gothenburg Haga", "Gothenburg", "SE", "SEK", 57.6990, 11.9560, "sv_SE"),
    ("ST16", "Malmo Davidshall", "Malmo", "SE", "SEK", 55.5980, 13.0000, "sv_SE"),
    ("ST17", "Uppsala Centrum", "Uppsala", "SE", "SEK", 59.8586, 17.6389, "sv_SE"),
    # Denmark (4)
    ("ST18", "Copenhagen Vesterbro", "Copenhagen", "DK", "DKK", 55.6680, 12.5450, "da_DK"),
    ("ST19", "Aarhus Latinerkvarteret", "Aarhus", "DK", "DKK", 56.1590, 10.2100, "da_DK"),
    ("ST20", "Odense Centrum", "Odense", "DK", "DKK", 55.3959, 10.3883, "da_DK"),
    # Norway (3)
    ("ST21", "Oslo Majorstuen", "Oslo", "NO", "NOK", 59.9290, 10.7150, "no_NO"),
    ("ST22", "Bergen Bryggen", "Bergen", "NO", "NOK", 60.3975, 5.3245, "no_NO"),
    # United Kingdom (9)
    ("ST23", "London Soho", "London", "GB", "GBP", 51.5136, -0.1365, "en_GB"),
    ("ST24", "London Kings Cross", "London", "GB", "GBP", 51.5308, -0.1238, "en_GB"),
    ("ST25", "London Clapham", "London", "GB", "GBP", 51.4620, -0.1380, "en_GB"),
    ("ST26", "Manchester Northern Quarter", "Manchester", "GB", "GBP", 53.4840, -2.2360, "en_GB"),
    ("ST27", "Edinburgh Old Town", "Edinburgh", "GB", "GBP", 55.9486, -3.1999, "en_GB"),
    ("ST28", "Bristol Harbourside", "Bristol", "GB", "GBP", 51.4500, -2.6000, "en_GB"),
    ("ST29", "Leeds City Centre", "Leeds", "GB", "GBP", 53.7997, -1.5492, "en_GB"),
    ("ST30", "Birmingham Jewellery Quarter", "Birmingham", "GB", "GBP", 52.4890, -1.9100, "en_GB"),
    # Germany (10)
    ("ST31", "Berlin Kreuzberg", "Berlin", "DE", "EUR", 52.4990, 13.4030, "de_DE"),
    ("ST32", "Berlin Prenzlauer Berg", "Berlin", "DE", "EUR", 52.5390, 13.4240, "de_DE"),
    ("ST33", "Hamburg Sternschanze", "Hamburg", "DE", "EUR", 53.5630, 9.9630, "de_DE"),
    ("ST34", "Munich Schwabing", "Munich", "DE", "EUR", 48.1600, 11.5860, "de_DE"),
    ("ST35", "Munich Maxvorstadt", "Munich", "DE", "EUR", 48.1500, 11.5680, "de_DE"),
    ("ST36", "Cologne Belgisches Viertel", "Cologne", "DE", "EUR", 50.9390, 6.9380, "de_DE"),
    ("ST37", "Frankfurt Sachsenhausen", "Frankfurt", "DE", "EUR", 50.1030, 8.6840, "de_DE"),
    ("ST38", "Leipzig Plagwitz", "Leipzig", "DE", "EUR", 51.3270, 12.3350, "de_DE"),
    ("ST39", "Stuttgart Mitte", "Stuttgart", "DE", "EUR", 48.7758, 9.1829, "de_DE"),
    # Poland (7)
    ("ST40", "Warsaw Mokotow", "Warsaw", "PL", "PLN", 52.1930, 21.0350, "pl_PL"),
    ("ST41", "Krakow Kazimierz", "Krakow", "PL", "PLN", 50.0510, 19.9450, "pl_PL"),
    ("ST42", "Wroclaw Rynek", "Wroclaw", "PL", "PLN", 51.1100, 17.0320, "pl_PL"),
    ("ST43", "Gdansk Main Town", "Gdansk", "PL", "PLN", 54.3490, 18.6530, "pl_PL"),
    ("ST44", "Poznan Stary Rynek", "Poznan", "PL", "PLN", 52.4084, 16.9340, "pl_PL"),
    ("ST45", "Lodz Piotrkowska", "Lodz", "PL", "PLN", 51.7680, 19.4570, "pl_PL"),
    # Switzerland (5)
    ("ST46", "Zurich West", "Zurich", "CH", "CHF", 47.3880, 8.5200, "de_CH"),
    ("ST47", "Geneva Plainpalais", "Geneva", "CH", "CHF", 46.1980, 6.1420, "fr_CH"),
    ("ST48", "Basel Kleinbasel", "Basel", "CH", "CHF", 47.5650, 7.5950, "de_CH"),
    ("ST49", "Bern Altstadt", "Bern", "CH", "CHF", 46.9480, 7.4474, "de_CH"),
]
# Market size now shows up as store count (DE 10 ... NO 3). Within a country, each store's
# share of traffic depends on its location: the flagship is busiest, then other stores in the
# capital, then stores in other cities.
FLAGSHIP_CITIES = {"Helsinki", "Stockholm", "Copenhagen", "Oslo", "London", "Berlin", "Warsaw", "Zurich"}


def _store_weight(index: int, city: str) -> float:
    if index < 8:
        return 1.4  # flagship
    return 1.1 if city in FLAGSHIP_CITIES else 0.9


STORE_WEIGHTS = [_store_weight(i, s[2]) for i, s in enumerate(STORES)]
# Average orders per store per day, before weekday, December and growth factors.
ORDERS_PER_STORE = 20
STORE_SCALE = len(STORES) / 8  # customers grow with the chain, relative to the original 8 stores

# Relative café price level vs Germany (1.0): Zurich and Oslo are expensive, Warsaw is cheaper.
PRICE_LEVEL = {"FI": 1.05, "SE": 1.0, "DK": 1.15, "NO": 1.25, "GB": 1.08, "DE": 1.0, "PL": 0.75, "CH": 1.35}

# Approximate EUR -> local rates used only to *set* shelf prices. Reporting uses real rates.
PRICE_FX = {"EUR": 1.0, "SEK": 11.3, "DKK": 7.46, "NOK": 11.5, "GBP": 0.85, "PLN": 4.4, "CHF": 0.93}

# category -> list of (product name, base EUR price, unit cost share)
CATALOG: dict[str, list[tuple[str, float, float]]] = {
    "Coffee": [
        ("Espresso", 2.6, 0.22),
        ("Americano", 3.2, 0.22),
        ("Cappuccino", 3.9, 0.28),
        ("Flat White", 4.2, 0.28),
        ("Oat Latte", 4.6, 0.32),
        ("Cold Brew", 4.4, 0.25),
        ("Mocha", 4.8, 0.33),
        ("Filter Coffee", 2.9, 0.18),
        ("Pumpkin Spice Latte", 5.2, 0.34),  # limited edition, Sep-Nov only
    ],
    "Tea": [
        ("Green Tea", 3.0, 0.15),
        ("Earl Grey", 3.0, 0.15),
        ("Chai Latte", 4.3, 0.30),
        ("Matcha Latte", 4.9, 0.35),
    ],
    "Bakery": [
        ("Cinnamon Bun", 3.5, 0.30),
        ("Cardamom Bun", 3.6, 0.30),
        ("Croissant", 2.9, 0.32),
        ("Pain au Chocolat", 3.3, 0.34),
        ("Blueberry Muffin", 3.4, 0.30),
        ("Sourdough Loaf", 6.5, 0.28),
        ("Rye Bread", 5.9, 0.27),
        ("Carrot Cake Slice", 4.9, 0.33),
    ],
    "Food": [
        ("Avocado Toast", 8.9, 0.38),
        ("Salmon Bagel", 9.5, 0.42),
        ("Halloumi Wrap", 8.5, 0.40),
        ("Granola Bowl", 6.9, 0.35),
        ("Soup of the Day", 7.5, 0.30),
    ],
    "Retail": [
        ("House Blend Beans 250g", 11.9, 0.45),
        ("Single Origin Beans 250g", 14.9, 0.48),
        ("Ceramic Mug", 15.0, 0.40),
        ("Reusable Cup", 12.0, 0.35),
        ("Pour-over Kit", 34.0, 0.50),
    ],
}
CATEGORY_WEIGHTS = {"Coffee": 45, "Tea": 10, "Bakery": 25, "Food": 14, "Retail": 6}


# ---------------------------------------------------------------- demand patterns
# Multipliers on a product's base share of orders. ``winter`` runs from 0 (mid-July) to 1
# (mid-January) on a cosine curve, so cold items fade and warm ones grow as autumn turns to winter.
SEASONAL_COLD = {
    "Cold Brew": 1.3,
    "Matcha Latte": 0.5,
    "Americano": 0.3,
    "Avocado Toast": 0.5,
    "Granola Bowl": 0.5,
}
SEASONAL_WARM = {
    "Mocha": 1.0,
    "Chai Latte": 1.0,
    "Cinnamon Bun": 0.6,
    "Cardamom Bun": 0.5,
    "Soup of the Day": 1.6,
}
CHRISTMAS_GIFTS = {"House Blend Beans 250g", "Single Origin Beans 250g", "Ceramic Mug", "Pour-over Kit"}
LIMITED_EDITION = {
    "Pumpkin Spice Latte": ((9, 1), (10, 15), (11, 30), 2.2)
}  # start, peak, end (month, day), peak


def winter_index(d: date) -> float:
    return (1 + math.cos(2 * math.pi * (d.timetuple().tm_yday - 15) / 365.25)) / 2


def demand_multiplier(name: str, d: date, days_since_start: int) -> float:
    w = winter_index(d)
    m = 1.0
    if name in SEASONAL_COLD:  # summer level = 1 + amplitude/2, winter = 1 - amplitude/2 (floored)
        m *= max(0.15, 1 + SEASONAL_COLD[name] * (0.5 - w))
    if name in SEASONAL_WARM:
        m *= max(0.15, 1 + SEASONAL_WARM[name] * (w - 0.5))
    if name in CHRISTMAS_GIFTS:
        if d.month == 12 and d.day <= 24:
            m *= 2.5
        elif d.month == 11 and d.day >= 15:
            m *= 1.5
    if name == "Oat Latte":  # structural trend: steadily gaining share
        m *= 1 + 0.006 * days_since_start
    if name == "Filter Coffee":  # structural trend: slowly losing share
        m *= max(0.35, 1 - 0.004 * days_since_start)
    if name in LIMITED_EDITION:
        (sm, sd), (pm, pd), (em, ed), peak = LIMITED_EDITION[name]
        start, top, end = date(d.year, sm, sd), date(d.year, pm, pd), date(d.year, em, ed)
        if not start <= d <= end:
            return 0.0
        rising = d <= top
        span = (top - start).days if rising else (end - top).days
        pos = (d - start).days if rising else (end - d).days
        m *= 0.25 + (peak - 0.25) * pos / span
    return m


SEGMENTS = ["Regular", "Loyal", "VIP"]
CHANNELS = ["in_store", "in_store", "in_store", "mobile_app", "mobile_app", "web"]
PAYMENT_METHODS = ["card", "card", "card", "mobile_pay", "mobile_pay", "cash"]
STATUSES = ["completed"] * 92 + ["returned"] * 5 + ["cancelled"] * 3


def _round_price(value: float, currency: str) -> float:
    """Round to shelf-friendly prices: whole units for weak currencies, .x0/.x5 otherwise."""
    if currency in ("SEK", "NOK", "DKK"):
        return float(round(value))
    if currency == "PLN":
        return round(round(value * 2) / 2, 2)
    return round(round(value * 20) / 20, 2)


@dataclass
class RetailGenerator:
    start_date: date
    seed: int = 42
    _fakers: dict[str, Faker] = field(default_factory=dict, init=False, repr=False)

    # ---------------------------------------------------------------- helpers
    def _rng(self, *parts: object) -> random.Random:
        key = "|".join(str(p) for p in (self.seed, *parts)).encode()
        return random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))

    def _faker(self, locale: str, *parts: object) -> Faker:
        fk = self._fakers.get(locale)
        if fk is None:
            fk = self._fakers[locale] = Faker(locale)
        fk.seed_instance(self._rng("faker", *parts).getrandbits(32))
        return fk

    def days(self, first: date, last: date) -> Iterator[date]:
        d = first
        while d <= last:
            yield d
            d += timedelta(days=1)

    @staticmethod
    def _ts(d: date, rng: random.Random, start_hour: int = 7, end_hour: int = 20) -> datetime:
        seconds = rng.randint(start_hour * 3600, end_hour * 3600 - 1)
        return datetime.combine(d, time(), tzinfo=UTC) + timedelta(seconds=seconds)

    # ---------------------------------------------------------------- stores
    def stores(self, as_of: date) -> list[dict]:
        loaded = datetime.combine(as_of, time(), tzinfo=UTC)
        return [
            {
                "store_id": sid,
                "store_name": name,
                "city": city,
                "country_code": cc,
                "currency_code": cur,
                "latitude": lat,
                "longitude": lon,
                "opened_date": self.start_date - timedelta(days=365 * (1 + i % 4)),
                "updated_at": loaded,
            }
            for i, (sid, name, city, cc, cur, lat, lon, _loc) in enumerate(STORES)
        ]

    # ---------------------------------------------------------------- products
    def _price_version(self, d: date) -> int:
        """A new price list every quarter since start_date (mild inflation)."""
        months = (d.year - self.start_date.year) * 12 + d.month - self.start_date.month
        return max(months, 0) // 3

    def _product_list(self) -> list[tuple[str, str, str, float, float]]:
        out, n = [], 1
        for category, items in CATALOG.items():
            for name, price, cost_share in items:
                out.append((f"P{n:03d}", name, category, price, cost_share))
                n += 1
        return out

    def product_price_eur(self, base_price: float, product_id: str, version: int) -> float:
        bump = 1.0 + sum(self._rng("price", product_id, v).uniform(0.0, 0.03) for v in range(version))
        return round(base_price * bump, 2)

    def products_changed_on(self, d: date) -> list[dict]:
        """Emit the catalogue on the first day and whenever a new price list starts."""
        version = self._price_version(d)
        if d != self.start_date and version == self._price_version(d - timedelta(days=1)):
            return []
        updated = datetime.combine(d, time(), tzinfo=UTC)
        rows = []
        for pid, name, category, base, cost_share in self._product_list():
            price = self.product_price_eur(base, pid, version)
            rows.append(
                {
                    "product_id": pid,
                    "product_name": name,
                    "category": category,
                    "list_price_eur": price,
                    "unit_cost_eur": round(price * cost_share, 2),
                    "is_active": True,
                    "price_version": version,
                    "updated_at": updated,
                }
            )
        return rows

    # ---------------------------------------------------------------- customers
    def new_customer_count(self, d: date) -> int:
        weekend = d.weekday() >= 5
        base = self._rng("cust_count", d).randint(4, 14) + (3 if weekend else 0)
        return round(base * STORE_SCALE)

    def _customer_base(self, signup: date, idx: int) -> dict:
        rng = self._rng("cust", signup, idx)
        store = rng.choices(STORES, weights=STORE_WEIGHTS)[0]
        fk = self._faker(store[7], "cust", signup, idx)
        first, last = fk.first_name(), fk.last_name()
        handle = "".join(
            ch for ch in f"{first}.{last}".lower() if ch.isascii() and (ch.isalnum() or ch == ".")
        )
        created = self._ts(signup, rng, 6, 22)
        return {
            "customer_id": f"C{signup:%Y%m%d}{idx:03d}",
            "first_name": first,
            "last_name": last,
            "email": f"{handle}{rng.randint(1, 99)}@example.com",
            "city": store[2],
            "country_code": store[3],
            "home_store_id": store[0],
            "segment": "Regular",
            "marketing_opt_in": rng.random() < 0.55,
            "birth_year": rng.randint(1955, 2006),
            "signup_date": signup,
            "created_at": created,
            "updated_at": created,
        }

    def random_existing_customer(self, d: date, rng: random.Random) -> dict | None:
        """Pick a customer who signed up on or before ``d``."""
        span = (d - self.start_date).days
        if span < 0:
            return None
        signup = self.start_date + timedelta(days=rng.randint(0, span))
        idx = rng.randrange(self.new_customer_count(signup))
        return self._customer_base(signup, idx)

    def customers_on(self, d: date) -> list[dict]:
        rows = [self._customer_base(d, i) for i in range(self.new_customer_count(d))]
        # profile changes for earlier customers -> SCD2 history in gold
        rng = self._rng("cust_updates", d)
        if d > self.start_date:
            for _ in range(rng.randint(round(STORE_SCALE), round(5 * STORE_SCALE))):
                cust = self.random_existing_customer(d - timedelta(days=1), rng)
                if cust is None:
                    continue
                change = rng.random()
                if change < 0.6:
                    cust["segment"] = rng.choice(SEGMENTS[1:])
                elif change < 0.85:
                    cust["marketing_opt_in"] = not cust["marketing_opt_in"]
                else:
                    cust["email"] = cust["email"].replace("@example.com", f".{d:%m%d}@example.com")
                cust["updated_at"] = self._ts(d, rng, 6, 22)
                rows.append(cust)
        return rows

    # ---------------------------------------------------------------- orders
    def order_count(self, d: date) -> int:
        rng = self._rng("order_count", d)
        weekday_factor = [0.9, 0.95, 1.0, 1.0, 1.1, 1.4, 1.25][d.weekday()]
        growth = 1.0 + 0.002 * max((d - self.start_date).days, 0)
        december = 1.2 if d.month == 12 else 1.0
        base = ORDERS_PER_STORE * len(STORES)
        return max(10, int(base * weekday_factor * growth * december * rng.uniform(0.85, 1.15)))

    def product_weights(self, d: date, products=None) -> list[float]:
        """Share of order lines per product on day ``d`` (category weight x seasonal/trend multiplier)."""
        products = products or self._product_list()
        days = max((d - self.start_date).days, 0)
        return [
            CATEGORY_WEIGHTS[cat] / len(CATALOG[cat]) * demand_multiplier(name, d, days)
            for _pid, name, cat, _base, _cs in products
        ]

    def orders_on(self, d: date) -> tuple[list[dict], list[dict]]:
        products = self._product_list()
        version = self._price_version(d)
        weights = self.product_weights(d, products)
        orders, lines = [], []
        for n in range(self.order_count(d)):
            rng = self._rng("order", d, n)
            store = rng.choices(STORES, weights=STORE_WEIGHTS)[0]
            currency = store[4]
            customer = self.random_existing_customer(d, rng) if rng.random() < 0.8 else None
            order_id = f"O{d:%Y%m%d}{store[0][2:]}{n:04d}"
            ordered_at = self._ts(d, rng)
            status = rng.choice(STATUSES)
            discount_pct = rng.choices([0, 10, 20], weights=[85, 10, 5])[0]
            total = 0.0
            for ln in range(1, rng.choices([1, 2, 3, 4], weights=[45, 30, 17, 8])[0] + 1):
                pid, _name, _cat, base, _cs = rng.choices(products, weights=weights)[0]
                unit_price = _round_price(
                    self.product_price_eur(base, pid, version) * PRICE_LEVEL[store[3]] * PRICE_FX[currency],
                    currency,
                )
                qty = rng.choices([1, 2, 3], weights=[78, 17, 5])[0]
                gross = round(unit_price * qty, 2)
                discount = round(gross * discount_pct / 100, 2)
                total += gross - discount
                lines.append(
                    {
                        "order_line_id": f"{order_id}-{ln}",
                        "order_id": order_id,
                        "line_number": ln,
                        "product_id": pid,
                        "quantity": qty,
                        "unit_price": unit_price,
                        "discount_amount": discount,
                        "line_amount": round(gross - discount, 2),
                        "currency_code": currency,
                        "updated_at": ordered_at,
                    }
                )
            orders.append(
                {
                    "order_id": order_id,
                    "store_id": store[0],
                    "customer_id": customer["customer_id"] if customer else None,
                    "ordered_at": ordered_at,
                    "order_date": d,
                    "channel": rng.choice(CHANNELS),
                    "payment_method": rng.choice(PAYMENT_METHODS),
                    "order_status": status,
                    "discount_pct": discount_pct,
                    "order_total": round(total, 2),
                    "currency_code": currency,
                    "updated_at": ordered_at,
                }
            )
        return orders, lines
