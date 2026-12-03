"""Static governance checks on the dbt project: classification, descriptions, contracts, ownership.

These read the YAML only (no warehouse), so they run in the lint-test job. The columns the tables
really have are checked against the YAML after the CI build (scripts/check_catalog_coverage.py),
and the gold contracts make dbt itself refuse a model whose columns differ from its YAML.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DBT = ROOT / "transform"
SENSITIVITY = {"public", "internal", "confidential", "pii"}
COLUMN_TAGS = {"pii", "quasi_identifier", "financial", "location", "key", "technical"}
# column names that identify a person directly: must be classified pii wherever they appear
PII_NAME = re.compile(r"(^|_)(first_name|last_name|full_name|email|phone|address|ssn|iban)($|_)")
GLUE_COMMENT_LIMIT = 255
DOC_REF = re.compile(r"\{\{\s*doc\('([^']+)'\)\s*\}\}")


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _doc_blocks() -> dict[str, str]:
    blocks = {}
    for md in (DBT / "models").rglob("*.md"):
        for name, body in re.findall(
            r"\{% docs (\w+) %\}(.*?)\{% enddocs %\}", md.read_text(encoding="utf-8"), re.S
        ):
            blocks[name] = body.strip()
    return blocks


DOCS = _doc_blocks()
YAML_FILES = sorted((DBT / "models").rglob("*.yml")) + sorted((DBT / "seeds").rglob("*.yml"))


def _nodes():
    """(kind, name, yaml file, node dict) for every model, seed and source table."""
    for path in YAML_FILES:
        doc = _load(path)
        for model in doc.get("models", []):
            yield "model", model["name"], path, model
        for seed in doc.get("seeds", []):
            yield "seed", seed["name"], path, seed
        for src in doc.get("sources", []):
            for table in src.get("tables", []):
                yield "source", f"{src['name']}.{table['name']}", path, table


NODES = list(_nodes())
COLUMNS = [
    (f"{name}.{col['name']}", kind, path, col)
    for kind, name, path, node in NODES
    for col in node.get("columns", [])
]


def _rendered(description: str) -> str:
    return DOC_REF.sub(lambda m: DOCS.get(m.group(1), ""), description)


def _is_gold(path: Path) -> bool:
    return "gold" in path.relative_to(DBT).parts


def _is_posting(path: Path) -> bool:
    return "postings" in path.relative_to(DBT).parts


@pytest.mark.parametrize("ref,kind,path,col", COLUMNS, ids=[c[0] for c in COLUMNS])
def test_every_column_is_described_and_classified(ref, kind, path, col):
    config = col.get("config") or {}
    sensitivity = (config.get("meta") or {}).get("sensitivity")
    assert sensitivity in SENSITIVITY, f"{ref}: meta.sensitivity must be one of {sorted(SENSITIVITY)}"
    tags = set(config.get("tags") or [])
    assert tags <= COLUMN_TAGS, f"{ref}: unknown column tags {sorted(tags - COLUMN_TAGS)}"
    assert ("pii" in tags) == (sensitivity == "pii"), f"{ref}: the pii tag and sensitivity pii go together"
    description = col.get("description") or ""
    for name in DOC_REF.findall(description):
        assert name in DOCS, f"{ref}: doc block '{name}' doesn't exist"
    rendered = _rendered(description).strip()
    assert rendered, f"{ref}: no description"
    assert len(rendered) <= GLUE_COMMENT_LIMIT, f"{ref}: description over {GLUE_COMMENT_LIMIT} characters"


def test_personal_identifiers_are_pii():
    wrong = [
        ref
        for ref, _, _, col in COLUMNS
        if PII_NAME.search(col["name"]) and col["config"]["meta"]["sensitivity"] != "pii"
    ]
    assert not wrong, f"columns named like personal data must be pii: {wrong}"


def test_gold_holds_no_pii_or_confidential_columns():
    leaked = [
        ref
        for ref, _, path, col in COLUMNS
        if _is_gold(path) and col["config"]["meta"]["sensitivity"] in {"pii", "confidential"}
    ]
    assert not leaked, f"gold is the published contract; keep these in silver: {leaked}"


def test_gold_is_a_contract():
    gold = _load(DBT / "dbt_project.yml")["models"]["sde"]["gold"]
    assert gold["+contract"] == {"enforced": True}
    assert gold["+access"] == "public"
    untyped = [
        ref
        for ref, kind, path, col in COLUMNS
        if kind == "model" and _is_gold(path) and not _is_posting(path) and not col.get("data_type")
    ]
    assert not untyped, f"contracted gold columns need a data_type: {untyped}"


def test_every_model_has_a_description_and_an_owning_group():
    project = _load(DBT / "dbt_project.yml")["models"]["sde"]
    groups = {g["name"] for g in _load(DBT / "models" / "_groups.yml")["groups"]}
    folder_group = project["gold"]["finance"]["+group"]
    missing = []
    for kind, name, path, node in NODES:
        if not (node.get("description") or "").strip():
            missing.append(f"{name}: description")
        if kind == "source":
            continue
        in_finance = "finance" in path.relative_to(DBT / "models").parts if kind == "model" else False
        group = (node.get("config") or {}).get("group") or (folder_group if in_finance else None)
        if group not in groups:
            missing.append(f"{name}: group ({group})")
    assert not missing, missing


def test_every_sql_model_is_in_the_yaml():
    declared = {name for kind, name, _, _ in NODES if kind == "model"}
    files = {p.stem for p in (DBT / "models").rglob("*.sql")}
    assert files == declared, f"undeclared: {sorted(files - declared)}; no SQL: {sorted(declared - files)}"


def test_every_seed_is_in_the_yaml():
    declared = {name for kind, name, _, _ in NODES if kind == "seed"}
    assert {p.stem for p in (DBT / "seeds").glob("*.csv")} == declared


def test_the_power_bi_exposure_lists_every_imported_table():
    tables_dir = ROOT / "powerbi" / "SalesDemo.SemanticModel" / "definition" / "tables"
    # Calculated tables (_Measures, the Granularity parameter, Margin Lines) live in the model, not in dbt.
    imported = {
        p.stem for p in tables_dir.glob("*.tmdl") if "= calculated" not in p.read_text(encoding="utf-8")
    }
    exposure = _load(DBT / "models" / "exposures.yml")["exposures"][0]
    refs = {re.fullmatch(r"ref\('(\w+)'\)", d).group(1) for d in exposure["depends_on"]}
    assert refs == imported


def test_catalog_coverage_reports_undeclared_and_unclassified_columns():
    from scripts.check_catalog_coverage import coverage_gaps

    manifest = {
        "nodes": {
            "model.sde.m": {
                "columns": {
                    "a": {"description": "A", "config": {"meta": {"sensitivity": "internal"}}},
                    "b": {"description": "B"},
                }
            }
        },
        "sources": {},
    }
    catalog = {
        "nodes": {"model.sde.m": {"columns": {"A": {}, "b": {}, "c": {}}}, "model.sde.x": {"columns": {}}},
        "sources": {},
    }
    assert coverage_gaps(manifest, catalog) == [
        "model.sde.m.b: no valid meta.sensitivity",
        "model.sde.m.c: not declared in the YAML",
        "model.sde.x: in the warehouse but not in the project",
    ]
