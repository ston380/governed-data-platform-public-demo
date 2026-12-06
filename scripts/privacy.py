"""Customer erasure (right to be forgotten) and retention for bronze and silver.

Erased customers are listed in ``sde_governance.customer_erasures`` (pipeline role and data admin
only). For everyone on that list:
  - profile rows are deleted from ``sde_bronze.customers`` and ``sde_silver.slv_customer_versions``,
  - ``customer_id`` is set to null in ``sde_bronze.orders`` and ``sde_silver.slv_orders``: the sales
    stay, as guest orders,
  - each changed table is rewritten (OPTIMIZE applies the delete files) and its older snapshots
    are expired (VACUUM), so the rows are gone from time travel and from S3, not just hidden,
  - dlt's staging copies of customers and orders are deleted,
  - ingestion reads the list too (ingestion/erasures.py), so a reload never brings them back.
Gold is rebuilt from silver by dbt (``erase`` runs ``dbt build -s dim_customer+``).

Retention (weekly, from the pipeline):
  - a customer with no order and no profile change for CUSTOMER_INACTIVE_YEARS is put on the
    erasure list (reason ``retention``) and erased as above,
  - a profile version superseded more than PROFILE_VERSION_YEARS ago is deleted (gold's SCD2 history
    then starts at the oldest version kept).

Usage (as the data admin, or the pipeline role):
  uv run python scripts/privacy.py erase C20260801001 [more ids] --reference TICKET-123
  uv run python scripts/privacy.py apply            # apply the list (pipeline, after every ingest)
  uv run python scripts/privacy.py retention [--dry-run]
  uv run python scripts/privacy.py verify C20260801001
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ingestion.erasures import ERASURES_TABLE, GOVERNANCE_DATABASE, run_query  # noqa: E402

CUSTOMER_INACTIVE_YEARS = 3
PROFILE_VERSION_YEARS = 3
MIN_SNAPSHOT_AGE = 60  # seconds; Athena rejects a lower vacuum_max_snapshot_age_seconds

BRONZE = os.environ.get("SDE_BRONZE_DATASET", "sde_bronze")
SILVER = "sde_silver"
PROFILE_TABLES = [f"{BRONZE}.customers", f"{SILVER}.slv_customer_versions"]  # rows deleted
ORDER_TABLES = [f"{BRONZE}.orders", f"{SILVER}.slv_orders"]  # customer_id set to null
STAGING_PREFIXES = [f"{BRONZE}_staging/customers/", f"{BRONZE}_staging/orders/"]
GOLD_CHECKS = ["sde_gold.dim_customer", "sde_gold.fct_sales"]  # rebuilt by dbt, checked only

CUSTOMER_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
REFERENCE = re.compile(r"^[\w .:/#-]{0,100}$")
LISTED = f"select customer_id from {ERASURES_TABLE}"


class Lake:
    def __init__(self) -> None:
        self.region = os.environ.get("SDE_AWS_REGION", "eu-west-1")
        self.workgroup = os.environ.get("SDE_ATHENA_WORKGROUP", "sde-demo")
        self.bucket = os.environ.get("SDE_LAKE_BUCKET", "").strip()
        if not self.bucket:
            raise SystemExit("SDE_LAKE_BUCKET is not set (terraform output lake_bucket)")
        self.s3 = boto3.client("s3", region_name=self.region)
        self.glue = boto3.client("glue", region_name=self.region)

    def q(self, sql: str) -> list[list[str | None]]:
        return run_query(sql, region=self.region, workgroup=self.workgroup)

    def count(self, sql: str) -> int:
        return int(self.q(sql)[0][0])

    def location(self, table: str) -> tuple[str, str]:
        db, name = table.split(".")
        uri = self.glue.get_table(DatabaseName=db, Name=name)["Table"]["StorageDescriptor"]["Location"]
        bucket, _, prefix = uri.removeprefix("s3://").partition("/")
        return bucket, prefix.rstrip("/") + "/"

    def keys(self, bucket: str, prefix: str) -> set[str]:
        return {
            f"s3://{bucket}/{o['Key']}"
            for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
            for o in page.get("Contents", [])
        }


def _ids_sql(ids: list[str]) -> str:
    return ", ".join(f"'{i}'" for i in ids)


def ensure_list(lake: Lake) -> None:
    lake.q(
        f"""create table if not exists {ERASURES_TABLE} (
            customer_id string, reason string, reference string, requested_at timestamp)
        location 's3://{lake.bucket}/{GOVERNANCE_DATABASE}/customer_erasures/'
        tblproperties ('table_type' = 'ICEBERG', 'format' = 'parquet')"""
    )


def record(lake: Lake, ids: list[str], reason: str, reference: str) -> list[str]:
    listed = {r[0] for r in lake.q(f"{LISTED} where customer_id in ({_ids_sql(ids)})")}
    new = [i for i in ids if i not in listed]
    if new:
        values = ", ".join(f"('{i}', '{reason}', '{reference}', current_timestamp)" for i in new)
        lake.q(f"insert into {ERASURES_TABLE} values {values}")
    return new


def purge(lake: Lake, tables: list[str]) -> None:
    """Rewrite away delete files, then expire every older snapshot, so erased rows leave S3.

    OPTIMIZE rewrites each data file that has a delete file (threshold 1), dropping the dead rows.
    VACUUM then expires the snapshots that still point at the old files and removes those files.
    Athena's shortest snapshot age is 60 s, so wait that long after the last rewrite.
    """
    if not tables:
        return
    prop = "vacuum_max_snapshot_age_seconds"
    old_age: dict[str, str] = {}
    for table in tables:
        rows = lake.q(f"show tblproperties {table}")
        props = dict(r[0].split("	", 1) for r in rows if r[0] and "	" in r[0])
        old_age[table] = props.get(prop, "432000")  # unset = Athena's default, 5 days
        lake.q(f"alter table {table} set tblproperties ('optimize_rewrite_delete_file_threshold' = '1')")
        lake.q(f"optimize {table} rewrite data using bin_pack")
    time.sleep(MIN_SNAPSHOT_AGE + 5)
    for table in tables:
        lake.q(f"alter table {table} set tblproperties ('{prop}' = '{MIN_SNAPSHOT_AGE}')")
        try:
            lake.q(f"vacuum {table}")
        finally:
            lake.q(f"alter table {table} set tblproperties ('{prop}' = '{old_age[table]}')")
        print(f"purged   {table} (optimize + vacuum)")


def delete_staging(lake: Lake) -> None:
    for prefix in STAGING_PREFIXES:
        keys = sorted(k for k in lake.keys(lake.bucket, prefix) if not k.endswith("/init"))  # dlt marker
        for i in range(0, len(keys), 1000):
            lake.s3.delete_objects(
                Bucket=lake.bucket,
                Delete={"Objects": [{"Key": k.split("/", 3)[3]} for k in keys[i : i + 1000]], "Quiet": True},
            )
        print(f"deleted  {len(keys)} staging file(s) under {prefix}")


def apply(lake: Lake, purge_also: set[str] | None = None) -> set[str]:
    """Apply the whole erasure list. Idempotent: tables with nothing to change are left alone.

    ``purge_also``: tables to purge even if nothing changed now. `erase` and the weekly retention
    run purge all four, which also finishes a purge that an earlier run did not complete."""
    ensure_list(lake)
    changed: set[str] = set()
    for table in PROFILE_TABLES + ORDER_TABLES:
        n = lake.count(f"select count(*) from {table} where customer_id in ({LISTED})")
        if not n:
            continue
        if table in PROFILE_TABLES:
            lake.q(f"delete from {table} where customer_id in ({LISTED})")
            print(f"deleted  {n} row(s) from {table}")
        else:
            lake.q(f"update {table} set customer_id = null where customer_id in ({LISTED})")
            print(f"nulled   customer_id on {n} row(s) in {table}")
        changed.add(table)
    purge(lake, sorted(changed | (purge_also or set())))
    if changed or purge_also:
        delete_staging(lake)
    if not changed:
        print("erasure list: nothing to apply")
    return changed


def retention(lake: Lake, dry_run: bool) -> None:
    ensure_list(lake)
    inactive = [
        r[0]
        for r in lake.q(
            f"""with profiles as (
                select customer_id, max(updated_at) as last_profile
                from {SILVER}.slv_customer_versions group by 1),
            orders as (
                select customer_id, max(ordered_at) as last_order
                from {SILVER}.slv_orders where customer_id is not null group by 1)
            select p.customer_id from profiles as p left join orders as o on p.customer_id = o.customer_id
            where greatest(p.last_profile, coalesce(o.last_order, p.last_profile))
                < date_add('year', -{CUSTOMER_INACTIVE_YEARS}, localtimestamp)
              and p.customer_id not in ({LISTED})"""
        )
    ]
    print(f"inactive for {CUSTOMER_INACTIVE_YEARS}+ years: {len(inactive)} customer(s) to erase")

    old_versions = f"""select customer_id || '|' || cast(updated_at as varchar) from (
            select customer_id, updated_at,
                lead(updated_at) over (partition by customer_id order by updated_at) as superseded_at
            from {SILVER}.slv_customer_versions)
        where superseded_at < date_add('year', -{PROFILE_VERSION_YEARS}, localtimestamp)"""
    key = "customer_id || '|' || cast(cast(updated_at as timestamp(6)) as varchar)"
    for table in PROFILE_TABLES:  # bronze first: the subquery reads silver
        n = lake.count(f"select count(*) from {table} where {key} in ({old_versions})")
        print(f"superseded {PROFILE_VERSION_YEARS}+ years ago: {n} profile row(s) in {table}")
        if n and not dry_run:
            lake.q(f"delete from {table} where {key} in ({old_versions})")
    if dry_run:
        return
    for i in range(0, len(inactive), 500):
        record(lake, inactive[i : i + 500], "retention", f"inactive {CUSTOMER_INACTIVE_YEARS}y")
    apply(lake, purge_also=set(PROFILE_TABLES + ORDER_TABLES))


def verify(lake: Lake, ids: list[str]) -> bool:
    """Absent now, absent in every retained snapshot, and no stray data files left in S3."""
    ok = True
    in_ids = f"customer_id in ({_ids_sql(ids)})"
    for table in [*PROFILE_TABLES, *ORDER_TABLES, *GOLD_CHECKS]:
        db, name = table.split(".")
        problems = []
        if n := lake.count(f"select count(*) from {table} where {in_ids}"):
            problems.append(f"{n} live row(s)")
        snapshots = [r[0] for r in lake.q(f'select snapshot_id from "{db}"."{name}$snapshots"')]
        for snap in snapshots:
            if n := lake.count(f"select count(*) from {table} for version as of {snap} where {in_ids}"):
                problems.append(f"{n} row(s) in snapshot {snap}")
        files = {r[0]: r[1] for r in lake.q(f'select file_path, content from "{db}"."{name}$files"')}
        bucket, prefix = lake.location(table)
        stray = lake.keys(bucket, prefix + "data/") - files.keys()
        if stray and table not in GOLD_CHECKS:
            problems.append(f"{len(stray)} data file(s) in S3 not in the current snapshot")
        if table not in GOLD_CHECKS and (deletes := sum(1 for c in files.values() if c != "0")):
            # dead row copies may sit behind delete files; `apply` rewrites them away
            print(f"note     {table}: {deletes} delete file(s) in the current snapshot")
        status = "; ".join(problems) or f"absent ({len(snapshots)} snapshot(s) checked)"
        print(f"{'FAIL' if problems else 'ok'}{' ' * (5 if problems else 7)}{table}: {status}")
        ok &= not problems
    for prefix in STAGING_PREFIXES:  # later loads leave files here, so look inside them
        files = sorted(k for k in lake.keys(lake.bucket, prefix) if k.endswith(".parquet"))
        hits = [k for k in files if _staging_has(lake, k, ids)]
        status = f"in {len(hits)} of {len(files)} file(s)" if hits else f"absent ({len(files)} file(s))"
        print(f"{'FAIL' if hits else 'ok':<9}{prefix}: {status}")
        ok &= not hits
    return ok


def _staging_has(lake: Lake, uri: str, ids: list[str]) -> bool:
    import io

    import pyarrow.parquet as pq

    key = uri.split("/", 3)[3]
    body = lake.s3.get_object(Bucket=lake.bucket, Key=key)["Body"].read()
    column = pq.read_table(io.BytesIO(body), columns=["customer_id"]).column("customer_id")
    return bool(set(ids) & set(column.to_pylist()))


def rebuild_gold() -> None:
    from dbt.cli.main import dbtRunner

    project = ROOT / "transform"
    args = ["build", "--select", "dim_customer+", "--project-dir", str(project)]
    args += ["--profiles-dir", os.environ.get("DBT_PROFILES_DIR", str(project))]
    if not dbtRunner().invoke(args).success:
        raise SystemExit("dbt build -s dim_customer+ failed")


def _ids(values: list[str]) -> list[str]:
    bad = [v for v in values if not CUSTOMER_ID.match(v)]
    if bad:
        raise SystemExit(f"not a customer_id: {', '.join(bad)}")
    return list(dict.fromkeys(values))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_erase = sub.add_parser("erase", help="list, apply, rebuild gold, verify")
    p_erase.add_argument("customer_ids", nargs="+")
    p_erase.add_argument("--reference", default="", help="ticket or request reference (no personal data)")
    sub.add_parser("apply", help="apply the erasure list")
    p_ret = sub.add_parser("retention", help="erase inactive customers, drop old profile versions")
    p_ret.add_argument("--dry-run", action="store_true")
    p_ver = sub.add_parser("verify", help="check that customers are gone from every layer")
    p_ver.add_argument("customer_ids", nargs="+")
    args = parser.parse_args()

    lake = Lake()
    if args.cmd == "erase":
        ids = _ids(args.customer_ids)
        if not REFERENCE.match(args.reference):
            raise SystemExit("--reference: letters, digits and . : / # - only")
        ensure_list(lake)
        new = record(lake, ids, "request", args.reference)
        print(f"listed   {len(new)} new, {len(ids) - len(new)} already on the list")
        apply(lake, purge_also=set(PROFILE_TABLES + ORDER_TABLES))
        rebuild_gold()
        return 0 if verify(lake, ids) else 1
    if args.cmd == "apply":
        apply(lake)
    elif args.cmd == "retention":
        retention(lake, args.dry_run)
    elif args.cmd == "verify":
        return 0 if verify(lake, _ids(args.customer_ids)) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
