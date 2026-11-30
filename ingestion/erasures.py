"""The customer erasure list, and a small Athena helper shared with scripts/privacy.py.

Erased customers are recorded in the Iceberg table ``sde_governance.customer_erasures``. Readable
only by the pipeline role and the data admin. Ingestion reads it on every run, so a reload or a
later profile update never brings an erased person back into bronze:
  - their customer rows are dropped,
  - their orders are kept as guest orders (``customer_id`` set to null).
"""

from __future__ import annotations

import os
import time

import boto3

GOVERNANCE_DATABASE = os.environ.get("SDE_GOVERNANCE_DATABASE", "sde_governance")
ERASURES_TABLE = f"{GOVERNANCE_DATABASE}.customer_erasures"


class AthenaError(RuntimeError):
    pass


def run_query(sql: str, *, region: str, workgroup: str) -> list[list[str | None]]:
    """Run one statement in ``workgroup``; return the rows of a SELECT (header dropped) or SHOW."""
    athena = boto3.client("athena", region_name=region)
    qid = athena.start_query_execution(QueryString=sql, WorkGroup=workgroup)["QueryExecutionId"]
    delay = 0.3
    while True:
        execution = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        state = execution["Status"]["State"]
        if state == "SUCCEEDED":
            break
        if state in ("FAILED", "CANCELLED"):
            reason = execution["Status"].get("StateChangeReason", state)
            raise AthenaError(f"{reason}\n-- query: {sql.strip()[:300]}")
        time.sleep(delay)
        delay = min(delay * 1.5, 3)
    if not sql.lstrip().lower().startswith(("select", "with", "show")):
        return []
    rows: list[list[str | None]] = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        rows += [[c.get("VarCharValue") for c in r["Data"]] for r in page["ResultSet"]["Rows"]]
    return rows[1:] if execution.get("StatementType") == "DML" else rows  # SELECT results carry a header


def erased_customer_ids(*, region: str, workgroup: str) -> frozenset[str]:
    """Every customer_id on the erasure list. Empty if the list does not exist yet."""
    try:
        sql = f"select distinct customer_id from {ERASURES_TABLE}"
        rows = run_query(sql, region=region, workgroup=workgroup)
    except AthenaError as exc:
        if "TABLE_NOT_FOUND" in str(exc) or "SCHEMA_NOT_FOUND" in str(exc):
            return frozenset()
        raise  # fail closed: better no load than reloading erased people
    return frozenset(r[0] for r in rows if r[0])


def drop_erased_customers(rows: list[dict], erased: frozenset[str]) -> list[dict]:
    return [r for r in rows if r.get("customer_id") not in erased] if erased else rows


def pseudonymise_orders(rows: list[dict], erased: frozenset[str]) -> list[dict]:
    if not erased:
        return rows
    return [{**r, "customer_id": None} if r.get("customer_id") in erased else r for r in rows]
