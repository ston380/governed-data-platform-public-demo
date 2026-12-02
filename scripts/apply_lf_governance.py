"""Apply Lake Formation column-level access to the bronze and silver tables.

For every table in the governed databases this script, idempotently:
  1. tags the table  sensitivity=internal,
  2. tags the columns declared `meta: {sensitivity: pii}` or `confidential` in the dbt YAML
     with that value, and removes a column tag the YAML no longer declares (the column then
     inherits internal from the table),
  3. opts the restricted users (the analyst) in to Lake Formation permissions for the table.

The analyst may SELECT only what is tagged internal, so PII and confidential columns are hidden.
Tags and opt-ins belong to the table, and dlt (`--refresh`) and dbt (`--full-refresh`) can drop
and recreate tables, so the pipeline runs this after every load. Until it has run, a recreated table is
unreadable for the analyst (no IAM S3 access there): it fails closed. See infra/terraform/lakeformation.tf.

Usage:  uv run python scripts/apply_lf_governance.py [--check]
  --check  change nothing; exit 1 if any table or column tag or opt-in differs from the YAML.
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
RESTRICTED_LEVELS = ("confidential", "pii")  # set per column; every other column inherits internal
RESTRICTED_USERS = ["analyst"]  # IAM user names without the name prefix

# Governed Glue database -> dbt YAML files that declare its columns.
GOVERNED = {
    os.environ.get("SDE_BRONZE_DATASET", "sde_bronze"): ["transform/models/bronze/_sources.yml"],
    "sde_silver": ["transform/models/silver/_silver.yml"],
}


def _sensitivity(column: dict) -> str | None:
    meta = (column.get("config") or {}).get("meta") or column.get("meta") or {}
    return meta.get(TAG_KEY)


def classified_columns(root: Path = ROOT) -> dict[tuple[str, str], dict[str, str]]:
    """(database, table) -> {column: level} for the columns declared pii or confidential."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    for database, files in GOVERNED.items():
        for rel in files:
            doc = yaml.safe_load((root / rel).read_text(encoding="utf-8")) or {}
            tables = [t for src in doc.get("sources", []) for t in src.get("tables", [])]
            tables += doc.get("models", [])
            for table in tables:
                cols = {
                    c["name"]: level
                    for c in table.get("columns", [])
                    if (level := _sensitivity(c)) in RESTRICTED_LEVELS
                }
                if cols:
                    out[(database, table["name"])] = cols
    return out


def pii_columns(root: Path = ROOT) -> dict[tuple[str, str], set[str]]:
    """(database, table) -> columns declared `sensitivity: pii` in the dbt YAML."""
    out = {
        key: {c for c, level in cols.items() if level == "pii"}
        for key, cols in classified_columns(root).items()
    }
    return {key: cols for key, cols in out.items() if cols}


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


def _add_tag(lf, ref: str, resource: dict, value: str, remove: bool = False) -> list[str]:
    """Attach (with remove=True: detach) sensitivity=<value>; return the refusals.

    Add/RemoveLFTagsToResource don't raise when Lake Formation refuses a tag: they return HTTP 200
    with the refusal in Failures. Unchecked, a missing ASSOCIATE grant passed silently and left every
    table the pipeline created untagged (lessons-learned D10).
    """
    call = lf.remove_lf_tags_from_resource if remove else lf.add_lf_tags_to_resource
    res = call(Resource=resource, LFTags=[{"TagKey": TAG_KEY, "TagValues": [value]}])
    verb = "remove " if remove else ""
    return [
        f"{ref}: {verb}{TAG_KEY}={value}: {f['Error']['ErrorCode']}: {f['Error']['ErrorMessage']}"
        for f in res.get("Failures", [])
    ]


def column_tag_changes(
    declared: dict[str, str], on_cols: dict[str, set[str]]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return ({value: columns to tag}, {value: columns to untag}) so the table matches the YAML.

    Only the restricted values are set per column; a column without one inherits internal from the
    table. Declared columns the table doesn't have are left out (main() warns about them).
    """
    add: dict[str, list[str]] = {}
    remove: dict[str, list[str]] = {}
    for col, values in sorted(on_cols.items()):
        current = values & set(RESTRICTED_LEVELS)
        wanted = declared.get(col)
        for value in sorted(current - {wanted}):
            remove.setdefault(value, []).append(col)
        if wanted and wanted not in current:
            add.setdefault(wanted, []).append(col)
    return add, remove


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
    classified = classified_columns()

    gaps: list[str] = []
    failures: list[str] = []
    for database in GOVERNED:
        tables = {
            t["Name"]: [c["Name"] for c in t.get("StorageDescriptor", {}).get("Columns", [])]
            for page in glue.get_paginator("get_tables").paginate(DatabaseName=database)
            for t in page["TableList"]
        }
        for table, columns in tables.items():
            ref = f"{database}.{table}"
            on_table, tagged_cols = _tags(lf, database, table)
            # Lake Formation lists only the columns that carry their own tag, so start from the
            # table's real columns (Glue); otherwise an untagged column looks absent and is skipped.
            on_cols = {c: set() for c in columns} | tagged_cols
            if "internal" not in on_table:
                gaps.append(f"{ref}: table tag {TAG_KEY}=internal")
                if not args.check:
                    failures += _add_tag(
                        lf, ref, {"Table": {"DatabaseName": database, "Name": table}}, "internal"
                    )
            declared = classified.get((database, table), {})
            unknown = sorted(declared.keys() - on_cols.keys())
            if unknown:
                print(f"WARN {ref}: declared restricted columns not in the table: {', '.join(unknown)}")
            add, remove = column_tag_changes(declared, on_cols)
            # removals first, so a column moving from pii to confidential never carries both
            changes = [(v, cols, True) for v, cols in remove.items()] + [
                (v, cols, False) for v, cols in add.items()
            ]
            for value, cols, is_remove in changes:
                verb = "remove column tag" if is_remove else "column tag"
                gaps.append(f"{ref}: {verb} {TAG_KEY}={value} on {', '.join(cols)}")
                if not args.check:
                    failures += _add_tag(
                        lf,
                        ref,
                        {"TableWithColumns": {"DatabaseName": database, "Name": table, "ColumnNames": cols}},
                        value,
                        remove=is_remove,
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
