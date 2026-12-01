"""Deterministic mock ERP data for the coffee chain's legal entities: the finance side of the business.

The sales ledger is not generated here. dbt posts revenue, VAT, card settlements, cost of goods sold
and stock purchases from the mock sales (``fct_sales``), so the books tie to the sales report. This
module produces only what the sales data cannot tell: the legal entities, the opening balance sheet,
the fixed-asset register, supplier invoices, payroll, bank financing and intercompany charges.

Group structure: Westport Coffee Group Oy (WCG, Helsinki, EUR) is the parent. It owns one
subsidiary per country (WCFI, WCSE, ...), each keeping its books in its local currency. The
parent carries a bank loan and the head-office costs, and charges each subsidiary a monthly
management fee in EUR.

Cost levels are set relative to the *expected* sales of each store (the same traffic weights,
price levels and growth curve as ``generator.py``), so every entity runs at a plausible margin
without reading the sales rows. Every value comes from a hash of (seed, entity, date, index), so
any day can be regenerated on its own.
"""

from __future__ import annotations

import calendar
import hashlib
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from faker import Faker

from ingestion.mock.generator import PRICE_FX, PRICE_LEVEL, STORE_WEIGHTS, STORES

PARENT_ID = "WCG"
PARENT = ("WCG", "Westport Coffee Group Oy", "FI", "EUR")
SUBSIDIARY_NAMES = {
    "FI": "Westport Coffee Finland Oy",
    "SE": "Westport Coffee Sverige AB",
    "DK": "Westport Coffee Danmark ApS",
    "NO": "Westport Coffee Norge AS",
    "GB": "Westport Coffee UK Ltd",
    "DE": "Westport Coffee Deutschland GmbH",
    "PL": "Westport Coffee Polska Sp. z o.o.",
    "CH": "Westport Coffee Schweiz AG",
}
LOCALE = {"FI": "fi_FI", "SE": "sv_SE", "DK": "da_DK", "NO": "no_NO", "GB": "en_GB", "DE": "de_DE",
          "PL": "pl_PL", "CH": "de_CH"}  # fmt: skip

# Simplified statutory rates. VAT is the café/takeaway rate, used for sales and purchases alike.
VAT_RATE = {"FI": 0.14, "SE": 0.12, "DK": 0.25, "NO": 0.15, "GB": 0.20, "DE": 0.19, "PL": 0.08, "CH": 0.081}
INCOME_TAX_RATE = {"FI": 0.20, "SE": 0.206, "DK": 0.22, "NO": 0.22, "GB": 0.25, "DE": 0.30, "PL": 0.19,
                   "CH": 0.196}  # fmt: skip
EMPLOYER_CONTRIBUTION_RATE = {"FI": 0.21, "SE": 0.3142, "DK": 0.02, "NO": 0.141, "GB": 0.138, "DE": 0.21,
                              "PL": 0.20, "CH": 0.13}  # fmt: skip
WITHHOLDING_RATE = 0.25  # employee income tax withheld from gross pay

# Expected net sales of an average store on an average day at the start, in EUR (calibrated on the
# sales generator: ~320 EUR/store/day over its first four months, which include the growth curve).
BASE_DAILY_REVENUE_EUR = 280.0
MEAN_STORE_WEIGHT = sum(STORE_WEIGHTS) / len(STORE_WEIGHTS)

# Cost structure as a share of expected sales (cost of goods sold comes from the sales data).
PAYROLL_SHARE = 0.26
RENT_SHARE = 0.09  # fixed at the opening level, indexed every January
UTILITIES_SHARE = 0.03
MAINTENANCE_SHARE = 0.02
MARKETING_SHARE = 0.02  # per subsidiary
MANAGEMENT_FEE_SHARE = 0.03  # charged by the parent, in EUR
RENT_INDEXATION = 0.02

SHARE_CAPITAL_PER_STORE_EUR = 25_000
FIT_OUT_EUR, FIT_OUT_LIFE = 30_000, 120  # cost per store and useful life in months
EQUIPMENT_EUR, EQUIPMENT_LIFE = 12_000, 60
REPLACEMENT_EUR = 8_000  # a replacement espresso machine, about once a year per store

PARENT_CASH_EUR = 400_000
PARENT_SHARE_CAPITAL_EUR = 1_000_000
LOAN_EUR, LOAN_RATE, LOAN_REPAYMENT_EUR = 600_000, 0.05, 25_000  # repaid at each quarter end
LENDER = "Nordic Commerce Bank"
HQ_PAYROLL_EUR, HQ_RENT_EUR, HQ_SOFTWARE_EUR, HQ_ADVISORY_EUR = 12_000, 3_000, 1_200, 2_500

# account codes, see transform/seeds/chart_of_accounts.csv
ACC_CASH, ACC_INVENTORY, ACC_INVESTMENTS, ACC_SHARE_CAPITAL, ACC_LOAN = "1900", "1400", "1300", "2000", "2300"
EXPENSE_ACCOUNT = {"rent": "6000", "utilities": "6100", "maintenance": "6200", "marketing": "6300",
                   "advisory": "6500", "software": "6500"}  # fmt: skip


def entity_id(country_code: str) -> str:
    return f"WC{country_code}"


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def is_month_end(d: date) -> bool:
    return d == month_end(d)


def is_quarter_end(d: date) -> bool:
    return is_month_end(d) and d.month % 3 == 0


@dataclass
class ErpGenerator:
    start_date: date
    seed: int = 42
    _suppliers: dict[tuple[str, str], str] = field(default_factory=dict, init=False, repr=False)

    @property
    def opening_date(self) -> date:
        """The opening balance sheet is dated the day before the first day of data."""
        return self.start_date - timedelta(days=1)

    def _rng(self, *parts: object) -> random.Random:
        key = "|".join(str(p) for p in (self.seed, "erp", *parts)).encode()
        return random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))

    # ---------------------------------------------------------------- expected sales
    def _growth(self, d: date) -> float:  # same curve as RetailGenerator.order_count
        return 1.0 + 0.002 * max((d - self.start_date).days, 0)

    def expected_daily_revenue(self, store_index: int, d: date) -> float:
        """Expected net sales of one store on day ``d``, in the store's currency."""
        _sid, _n, _c, cc, cur, *_ = STORES[store_index]
        weight = STORE_WEIGHTS[store_index] / MEAN_STORE_WEIGHT
        december = 1.2 if d.month == 12 else 1.0
        return BASE_DAILY_REVENUE_EUR * weight * PRICE_LEVEL[cc] * PRICE_FX[cur] * self._growth(d) * december

    def expected_monthly_revenue(self, store_index: int, d: date) -> float:
        mid = d.replace(day=15)
        return self.expected_daily_revenue(store_index, mid) * calendar.monthrange(d.year, d.month)[1]

    def _stores_of(self, country_code: str) -> list[int]:
        return [i for i, s in enumerate(STORES) if s[3] == country_code]

    @staticmethod
    def _countries() -> list[str]:
        return list(dict.fromkeys(s[3] for s in STORES))

    def _supplier(self, country_code: str, kind: str) -> str:
        key = (country_code, kind)
        if key not in self._suppliers:
            fk = Faker(LOCALE[country_code])
            fk.seed_instance(self._rng("supplier", country_code, kind).getrandbits(32))
            self._suppliers[key] = fk.company()
        return self._suppliers[key]

    # ---------------------------------------------------------------- master data
    def legal_entities(self) -> list[dict]:
        rows = [
            {
                "entity_id": PARENT_ID,
                "entity_name": PARENT[1],
                "country_code": PARENT[2],
                "currency_code": PARENT[3],
                "parent_entity_id": None,
                "is_parent": True,
                "vat_rate": VAT_RATE["FI"],
                "income_tax_rate": INCOME_TAX_RATE["FI"],
            }
        ]
        for cc in self._countries():
            rows.append(
                {
                    "entity_id": entity_id(cc),
                    "entity_name": SUBSIDIARY_NAMES[cc],
                    "country_code": cc,
                    "currency_code": STORES[self._stores_of(cc)[0]][4],
                    "parent_entity_id": PARENT_ID,
                    "is_parent": False,
                    "vat_rate": VAT_RATE[cc],
                    "income_tax_rate": INCOME_TAX_RATE[cc],
                }
            )
        return rows

    def _share_capital_eur(self, country_code: str) -> int:
        return SHARE_CAPITAL_PER_STORE_EUR * len(self._stores_of(country_code))

    def opening_balances(self) -> list[dict]:
        """Opening balances other than fixed assets and retained earnings (dbt adds those).

        Amounts are signed: debit positive, credit negative. ``amount_eur_historical`` is set on
        share capital and the parent's investments: the EUR amount the parent paid in, which is
        the historical rate that equity is translated at, so the two eliminate exactly.
        """
        d = self.opening_date
        rows = []

        def add(ent: str, account: str, amount: float, cur: str, eur_hist: float | None = None) -> None:
            rows.append(
                {
                    "opening_balance_id": f"OB-{ent}-{account}",
                    "entity_id": ent,
                    "balance_date": d,
                    "account_code": account,
                    "amount": round(amount, 2),
                    "currency_code": cur,
                    "amount_eur_historical": eur_hist,
                }
            )

        investments = 0
        for cc in self._countries():
            ent, stores = entity_id(cc), self._stores_of(cc)
            cur = STORES[stores[0]][4]
            monthly = sum(self.expected_monthly_revenue(i, self.start_date) for i in stores)
            daily = sum(self.expected_daily_revenue(i, self.start_date) for i in stores)
            capital_eur = self._share_capital_eur(cc)
            investments += capital_eur
            add(ent, ACC_CASH, 1.5 * monthly, cur)
            add(ent, ACC_INVENTORY, 12 * 0.30 * daily, cur)  # ~12 days of cost of goods sold
            add(ent, ACC_SHARE_CAPITAL, -capital_eur * PRICE_FX[cur], cur, -capital_eur)
        add(PARENT_ID, ACC_CASH, PARENT_CASH_EUR, "EUR")
        add(PARENT_ID, ACC_INVESTMENTS, investments, "EUR", investments)
        add(PARENT_ID, ACC_LOAN, -LOAN_EUR, "EUR")
        add(PARENT_ID, ACC_SHARE_CAPITAL, -PARENT_SHARE_CAPITAL_EUR, "EUR", -PARENT_SHARE_CAPITAL_EUR)
        return rows

    # ---------------------------------------------------------------- fixed assets
    def _asset(self, asset_id, ent, store_id, kind, acquired, cost, life, cur) -> dict:
        return {
            "asset_id": asset_id,
            "entity_id": ent,
            "store_id": store_id,
            "asset_class": kind,
            "acquired_date": acquired,
            "cost": round(cost, 2),
            "useful_life_months": life,
            "currency_code": cur,
        }

    def opening_fixed_assets(self) -> list[dict]:
        """Fit-out and equipment of each store, bought when it opened, plus head-office IT."""
        rows = []
        for i, (sid, _n, _c, cc, cur, *_rest) in enumerate(STORES):
            opened = self.start_date - timedelta(days=365 * (1 + i % 4))  # as RetailGenerator.stores
            scale = STORE_WEIGHTS[i] / MEAN_STORE_WEIGHT * PRICE_LEVEL[cc] * PRICE_FX[cur]
            ent = entity_id(cc)
            rows.append(self._asset(f"FA-{sid}-FIT", ent, sid, "fit_out", opened, FIT_OUT_EUR * scale,
                                    FIT_OUT_LIFE, cur))  # fmt: skip
            rows.append(self._asset(f"FA-{sid}-EQP", ent, sid, "equipment", opened, EQUIPMENT_EUR * scale,
                                    EQUIPMENT_LIFE, cur))  # fmt: skip
        rows.append(self._asset("FA-WCG-IT", PARENT_ID, None, "it_equipment",
                                self.start_date - timedelta(days=400), 20_000, 36, "EUR"))  # fmt: skip
        return rows

    def fixed_assets_acquired_on(self, d: date) -> list[dict]:
        """Replacement espresso machines, paid in cash on delivery (about one per store a year)."""
        rows = []
        for sid, _n, _c, cc, cur, *_rest in STORES:
            rng = self._rng("capex", sid, d)
            if rng.random() < 1 / 365:
                cost = REPLACEMENT_EUR * PRICE_LEVEL[cc] * PRICE_FX[cur] * rng.uniform(0.85, 1.15)
                rows.append(self._asset(f"FA-{sid}-{d:%Y%m%d}", entity_id(cc), sid, "equipment", d, cost,
                                        EQUIPMENT_LIFE, cur))  # fmt: skip
        return rows

    # ---------------------------------------------------------------- supplier invoices
    def _invoice(self, ent, cc, store_id, kind, d, due_days, net, vat_rate, cur, n=0) -> dict:
        net = round(net, 2)
        vat = round(net * vat_rate, 2)
        return {
            "invoice_id": f"INV-{ent}-{store_id or 'HQ'}-{kind[:3].upper()}-{d:%Y%m%d}-{n}",
            "entity_id": ent,
            "store_id": store_id,
            "supplier_name": self._supplier(cc, kind),
            "expense_type": kind,
            "account_code": EXPENSE_ACCOUNT[kind],
            "invoice_date": d,
            "due_date": d + timedelta(days=due_days),
            "net_amount": net,
            "vat_amount": vat,
            "gross_amount": round(net + vat, 2),
            "currency_code": cur,
        }

    def ap_invoices_on(self, d: date) -> list[dict]:
        rows = []
        years = d.year - self.start_date.year  # rent is indexed every January
        for i, (sid, _n, _c, cc, cur, *_rest) in enumerate(STORES):
            ent = entity_id(cc)
            if d.day == 1:  # rent: VAT exempt, paid on the invoice date
                rent = RENT_SHARE * self.expected_monthly_revenue(i, self.start_date)
                rows.append(self._invoice(ent, cc, sid, "rent", d, 0, rent * (1 + RENT_INDEXATION) ** years,
                                          0.0, cur))  # fmt: skip
            if is_month_end(d):  # utilities: more heating and lighting in winter
                winter = 0.8 + 0.4 * (1 if d.month in (11, 12, 1, 2, 3) else 0)
                amount = UTILITIES_SHARE * self.expected_monthly_revenue(i, d) * winter
                rows.append(self._invoice(ent, cc, sid, "utilities", d, 14, amount, VAT_RATE[cc], cur))
            rng = self._rng("maintenance", sid, d)
            if rng.random() < 2 / 30:  # repairs and supplies, about twice a month
                amount = MAINTENANCE_SHARE / 2 * self.expected_monthly_revenue(i, d) * rng.uniform(0.4, 1.6)
                rows.append(self._invoice(ent, cc, sid, "maintenance", d, 30, amount, VAT_RATE[cc], cur))
        if d.day == 15:
            for cc in self._countries():
                stores = self._stores_of(cc)
                amount = MARKETING_SHARE * sum(self.expected_monthly_revenue(i, d) for i in stores)
                rows.append(self._invoice(entity_id(cc), cc, None, "marketing", d, 30,
                                          amount * self._rng("marketing", cc, d).uniform(0.7, 1.3),
                                          VAT_RATE[cc], STORES[stores[0]][4]))  # fmt: skip
        if d.day == 1:
            rows.append(self._invoice(PARENT_ID, "FI", None, "rent", d, 0, HQ_RENT_EUR, 0.0, "EUR"))
        if d.day == 5:
            rows.append(self._invoice(PARENT_ID, "FI", None, "software", d, 14, HQ_SOFTWARE_EUR,
                                      VAT_RATE["FI"], "EUR"))  # fmt: skip
        if d.day == 20:
            amount = HQ_ADVISORY_EUR * self._rng("advisory", d).uniform(0.6, 1.8)
            rows.append(
                self._invoice(PARENT_ID, "FI", None, "advisory", d, 30, amount, VAT_RATE["FI"], "EUR")
            )
        return rows

    # ---------------------------------------------------------------- payroll
    def payroll_runs_on(self, d: date) -> list[dict]:
        """Monthly payroll per store (and head office), paid on the last day of the month.

        Aggregated per store: no employee-level data, so no personal data.
        """
        if not is_month_end(d):
            return []

        def run(ent, store_id, cc, gross, cur) -> dict:
            gross = round(gross, 2)
            withholding = round(gross * WITHHOLDING_RATE, 2)
            return {
                "payroll_run_id": f"PAY-{ent}-{store_id or 'HQ'}-{d:%Y%m}",
                "entity_id": ent,
                "store_id": store_id,
                "period_month": d.replace(day=1),
                "pay_date": d,
                "gross_salaries": gross,
                "employer_contributions": round(gross * EMPLOYER_CONTRIBUTION_RATE[cc], 2),
                "withholding_tax": withholding,
                "net_pay": round(gross - withholding, 2),
                "currency_code": cur,
            }

        rows = []
        for i, (sid, _n, _c, cc, cur, *_rest) in enumerate(STORES):
            gross = (
                PAYROLL_SHARE
                * self.expected_monthly_revenue(i, d)
                * self._rng("pay", sid, d).uniform(0.97, 1.03)
            )
            rows.append(run(entity_id(cc), sid, cc, gross, cur))
        rows.append(run(PARENT_ID, None, "FI", HQ_PAYROLL_EUR, "EUR"))
        return rows

    # ---------------------------------------------------------------- financing
    def loan_balance(self, d: date) -> float:
        """Outstanding loan at the start of day ``d`` (repayments on earlier quarter ends)."""
        repayments, q = 0, month_end(self.start_date)
        while q < d:
            if is_quarter_end(q) and q > self.opening_date:
                repayments += 1
            q = month_end(q + timedelta(days=1))
        return max(LOAN_EUR - LOAN_REPAYMENT_EUR * repayments, 0.0)

    def financing_transactions_on(self, d: date) -> list[dict]:
        """The parent's bank loan: monthly interest, and a repayment at each quarter end."""
        if not is_month_end(d):
            return []
        balance = self.loan_balance(d)
        rows = [
            {
                "transaction_id": f"FIN-{PARENT_ID}-INT-{d:%Y%m}",
                "entity_id": PARENT_ID,
                "transaction_date": d,
                "transaction_type": "interest",
                "counterparty": LENDER,
                "amount": round(balance * LOAN_RATE / 12, 2),
                "currency_code": "EUR",
            }
        ]
        if is_quarter_end(d) and balance > 0:
            rows.append(
                {
                    "transaction_id": f"FIN-{PARENT_ID}-REP-{d:%Y%m}",
                    "entity_id": PARENT_ID,
                    "transaction_date": d,
                    "transaction_type": "repayment",
                    "counterparty": LENDER,
                    "amount": float(min(LOAN_REPAYMENT_EUR, balance)),
                    "currency_code": "EUR",
                }
            )
        return rows

    # ---------------------------------------------------------------- intercompany
    def intercompany_charges_on(self, d: date) -> list[dict]:
        """Monthly management fee from the parent to each subsidiary, invoiced and settled in EUR
        on the last day of the month. dbt converts it to the subsidiary's currency."""
        if not is_month_end(d):
            return []
        rows = []
        for cc in self._countries():
            stores = self._stores_of(cc)
            cur = STORES[stores[0]][4]
            expected_eur = sum(self.expected_monthly_revenue(i, d) for i in stores) / PRICE_FX[cur]
            rows.append(
                {
                    "charge_id": f"IC-{PARENT_ID}-{entity_id(cc)}-{d:%Y%m}",
                    "from_entity_id": PARENT_ID,
                    "to_entity_id": entity_id(cc),
                    "charge_date": d,
                    "charge_type": "management_fee",
                    "amount_eur": round(MANAGEMENT_FEE_SHARE * expected_eur, 2),
                }
            )
        return rows
