"""Fail if a column that exists in the warehouse isn't documented and classified in the dbt YAML.

tests/test_dbt_governance.py checks the YAML itself; this checks the YAML against reality, so a
column that dlt adds to a bronze table, or a model change that adds a column, can't slip through
unclassified. Run after `dbt docs generate`, which writes target/catalog.json (the columns Athena
reports) next to target/manifest.json (what the YAML declares). CI runs it in the dbt-build job.

Usage:  uv run python scripts/check_catalog_coverage.py [--target transform/target]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SENSITIVITY = {"public", "internal", "confidential", "pii"}


def _sensitivity(column: dict) -> str | None:
    meta = (column.get("config") or {}).get("meta") or column.get("meta") or {}
    return meta.get("sensitivity")


def coverage_gaps(manifest: dict, catalog: dict) -> list[str]:
    declared = {**manifest["nodes"], **manifest["sources"]}
    gaps = []
    for unique_id, table in [*catalog["nodes"].items(), *catalog["sources"].items()]:
        node = declared.get(unique_id)
        if node is None:
            gaps.append(f"{unique_id}: in the warehouse but not in the project")
            continue
        columns = {name.lower(): col for name, col in node.get("columns", {}).items()}
        for name in table["columns"]:
            col = columns.get(name.lower())
            if col is None:
                gaps.append(f"{unique_id}.{name}: not declared in the YAML")
            elif not (col.get("description") or "").strip():
                gaps.append(f"{unique_id}.{name}: no description")
            elif _sensitivity(col) not in SENSITIVITY:
                gaps.append(f"{unique_id}.{name}: no valid meta.sensitivity")
    return gaps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", type=Path, default=ROOT / "transform" / "target")
    args = parser.parse_args()
    manifest = json.loads((args.target / "manifest.json").read_text(encoding="utf-8"))
    catalog = json.loads((args.target / "catalog.json").read_text(encoding="utf-8"))
    gaps = coverage_gaps(manifest, catalog)
    tables = len(catalog["nodes"]) + len(catalog["sources"])
    columns = sum(len(t["columns"]) for t in [*catalog["nodes"].values(), *catalog["sources"].values()])
    for gap in gaps:
        print(f"MISSING {gap}")
    if gaps:
        print(f"{len(gaps)} column(s) not documented and classified; add them to the dbt YAML")
        return 1
    print(f"all {columns} columns in {tables} tables are documented and classified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
