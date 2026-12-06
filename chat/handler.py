"""Lambda entry point behind the Function URL: POST {"question": "..."} -> a templated JSON answer.

Statuses the page turns into its own fixed text (in English or Finnish):
  ok           the answer: chosen metrics and group-bys, the period, the SQL and the rows
  declined     off-topic, about individual people, or an attempt to change the rules
  unsupported  the choice can't be answered (e.g. a combination the semantic layer can't join)
  limit        the visitor's or the site's daily question cap is reached
  invalid      empty or too long question
  error        anything else; details only in the logs

The logs get metadata only (status, chosen names, tokens, timings), never the question.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path

from chat import athena, llm, quota
from chat.catalog import Catalog, load, with_reach
from chat.query import MAX_ROWS, Rejected, parse

MAX_QUESTION_CHARS = 300
RANGE_TTL_SECONDS = 3600
RETRIES = 1  # a failed choice goes back to the model once, with the reason
MANIFEST = Path(__file__).with_name("semantic_manifest.json")


class App:
    def __init__(self, manifest_json: str, env: dict, bedrock, athena_client, quota_table):
        from chat.compiler import Compiler  # MetricFlow: the slow import, once per container

        self.compiler = Compiler(manifest_json)
        self.catalog: Catalog = with_reach(load(json.loads(manifest_json)), self.compiler.reach)
        self.tools = llm.tools(self.catalog)
        self.env = env
        self.bedrock, self.athena, self.table = bedrock, athena_client, quota_table
        self._range: tuple[float, date, date] | None = None

    def data_range(self) -> tuple[date, date]:
        """First and last sales day, for the model's notion of 'November' or 'last week'."""
        if self._range is None or time.monotonic() - self._range[0] > RANGE_TTL_SECONDS:
            sql = f"select min(order_date), max(order_date) from {self.env['GOLD_DATABASE']}.fct_sales"
            row = athena.run(self.athena, sql, self.env["ATHENA_WORKGROUP"], 1).rows[0]
            self._range = (time.monotonic(), date.fromisoformat(row[0][:10]), date.fromisoformat(row[1][:10]))
        return self._range[1], self._range[2]

    def answer(self, question: str, ip: str) -> tuple[int, dict, dict]:
        """(HTTP status, reply, log fields)."""
        if not question or len(question) > MAX_QUESTION_CHARS:
            return 400, {"status": "invalid"}, {}
        if cap := quota.take(
            self.table,
            ip,
            self.env["VISITOR_SALT"],
            int(self.env["QUESTIONS_PER_VISITOR"]),
            int(self.env["QUESTIONS_PER_DAY"]),
        ):
            return 429, {"status": "limit", "cap": cap}, {"cap": cap}

        first, last = self.data_range()
        system = llm.system_prompt(self.catalog, first, last)
        log: dict = {"input_tokens": 0, "output_tokens": 0}
        retry = None
        for attempt in range(1 + RETRIES):
            t = llm.translate(self.bedrock, self.env["MODEL_ID"], system, self.tools, question, retry)
            log["tool"] = t.tool
            log["input_tokens"] += t.input_tokens
            log["output_tokens"] += t.output_tokens
            if t.tool != "query_metrics":
                return 200, {"status": "declined"}, log
            try:
                q = parse(t.input, self.catalog)
                log |= {"metrics": q.metrics, "group_by": q.group_by}
                sql = self.compiler.sql(q)
                break
            except Rejected as e:
                why, reason = str(e), str(e)
            except Exception as e:  # MetricFlow: e.g. a dimension the metric can't reach
                why, reason = f"The semantic layer can't answer this choice: {str(e)[:500]}", type(e).__name__
            log[f"reason_{attempt + 1}"] = reason
            retry = (t, why)  # the model sees why and chooses once more
        else:
            return 200, {"status": "unsupported"}, log
        log["attempts"] = attempt + 1

        result = athena.run(self.athena, sql, self.env["ATHENA_WORKGROUP"], MAX_ROWS)
        reply = {
            "status": "ok",
            "metrics": [asdict(self.catalog.metrics[m]) for m in q.metrics],
            "group_by": [asdict(self.catalog.group_by[g]) for g in q.group_by],
            "date_from": q.date_from and q.date_from.isoformat(),
            "date_to": q.date_to and q.date_to.isoformat(),
            "data_from": first.isoformat(),
            "data_to": last.isoformat(),
            "sql": sql,
            "columns": result.columns,
            "rows": result.rows,
        }
        return 200, reply, log | {"rows": len(result.rows), "bytes_scanned": result.bytes_scanned}


_app: App | None = None


def _get_app() -> App:
    global _app
    if _app is None:
        import boto3

        region = os.environ.get("AWS_REGION", "eu-west-1")
        _app = App(
            MANIFEST.read_text(encoding="utf-8"),
            dict(os.environ),
            boto3.client("bedrock-runtime", region_name=region),
            boto3.client("athena", region_name=region),
            boto3.resource("dynamodb", region_name=region).Table(os.environ["QUOTA_TABLE"]),
        )
    return _app


def _response(status: int, body: dict) -> dict:
    # CORS headers come from the Function URL configuration (infra/terraform/chat.tf).
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def handler(event: dict, context) -> dict:
    started = time.monotonic()
    status, reply, log = 500, {"status": "error"}, {}
    try:
        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode("utf-8")
        payload = json.loads(body)
        question = str(payload.get("question", "")).strip() if isinstance(payload, dict) else ""
        ip = event.get("requestContext", {}).get("http", {}).get("sourceIp", "")
        if not question or len(question) > MAX_QUESTION_CHARS:
            raise ValueError("invalid question")  # before loading anything
        status, reply, log = _get_app().answer(question, ip)
    except (ValueError, UnicodeDecodeError):
        status, reply = 400, {"status": "invalid"}
    except Exception as e:
        log = {"error": type(e).__name__, "detail": str(e)[:300]}
    finally:
        record = {"status": reply["status"], "ms": round((time.monotonic() - started) * 1000)} | log
        print(json.dumps(record, default=list))
    return _response(status, reply)
