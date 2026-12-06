"""Check the semantic layer against independent SQL on the gold tables.

Each case runs one `mf query` and one hand-written SQL query (through `dbt show`, so the same
Athena connection and identity) and compares every value. The SQL is written from the Power BI
measure definitions, not from the MetricFlow YAML, so a wrong metric definition fails here.

The date ranges follow the data: the daily case covers every day with two full 30-day windows of
history (60 days) up to the last sales date, the monthly window case every month with a full window.
A case that returns no rows fails, so a too-short history can't pass by comparing nothing.

usage (from transform/, after `dbt parse`):  uv run python ../scripts/check_semantic_parity.py
CI runs it after the build in the ci_* schemas (.github/workflows/ci.yml).
"""

from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

REL_TOL = 1e-9  # values are exact decimals or doubles of them
ABS_TOL = 0.005  # half a cent on EUR amounts

# Placeholders in the cases, filled in from the data by bounds(): DAILY_FROM is the first day with
# 60 days of history, DAILY_TO the last sales date, MONTH_FROM the first month whose last day has a
# full 30-day window.
PLACEHOLDERS = ("DAILY_FROM", "DAILY_TO", "MONTH_FROM")


@dataclass
class Case:
    name: str
    metrics: list[str]
    group_by: list[str]
    sql: str  # columns: the group-by values first, then the metrics, in the same order
    where: str | None = None


DAILY = """
with days as (
    select calendar_date as d from {{ ref('dim_date') }}
    where calendar_date <= (select max(order_date) from {{ ref('fct_sales') }})
),
daily as (
    select
        days.d,
        coalesce(sum(f.net_revenue_eur), 0) as nr,
        coalesce(sum(f.gross_margin_eur), 0) as gm,
        count(distinct case when f.is_completed then f.order_id end) as o
    from days left join {{ ref('fct_sales') }} as f on f.order_date = days.d
    group by days.d
),
w as (
    select
        d, nr,
        sum(nr) over (order by d rows between 6 preceding and current row) as nr7,
        sum(nr) over (order by d rows between 29 preceding and current row) as nr30,
        sum(nr) over (order by d rows between 59 preceding and 30 preceding) as nr_prev30,
        sum(gm) over (order by d rows between 29 preceding and current row) as gm30,
        sum(o) over (order by d rows between 29 preceding and current row) as o30,
        sum(nr) over (partition by date_trunc('month', d) order by d) as mtd
    from daily
)
select
    d, mtd, nr7 / 7e0, (nr - nr7 / 7e0) / (nr7 / 7e0), nr30, nr30 / 30e0, nr_prev30,
    (nr30 - nr_prev30) / cast(nr_prev30 as double), o30 / 30e0, gm30,
    gm30 / cast(nr30 as double), nr30 / cast(o30 as double)
from w
where d between date 'DAILY_FROM' and date 'DAILY_TO'
"""

# Repeated SQL fragments of the Power BI definitions (f = fct_sales).
COMPLETED = "count(distinct case when f.is_completed then f.order_id end)"
UNITS = "sum(case when f.is_completed then f.quantity else 0 end)"
DISCOUNT = "sum(case when f.is_completed then f.discount_amount_eur else 0 end)"
RETURN_RATE = (
    "count(distinct case when f.order_status = 'returned' then f.order_id end)"
    " / cast(count(distinct f.order_id) as double)"
)
# a product group's share of the units sold (f = fct_sales, p = dim_product)
SHARE = (
    "sum(case when f.is_completed and p.product_group = '{group}' then f.quantity else 0 end)"
    " / cast(sum(case when f.is_completed then f.quantity else 0 end) as double)"
)
GUEST_SHARE = (
    "count(distinct case when f.is_completed and f.customer_key = '-1' then f.order_id end)"
    f" / cast({COMPLETED} as double)"
)

# Financial-statement metrics, from the DAX in the "Financial analysis" folder (x = the rows of
# fct_financial_statements with the group key k and is_last, the last month end of k's rows).
FS_FLOWS = {
    "revenue": ("PL10", "PL12"),
    "gross_profit": ("PL25",),
    "ebitda": ("PL60",),
    "operating_profit": ("PL75",),
    "profit_before_tax": ("PL85",),
    "net_profit": ("PL95",),
    "operating_cash_flow": ("CD59",),
    "free_cash_flow": ("CD59", "CD60"),
}
FS_COSTS = {  # shown as positive amounts
    "cost_of_sales": ("PL20",),
    "operating_expenses": ("PL30", "PL40", "PL50", "PL55"),
    "staff_costs": ("PL30",),
    "depreciation": ("PL70",),
    "finance_costs": ("PL80",),
    "income_tax": ("PL90",),
    "capital_expenditure": ("CD60",),
}
FS_BALANCES = {  # at the last month end
    "total_assets": ("BS50",),
    "current_assets": ("BS49",),
    "cash_and_equivalents": ("BS40",),
    "inventories": ("BS20",),
    "receivables": ("BS30",),
    "trade_payables": ("BS80",),
    "current_liabilities": ("BS80", "BS85"),
    "total_liabilities": ("BS89",),
    "borrowings": ("BS70",),
    "total_equity": ("BS69",),
}


def _lines(codes: tuple[str, ...]) -> str:
    return "x.line_code in (" + ", ".join(f"'{c}'" for c in codes) + ")"


FS = (
    {m: f"sum(case when {_lines(c)} then x.amount_eur end)" for m, c in FS_FLOWS.items()}
    | {m: f"-sum(case when {_lines(c)} then x.amount_eur end)" for m, c in FS_COSTS.items()}
    | {m: f"sum(case when x.is_last and {_lines(c)} then x.amount_eur end)" for m, c in FS_BALANCES.items()}
    | {
        "period_days": "sum(case when x.line_code = 'PL95'"
        " then date_diff('day', x.period_start_date, x.period_end_date) + 1 end)"
        " / cast(count(distinct case when x.line_code = 'PL95' then x.entity_id end) as double)"
    }
)
FS_RATIOS = {  # metric: (numerator, denominator)
    "gross_profit_margin_pct": ("gross_profit", "revenue"),
    "ebitda_margin_pct": ("ebitda", "revenue"),
    "operating_margin_pct": ("operating_profit", "revenue"),
    "net_profit_margin_pct": ("net_profit", "revenue"),
    "staff_cost_ratio_pct": ("staff_costs", "revenue"),
    "effective_tax_rate_pct": ("income_tax", "profit_before_tax"),
    "interest_cover": ("operating_profit", "finance_costs"),
    "cash_conversion_pct": ("operating_cash_flow", "ebitda"),
    "current_ratio": ("current_assets", "current_liabilities"),
    "equity_ratio_pct": ("total_equity", "total_assets"),
    "debt_to_equity": ("borrowings", "total_equity"),
}
FS |= {m: f"cast({FS[n]} as double) / nullif({FS[d]}, 0)" for m, (n, d) in FS_RATIOS.items()}
FS |= {
    m: expr.format(**{k: f"({v})" for k, v in FS.items()})
    for m, expr in {
        "net_debt": "{borrowings} - {cash_and_equivalents}",
        "working_capital": "{current_assets} - {current_liabilities}",
        "quick_ratio": "({current_assets} - {inventories}) / nullif({current_liabilities}, 0)",
        "net_debt_to_ebitda": (
            "({borrowings} - {cash_and_equivalents}) * {period_days} / nullif({ebitda} * 365, 0)"
        ),
        "roe_pct": "{net_profit} * 365 / nullif({period_days} * {total_equity}, 0)",
        "roa_pct": "{net_profit} * 365 / nullif({period_days} * {total_assets}, 0)",
        "asset_turnover": "{revenue} * 365 / nullif({period_days} * {total_assets}, 0)",
        "dso_days": "{receivables} * {period_days} / nullif({revenue}, 0)",
        "dio_days": "{inventories} * {period_days} / nullif({cost_of_sales}, 0)",
        "dpo_days": "{trade_payables} * {period_days} / nullif({cost_of_sales}, 0)",
    }.items()
}
FS["cash_conversion_cycle_days"] = f"({FS['dso_days']}) + ({FS['dio_days']}) - ({FS['dpo_days']})"


def fs_case(name: str, metrics: list[str], group_by: str, key: str, join: str = "") -> Case:
    sql = f"""
    with x as (
        select
            s.*,
            {key} as k,
            s.month_end_date = max(s.month_end_date) over (partition by {key}) as is_last
        from {{{{ ref('fct_financial_statements') }}}} as s
        {join}
    )
    select x.k, {", ".join(FS[m] for m in metrics)}
    from x
    group by x.k
    """
    return Case(name, metrics, [group_by], sql)


CASES = [
    Case(
        "core metrics by month",
        [
            "net_revenue",
            "gross_margin",
            "gross_margin_pct",
            "cost_of_goods_sold",
            "orders",
            "units_sold",
            "average_order_value",
            "avg_unit_price",
            "discount_amount",
            "discount_pct",
            "return_rate",
            "active_customers",
            "guest_order_share",
        ],
        ["metric_time__month"],
        """
        select
            date_trunc('month', f.order_date),
            sum(f.net_revenue_eur), sum(f.gross_margin_eur),
            sum(f.gross_margin_eur) / cast(sum(f.net_revenue_eur) as double),
            sum(f.net_revenue_eur) - sum(f.gross_margin_eur),
            COMPLETED,
            UNITS,
            sum(f.net_revenue_eur) / cast(COMPLETED as double),
            sum(f.net_revenue_eur) / cast(UNITS as double),
            DISCOUNT,
            DISCOUNT / cast(sum(f.net_revenue_eur) + DISCOUNT as double),
            RETURN_RATE,
            count(distinct case when f.is_completed and f.customer_key <> '-1' then c.customer_id end),
            GUEST_SHARE
        from {{ ref('fct_sales') }} as f
        left join {{ ref('dim_customer') }} as c on f.customer_key = c.customer_key
        group by 1
        """.replace("COMPLETED", COMPLETED)
        .replace("UNITS", UNITS)
        .replace("DISCOUNT", DISCOUNT)
        .replace("RETURN_RATE", RETURN_RATE)
        .replace("GUEST_SHARE", GUEST_SHARE),
    ),
    Case(
        "rolling and to-date metrics by day",
        [
            "net_revenue_mtd",
            "net_revenue_7d_avg",
            "net_revenue_vs_7d_avg_pct",
            "net_revenue_30d",
            "net_revenue_30d_avg",
            "net_revenue_prev_30d",
            "net_revenue_30d_growth_pct",
            "orders_30d_avg",
            "gross_margin_30d",
            "gross_margin_pct_30d",
            "average_order_value_30d",
        ],
        ["metric_time__day"],
        DAILY,
        where="{{ TimeDimension('metric_time', 'day') }} between date 'DAILY_FROM' and date 'DAILY_TO'",
    ),
    Case(
        "30-day window by month ends on the month's last day, or the last sales date",
        ["net_revenue_30d"],
        ["metric_time__month"],
        """
        select date_trunc('month', d.calendar_date), sum(f.net_revenue_eur)
        from {{ ref('dim_date') }} as d
        join {{ ref('fct_sales') }} as f
            on f.order_date between d.calendar_date - interval '29' day and d.calendar_date
        where
            d.calendar_date = least(d.month_end_date, (select max(order_date) from {{ ref('fct_sales') }}))
            and d.calendar_date >= date 'MONTH_FROM'
        group by 1
        """,
        where="{{ TimeDimension('metric_time', 'month') }} >= date 'MONTH_FROM'",
    ),
    Case(
        "weather metrics by month",
        ["revenue_per_store_day", "avg_temperature_c", "rainy_day_revenue_uplift_pct"],
        ["metric_time__month"],
        """
        select
            date_trunc('month', weather_date),
            avg(cast(net_revenue_eur as double)),
            avg(temp_mean_c),
            (avg(case when is_rainy_day then cast(net_revenue_eur as double) end)
                - avg(case when not is_rainy_day then cast(net_revenue_eur as double) end))
                / avg(case when not is_rainy_day then cast(net_revenue_eur as double) end)
        from {{ ref('fct_daily_store_weather') }}
        group by 1
        """,
    ),
    Case(
        "metrics through dimension joins",
        ["net_revenue", "return_rate", "guest_order_share"],
        ["store__region", "product__product_group"],
        """
        select
            s.region, p.product_group, sum(f.net_revenue_eur), RETURN_RATE, GUEST_SHARE
        from {{ ref('fct_sales') }} as f
        join {{ ref('dim_store') }} as s on f.store_key = s.store_key
        join {{ ref('dim_product') }} as p on f.product_key = p.product_key
        group by 1, 2
        """.replace("RETURN_RATE", RETURN_RATE).replace("GUEST_SHARE", GUEST_SHARE),
    ),
    Case(
        "sales by the weather of the store and day",
        ["net_revenue", "orders", "average_order_value"],
        ["store_day__temperature_band", "product__product_group"],
        """
        select
            w.temperature_band, p.product_group, sum(f.net_revenue_eur), COMPLETED,
            sum(f.net_revenue_eur) / cast(COMPLETED as double)
        from {{ ref('fct_sales') }} as f
        left join {{ ref('fct_daily_store_weather') }} as w
            on f.store_key = w.store_key and f.date_key = w.date_key
        join {{ ref('dim_product') }} as p on f.product_key = p.product_key
        group by 1, 2
        """.replace("COMPLETED", COMPLETED),
    ),
    Case(
        "per-day and product-mix metrics by the weather of the store and day",
        [
            "units_per_selling_day",
            "net_revenue_per_selling_day",
            "orders_per_selling_day",
            "beverages_unit_share",
            "food_unit_share",
            "retail_unit_share",
        ],
        ["store_day__temperature_band"],
        """
        select
            w.temperature_band,
            UNITS / cast(DAYS as double),
            sum(f.net_revenue_eur) / cast(DAYS as double),
            COMPLETED / cast(DAYS as double),
            SHARE('Beverages'), SHARE('Food'), SHARE('Retail')
        from {{ ref('fct_sales') }} as f
        left join {{ ref('fct_daily_store_weather') }} as w
            on f.store_key = w.store_key and f.date_key = w.date_key
        join {{ ref('dim_product') }} as p on f.product_key = p.product_key
        group by 1
        """.replace("UNITS", UNITS)
        .replace("COMPLETED", COMPLETED)
        .replace(
            "DAYS",
            "count(distinct case when f.is_completed"
            " then f.store_key || '-' || cast(f.date_key as varchar) end)",
        )
        .replace("SHARE('Beverages')", SHARE.format(group="Beverages"))
        .replace("SHARE('Food')", SHARE.format(group="Food"))
        .replace("SHARE('Retail')", SHARE.format(group="Retail")),
    ),
    fs_case(
        "financial statement metrics by month",
        list(FS),
        "metric_time__month",
        "date_trunc('month', s.month_end_date)",
    ),
    fs_case(
        "financial statement metrics by legal entity, balances at the last month end",
        list(FS),
        "legal_entity__entity_name",
        "e.entity_name",
        "join {{ ref('dim_legal_entity') }} as e on s.entity_id = e.entity_id",
    ),
    fs_case(
        "balances and annualised ratios by quarter take each quarter's last month end",
        ["total_assets", "total_equity", "net_debt", "period_days", "roe_pct", "net_debt_to_ebitda"]
        + ["dso_days"],
        "metric_time__quarter",
        "date_trunc('quarter', s.month_end_date)",
    ),
]


def run(cmd: list[str]) -> str:
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        sys.exit(f"command failed: {' '.join(cmd[:4])} ...\n{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    return out.stdout


def key(value: str) -> str:
    """Normalise a group-by value: MetricFlow prints timestamps, dbt show prints dates."""
    return str(value).replace("T00:00:00", "").replace(" 00:00:00.000", "").replace(" 00:00:00", "")


def bounds() -> dict[str, str]:
    text = run(
        [
            "dbt",
            "show",
            "--quiet",
            "--output",
            "json",
            "--inline",
            "select min(order_date) as first, max(order_date) as last from {{ ref('fct_sales') }}",
        ]
    )
    row = json.loads(text[text.index("{") :])["show"][0]
    first, last = date.fromisoformat(str(row["first"])[:10]), date.fromisoformat(str(row["last"])[:10])
    month = first + timedelta(days=29)  # the first day with a full 30-day window
    return {
        "DAILY_FROM": str(first + timedelta(days=59)),
        "DAILY_TO": str(last),
        "MONTH_FROM": str(month.replace(day=1)),  # its last day is on or after day 30 of history
    }


def fill(case: Case, values: dict[str, str]) -> Case:
    sql, where = case.sql, case.where
    for name in PLACEHOLDERS:
        sql = sql.replace(name, values[name])
        where = where and where.replace(name, values[name])
    return replace(case, sql=sql, where=where)


def mf_rows(case: Case, tmp: Path) -> dict[tuple, list]:
    out = tmp / "mf.csv"
    cmd = ["mf", "query", "--quiet", "--metrics", ",".join(case.metrics)]
    cmd += ["--group-by", ",".join(case.group_by), "--csv", str(out)]
    if case.where:
        cmd += ["--where", case.where]
    run(cmd)
    with out.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {tuple(key(r[g]) for g in case.group_by): [r[m] for m in case.metrics] for r in rows}


def sql_rows(case: Case) -> dict[tuple, list]:
    text = run(["dbt", "show", "--quiet", "--inline", case.sql, "--limit", "-1", "--output", "json"])
    rows = json.loads(text[text.index("{") :])["show"]
    n = len(case.group_by)
    result = {}
    for r in rows:
        values = list(r.values())
        result[tuple(key(v) for v in values[:n])] = values[n:]
    return result


def same(a, b) -> bool:
    if a in ("", None) or b in ("", None):
        return a in ("", None) and b in ("", None)
    x, y = float(a), float(b)
    return math.isclose(x, y, rel_tol=REL_TOL, abs_tol=ABS_TOL)


def main() -> int:
    os.environ.setdefault("PYTHONUTF8", "1")
    failed = 0
    values = bounds()
    print("ranges: " + ", ".join(f"{k}={v}" for k, v in values.items()))
    with tempfile.TemporaryDirectory() as tmp:
        for case in (fill(c, values) for c in CASES):
            mf, sql = mf_rows(case, Path(tmp)), sql_rows(case)
            problems = [] if mf or sql else ["no rows: not enough history for this case"]
            if mf.keys() != sql.keys():
                problems.append(
                    f"rows differ: only in mf {sorted(mf.keys() - sql.keys())[:5]}, "
                    f"only in SQL {sorted(sql.keys() - mf.keys())[:5]}"
                )
            for k in sorted(mf.keys() & sql.keys()):
                for metric, a, b in zip(case.metrics, mf[k], sql[k], strict=True):
                    if not same(a, b):
                        problems.append(f"{k} {metric}: mf {a} vs SQL {b}")
            status = "FAIL" if problems else "ok  "
            print(f"{status} {case.name}: {len(mf)} row(s) x {len(case.metrics)} metric(s)")
            for p in problems[:10]:
                print(f"       {p}")
            failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
