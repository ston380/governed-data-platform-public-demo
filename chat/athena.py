"""Run the compiled SQL in the chat's own Athena workgroup and read back the rows."""

from __future__ import annotations

import time
from dataclasses import dataclass

POLL_SECONDS = 0.3
TIMEOUT_SECONDS = 20


class QueryFailed(RuntimeError):
    pass


@dataclass(frozen=True)
class Result:
    columns: list[str]
    rows: list[list[str | None]]
    bytes_scanned: int


def run(athena, sql: str, workgroup: str, max_rows: int) -> Result:
    qid = athena.start_query_execution(QueryString=sql, WorkGroup=workgroup)["QueryExecutionId"]
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        execution = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        state = execution["Status"]["State"]
        if state == "SUCCEEDED":
            break
        if state in ("FAILED", "CANCELLED"):
            raise QueryFailed(execution["Status"].get("StateChangeReason", state))
        if time.monotonic() > deadline:
            athena.stop_query_execution(QueryExecutionId=qid)
            raise QueryFailed("timed out")
        time.sleep(POLL_SECONDS)

    page = athena.get_query_results(QueryExecutionId=qid, MaxResults=max_rows + 1)  # + the header row
    raw = [[c.get("VarCharValue") for c in r["Data"]] for r in page["ResultSet"]["Rows"]]
    columns, rows = (raw[0], raw[1:]) if raw else ([], [])
    scanned = execution.get("Statistics", {}).get("DataScannedInBytes", 0)
    return Result(columns=columns, rows=rows, bytes_scanned=scanned)
