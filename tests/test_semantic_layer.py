"""Static checks on the semantic layer (transform/models/gold/_semantic.yml and _metrics.yml).

They read the YAML and the Power BI TMDL only (no warehouse), so they run in the lint-test job.
The metric values are checked against SQL after the CI build (scripts/check_semantic_parity.py),
and `mf validate-configs` runs every semantic model, dimension and metric against Athena there.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from scripts.check_semantic_parity import CASES
from scripts.gen_measures_dax import TMDL, parse_measures

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "transform" / "models" / "gold"
SEMANTIC_MODELS = yaml.safe_load((GOLD / "_semantic.yml").read_text(encoding="utf-8"))["semantic_models"]
METRICS = yaml.safe_load((GOLD / "_metrics.yml").read_text(encoding="utf-8"))["metrics"]
GOLD_MODELS = {
    m["name"]: m
    for path in GOLD.rglob("*.yml")
    for m in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("models", [])
}
DAX = {name: props for name, _, _, props in parse_measures(TMDL.read_text(encoding="utf-8"))}

# DAX folders whose measures are business definitions: each one is mirrored by a metric or listed here.
MIRRORED_FOLDERS = {"Core", "Time intelligence", "Time intelligence\\Rolling", "Weather"} | {
    f"Financial analysis\\{sub}" for sub in ("Income statement", "Cash flow", "Balance sheet", "Ratios")
}
NOT_MIRRORED = {
    "Country Revenue Share %": "share of a grand total (REMOVEFILTERS): not expressible in MetricFlow",
    "Category Revenue Share %": "share of a grand total (REMOVEFILTERS): not expressible in MetricFlow",
    "Net Revenue Rolling Avg": "window depends on the report's granularity slicer",
    "Net Revenue vs Rolling Avg %": "built on Net Revenue Rolling Avg",
}
# Metrics the parity check can't compare yet, with the reason.
NOT_IN_PARITY = {
    "net_revenue_py": "needs a year of history",
    "net_revenue_yoy_pct": "needs a year of history",
}
# Words Athena (Trino) reserves, plus type names: entity and dimension names become unquoted SQL
# aliases in MetricFlow's queries, so `order` as an entity broke every query grouped by it.
RESERVED = set(
    [
        "alter",
        "and",
        "as",
        "between",
        "by",
        "case",
        "cast",
        "constraint",
        "create",
        "cross",
        "cube",
        "current_date",
        "current_time",
        "current_timestamp",
        "current_user",
        "deallocate",
        "delete",
        "describe",
        "distinct",
        "drop",
        "else",
        "end",
        "escape",
        "except",
        "execute",
        "exists",
        "extract",
        "false",
        "for",
        "from",
        "full",
        "group",
        "grouping",
        "having",
        "in",
        "inner",
        "insert",
        "intersect",
        "into",
        "is",
        "join",
        "left",
        "like",
        "localtime",
        "localtimestamp",
        "natural",
        "normalize",
        "not",
        "null",
        "on",
        "or",
        "order",
        "outer",
        "prepare",
        "recursive",
        "right",
        "rollup",
        "select",
        "skip",
        "table",
        "then",
        "trim",
        "true",
        "uescape",
        "union",
        "unnest",
        "using",
        "values",
        "when",
        "where",
        "with",
        "date",
        "time",
        "timestamp",
        "interval",
        "year",
        "month",
        "day",
        "user",
    ]
)
IDENT = re.compile(r"[a-z_][a-z0-9_]*")


def _meta(metric: dict) -> dict:
    return (metric.get("config") or {}).get("meta") or {}


def _mirrored() -> dict[str, str]:
    return {_meta(m)["power_bi_measure"]: m["name"] for m in METRICS if _meta(m).get("power_bi_measure")}


def _columns_used(item: dict, model_columns: set[str]) -> set[str]:
    """Gold columns an entity, dimension or measure reads: its name, or the identifiers of its expr."""
    expr = str(item.get("expr", item["name"]))
    return {word for word in IDENT.findall(expr.lower()) if word in model_columns}


@pytest.mark.parametrize("metric", METRICS, ids=lambda m: m["name"])
def test_every_metric_has_a_label_and_a_description(metric):
    assert metric.get("label"), f"{metric['name']}: add a label (the name shown to people)"
    assert metric.get("description"), f"{metric['name']}: add a description"


def test_every_power_bi_measure_named_by_a_metric_exists():
    missing = sorted(set(_mirrored()) - set(DAX))
    assert not missing, f"meta.power_bi_measure names no measure in _Measures.tmdl: {missing}"


def test_every_business_measure_is_mirrored_or_listed():
    business = {name for name, props in DAX.items() if props.get("displayFolder") in MIRRORED_FOLDERS}
    unmirrored = sorted(business - set(_mirrored()) - set(NOT_MIRRORED))
    assert not unmirrored, (
        f"DAX measures with no metric: {unmirrored}. Add a metric with meta.power_bi_measure, "
        "or list the measure in NOT_MIRRORED with the reason"
    )
    stale = sorted(set(NOT_MIRRORED) - business)
    assert not stale, f"NOT_MIRRORED lists measures that are gone or moved: {stale}"


def test_each_power_bi_measure_is_mirrored_once():
    names = [_meta(m)["power_bi_measure"] for m in METRICS if _meta(m).get("power_bi_measure")]
    assert len(names) == len(set(names)), "two metrics claim the same Power BI measure"


def test_every_mirrored_metric_is_in_the_parity_check():
    checked = {metric for case in CASES for metric in case.metrics}
    mirrored = set(_mirrored().values())
    unchecked = sorted(mirrored - checked - set(NOT_IN_PARITY))
    assert not unchecked, (
        f"metrics with no case in scripts/check_semantic_parity.py: {unchecked}. "
        "Add one, or list the metric in NOT_IN_PARITY with the reason"
    )
    stale = sorted(set(NOT_IN_PARITY) & checked)
    assert not stale, f"NOT_IN_PARITY lists metrics the parity check now covers: {stale}"


@pytest.mark.parametrize("model", SEMANTIC_MODELS, ids=lambda m: m["name"])
def test_semantic_models_read_gold_only(model):
    ref = re.fullmatch(r"ref\('(\w+)'\)", model["model"])
    assert ref and ref.group(1) in GOLD_MODELS, f"{model['name']}: semantic models read gold models only"


@pytest.mark.parametrize("model", SEMANTIC_MODELS, ids=lambda m: m["name"])
def test_semantic_models_expose_no_personal_data(model):
    gold = GOLD_MODELS[re.fullmatch(r"ref\('(\w+)'\)", model["model"]).group(1)]
    columns = {c["name"]: c for c in gold["columns"]}
    items = model.get("entities", []) + model.get("dimensions", []) + model.get("measures", [])
    exposed = set().union(*(_columns_used(item, set(columns)) for item in items))
    personal = sorted(
        name
        for name in exposed
        if columns[name]["config"]["meta"]["sensitivity"] in {"pii", "confidential"}
        or {"pii", "quasi_identifier"} & set(columns[name]["config"].get("tags", []))
    )
    assert not personal, f"{model['name']} exposes personal or confidential columns: {personal}"


@pytest.mark.parametrize("model", SEMANTIC_MODELS, ids=lambda m: m["name"])
def test_entity_and_dimension_names_are_not_reserved_words(model):
    names = [e["name"] for e in model.get("entities", [])] + [d["name"] for d in model.get("dimensions", [])]
    reserved = sorted(n for n in names if n.lower() in RESERVED)
    assert not reserved, f"{model['name']}: rename {reserved}; MetricFlow doesn't quote these aliases"
