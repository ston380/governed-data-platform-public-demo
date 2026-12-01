"""Apply Lake Formation column-level access to the bronze and silver tables.

For every table in the governed databases this script, idempotently:
  1. tags the table  sensitivity=internal,
  2. tags the columns declared `meta: {sensitivity: pii}` in the dbt YAML  sensitivity=pii,
  3. opts the restricted users (the analyst) in to Lake Formation permissions for the table.

The analyst may SELECT only what is tagged internal, so PII columns are hidden. Tags and opt-ins
belong to the table, and dlt (`--refresh`) and dbt (`--full-refresh`) can drop and recreate
tables, so the pipeline runs this after every load. Until it has run, a recreated table is
unreadable for the analyst (no IAM S3 access there): it fails closed. See infra/terraform/lakeformation.tf.

Usage:  uv run python scripts/apply_lf_governance.py [--check]
  --check  change nothing; exit 1 if any table is missing a tag or an opt-in.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import boto3
import yaml

ROOT = Path(__file__).resolve().parents[1]
TAG_KEY = "sensitivity"
RESTRICTED_USERS = ["analyst"]  # IAM user names without the name prefix

# Governed Glue database -> dbt YAML files that declare its columns.
GOVERNED = {
    os.environ.get("SDE_BRONZE_DATASET", "sde_bronze"): ["transform/models/bronze/_sources.yml"],
    "sde_silver": ["transform/models/silver/_silver.yml"],
}


def _sensitivity(column: dict) -> str | None:
    meta = (column.get("config") or {}).get("meta") or column.get("meta") or {}
    return meta.get(TAG_KEY)


def pii_columns(root: Path = ROOT) -> dict[tuple[str, str], set[str]]:
    """(database, table) -> columns declared `sensitivity: pii` in the dbt YAML."""
    out: dict[tuple[str, str], set[str]] = {}
    for database, files in GOVERNED.items():
        for rel in files:
            doc = yaml.safe_load((root / rel).read_text(encoding="utf-8")) or {}
            tables = [t for src in doc.get("sources", []) for t in src.get("tables", [])]
            tables += doc.get("models", [])
            for table in tables:
                cols = {c["name"] for c in table.get("columns", []) if _sensitivity(c) == "pii"}
                if cols:
                    out[(database, table["name"])] = cols
    return out


def _tags(lf, database: str, table: str) -> tuple[set[str], dict[str, set[str]]]:
    res = lf.get_resource_lf_tags(
        Resource={"Table": {"DatabaseName": database, "Name": table}}, ShowAssignedLFTags=True
    )
    on_table = {v for t in res.get("LFTagsOnTable", []) if t["TagKey"] == TAG_KEY for v in t["TagValues"]}
    on_cols = {
        c["Name"]: {v for t in c.get("LFTags", []) if t["TagKey"] == TAG_KEY for v in t["TagValues"]}
        for c in res.get("LFTagsOnColumns", [])
    }
    return on_table, on_cols


def _add_tag(lf, ref: str, resource: dict, value: str) -> list[str]:
    """Attach sensitivity=<value>; return the refusals.

    AddLFTagsToResource doesn't raise when Lake Formation refuses a tag: it returns HTTP 200
    with the refusal in Failures. Unchecked, a missing ASSOCIATE grant passed silently and left every
    table the pipeline created untagged (lessons-learned D10).
    """
    res = lf.add_lf_tags_to_resource(Resource=resource, LFTags=[{"TagKey": TAG_KEY, "TagValues": [value]}])
    return [
        f"{ref}: {TAG_KEY}={value}: {f['Error']['ErrorCode']}: {f['Error']['ErrorMessage']}"
        for f in res.get("Failures", [])
    ]


def _opted_in(lf, principal: str, database: str, table: str) -> bool:
    res = lf.list_lake_formation_opt_ins(
        Principal={"DataLakePrincipalIdentifier": principal},
        Resource={"Table": {"DatabaseName": database, "Name": table}},
    )
    return bool(res.get("LakeFormationOptInsInfoList"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report gaps, change nothing")
    args = parser.parse_args()

    region = os.environ.get("SDE_AWS_REGION", "eu-west-1")
    prefix = os.environ.get("SDE_NAME_PREFIX", "sde-demo")
    session = boto3.Session(region_name=region)
    account = session.client("sts").get_caller_identity()["Account"]
    principals = [f"arn:aws:iam::{account}:user/{prefix}-{u}" for u in RESTRICTED_USERS]
    glue, lf = session.client("glue"), session.client("lakeformation")
    pii = pii_columns()

    gaps: list[str] = []
    failures: list[str] = []
    for database in GOVERNED:
        names = [
            t["Name"]
            for page in glue.get_paginator("get_tables").paginate(DatabaseName=database)
            for t in page["TableList"]
        ]
        for table in names:
            ref = f"{database}.{table}"
            on_table, on_cols = _tags(lf, database, table)
            if "internal" not in on_table:
                gaps.append(f"{ref}: table tag {TAG_KEY}=internal")
                if not args.check:
                    failures += _add_tag(
                        lf, ref, {"Table": {"DatabaseName": database, "Name": table}}, "internal"
                    )
            declared = pii.get((database, table), set())
            missing_cols = sorted(c for c in declared if c in on_cols and "pii" not in on_cols[c])
            unknown = sorted(declared - on_cols.keys())
            if unknown:
                print(f"WARN {ref}: declared PII columns not in the table: {', '.join(unknown)}")
            if missing_cols:
                gaps.append(f"{ref}: column tag {TAG_KEY}=pii on {', '.join(missing_cols)}")
                if not args.check:
                    failures += _add_tag(
                        lf,
                        ref,
                        {
                            "TableWithColumns": {
                                "DatabaseName": database,
                                "Name": table,
                                "ColumnNames": missing_cols,
                            }
                        },
                        "pii",
                    )
            for principal in principals:
                if not _opted_in(lf, principal, database, table):
                    gaps.append(f"{ref}: opt-in for {principal.rsplit('/', 1)[-1]}")
                    if not args.check:
                        lf.create_lake_formation_opt_in(
                            Principal={"DataLakePrincipalIdentifier": principal},
                            Resource={"Table": {"DatabaseName": database, "Name": table}},
                        )

    verb = "missing" if args.check else "applied"
    for gap in gaps:
        print(f"{verb}: {gap}")
    print(f"{len(gaps)} change(s) {verb}" if gaps else "all governed tables are tagged and opted in")
    if failures:
        for failure in failures:
            print(f"FAILED: {failure}")
        print(f"{len(failures)} tag change(s) refused: those tables stay unreadable for the analyst")
        return 1
    return 1 if (args.check and gaps) else 0


if __name__ == "__main__":
    sys.exit(main())
