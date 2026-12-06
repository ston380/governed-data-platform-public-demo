"""The vocabulary the model may use: metrics and group-bys from the semantic manifest.

Everything comes from transform/target/semantic_manifest.json (labels, descriptions and the Power BI
format in meta.format), so a metric added to _metrics.yml reaches the chat without code changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

# Metrics the chat leaves out, with the reason.
EXCLUDED_METRICS = {
    "net_revenue_py": "needs a year of history",
    "net_revenue_yoy_pct": "needs a year of history",
}
# Group-bys the chat leaves out: the model picked the code where the name reads better.
EXCLUDED_GROUP_BY = {
    "store__country_code": "store__country_name says the same in words",
}
# Metric and group-by pairs MetricFlow can join but that give no answer.
EXCLUDED_PAIRS = {
    ("rainy_day_revenue_uplift_pct", "store_day__is_rainy_day"): "it already compares rainy and dry days",
} | {
    (share, product): "a product group's share by product is only 0 or 100 %"
    for share in ("beverages_unit_share", "food_unit_share", "retail_unit_share")
    for product in ("product__category", "product__product_group", "product__product_name")
}
# The financial-statement metrics (meta.domain finance) and their semantic models stay out of the
# public chat for now: a longer prompt costs more per question, and the chat is about the sales.
EXCLUDED_DOMAINS = {"finance"}
EXCLUDED_MODELS = {"financial_statements", "legal_entities"}
TIME_GRAINS = ("day", "week", "month", "quarter", "year")


@dataclass(frozen=True)
class Metric:
    name: str
    label: str
    description: str
    kind: str  # how the page formats it: eur, pct, pct_signed, int, number


@dataclass(frozen=True)
class GroupBy:
    name: str  # MetricFlow group-by name, e.g. store__country_name or metric_time__month
    label: str
    description: str


@dataclass(frozen=True)
class Catalog:
    metrics: dict[str, Metric]
    group_by: dict[str, GroupBy]
    # metric -> the group-bys it can be grouped by; empty until with_reach() fills it from MetricFlow
    reach: dict[str, frozenset[str]] = field(default_factory=dict)

    def can_group(self, metric: str, group_by: str) -> bool:
        if group_by.startswith("metric_time__") or metric not in self.reach:
            return True
        return group_by in self.reach[metric]

    def families(self) -> list[tuple[list[str], list[str]]]:
        """Metrics that share the same group-bys, in catalog order: [(metrics, non-time group-bys)]."""
        groups: dict[frozenset[str], list[str]] = {}
        everything = frozenset(g for g in self.group_by if not g.startswith("metric_time__"))
        for m in self.metrics:
            groups.setdefault(self.reach.get(m, everything) & everything, []).append(m)
        return [(names, sorted(gb)) for gb, names in groups.items()]


def with_reach(catalog: Catalog, reach: Callable[[str], frozenset[str]]) -> Catalog:
    """The catalog with each metric's group-bys, from MetricFlow (Compiler.reach)."""
    return replace(
        catalog,
        reach={
            m: frozenset(
                g
                for g in catalog.group_by
                if (g.startswith("metric_time__") or g in reach(m)) and (m, g) not in EXCLUDED_PAIRS
            )
            for m in catalog.metrics
        },
    )


def value_kind(fmt: str | None) -> str:
    """The page's number format, from the Power BI format string in meta.format."""
    fmt = fmt or ""
    if "%" in fmt:
        return "pct_signed" if fmt.startswith("+") else "pct"
    if "€" in fmt:
        return "eur"
    return "int" if fmt == "#,0" else "number"


def _label(entity: str, dimension: str) -> str:
    words = dimension.replace("_", " ")
    if words.startswith("is "):
        words = words[3:] + "?"
    prefix = {"order_line": "order", "store_day": "weather"}.get(entity, entity)
    return f"{prefix.replace('_', ' ').capitalize()} {words}"


def load(manifest: dict) -> Catalog:
    metrics = {}
    for m in manifest["metrics"]:
        meta = (m.get("config") or {}).get("meta") or {}
        if m["name"] in EXCLUDED_METRICS or meta.get("domain") in EXCLUDED_DOMAINS:
            continue
        metrics[m["name"]] = Metric(
            name=m["name"],
            label=m.get("label") or m["name"],
            description=m.get("description") or "",
            kind=value_kind(meta.get("format")),
        )

    group_by = {
        f"metric_time__{grain}": GroupBy(f"metric_time__{grain}", grain.capitalize(), f"Time, by {grain}")
        for grain in TIME_GRAINS
    }
    for model in manifest["semantic_models"]:
        if model["name"] in EXCLUDED_MODELS:
            continue
        primary = next(e["name"] for e in model["entities"] if e["type"] == "primary")
        for d in model["dimensions"]:
            if d["type"] != "categorical":
                continue  # dates are queried through metric_time
            name = f"{primary}__{d['name']}"
            if name in EXCLUDED_GROUP_BY:
                continue
            group_by[name] = GroupBy(
                name, d.get("label") or _label(primary, d["name"]), d.get("description") or ""
            )
    return Catalog(metrics=metrics, group_by=dict(sorted(group_by.items())))
