"""The vocabulary the model may use: metrics and group-bys from the semantic manifest.

Everything comes from transform/target/semantic_manifest.json (labels, descriptions and the Power BI
format in meta.format), so a metric added to _metrics.yml reaches the chat without code changes.
"""

from __future__ import annotations

from dataclasses import dataclass

# Metrics the chat leaves out, with the reason.
EXCLUDED_METRICS = {
    "net_revenue_py": "needs a year of history",
    "net_revenue_yoy_pct": "needs a year of history",
}
# Group-bys the chat leaves out: the model picked the code where the name reads better.
EXCLUDED_GROUP_BY = {
    "store__country_code": "store__country_name says the same in words",
}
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
        if m["name"] in EXCLUDED_METRICS:
            continue
        meta = (m.get("config") or {}).get("meta") or {}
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
