"""Checks on the showcase chat (chat/) that need no AWS.

The catalog is built from the semantic layer YAML here: its metrics and semantic models have the
keys catalog.load() reads from the dbt semantic manifest, so the chat's vocabulary is checked on
every change to _metrics.yml or _semantic.yml.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml
from botocore.exceptions import ClientError

from chat import handler, llm, quota
from chat.catalog import (
    EXCLUDED_DOMAINS,
    EXCLUDED_GROUP_BY,
    EXCLUDED_METRICS,
    EXCLUDED_MODELS,
    EXCLUDED_PAIRS,
    load,
    value_kind,
    with_reach,
)
from chat.query import MAX_ROWS, Query, Rejected, parse

GOLD = Path(__file__).resolve().parents[1] / "transform" / "models" / "gold"
METRICS = yaml.safe_load((GOLD / "_metrics.yml").read_text(encoding="utf-8"))["metrics"]
SEMANTIC_MODELS = yaml.safe_load((GOLD / "_semantic.yml").read_text(encoding="utf-8"))["semantic_models"]
CATALOG = load({"metrics": METRICS, "semantic_models": SEMANTIC_MODELS})
EXCLUDED_BY_DOMAIN = {
    m["name"] for m in METRICS if m.get("config", {}).get("meta", {}).get("domain") in EXCLUDED_DOMAINS
}


# --- catalog -------------------------------------------------------------------------------------


def test_catalog_has_every_metric_except_the_listed_ones():
    assert set(CATALOG.metrics) == {m["name"] for m in METRICS} - set(EXCLUDED_METRICS) - EXCLUDED_BY_DOMAIN
    stale = set(EXCLUDED_METRICS) - {m["name"] for m in METRICS}
    assert not stale, f"EXCLUDED_METRICS lists metrics that are gone: {stale}"


def test_catalog_group_bys_are_categorical_dimensions_or_metric_time():
    expected = {f"metric_time__{g}" for g in ("day", "week", "month", "quarter", "year")}
    stale = EXCLUDED_MODELS - {m["name"] for m in SEMANTIC_MODELS}
    assert not stale, f"EXCLUDED_MODELS lists models that are gone: {stale}"
    for model in (m for m in SEMANTIC_MODELS if m["name"] not in EXCLUDED_MODELS):
        primary = next(e["name"] for e in model["entities"] if e["type"] == "primary")
        expected |= {f"{primary}__{d['name']}" for d in model["dimensions"] if d["type"] == "categorical"}
    assert not set(EXCLUDED_GROUP_BY) - expected, "EXCLUDED_GROUP_BY lists group-bys that are gone"
    assert set(CATALOG.group_by) == expected - set(EXCLUDED_GROUP_BY)


def test_every_metric_has_a_label_a_description_and_a_number_format():
    for m in CATALOG.metrics.values():
        assert m.label and m.description, m.name
        assert m.kind in {"eur", "pct", "pct_signed", "int", "number"}, m.name


@pytest.mark.parametrize(
    "fmt, kind",
    [
        ("#,0.00 €", "eur"),
        ("0.0%", "pct"),
        ("+0.0%;-0.0%;0.0%", "pct_signed"),
        ("#,0", "int"),
        (None, "number"),
    ],
)
def test_value_kind(fmt, kind):
    assert value_kind(fmt) == kind


def test_tool_enums_are_the_catalog():
    schema = llm.tools(CATALOG)[0]["toolSpec"]["inputSchema"]["json"]["properties"]
    assert schema["metrics"]["items"]["enum"] == list(CATALOG.metrics)
    assert schema["group_by"]["items"]["enum"] == list(CATALOG.group_by)


def test_system_prompt_names_the_data_range_and_every_metric():
    prompt = llm.system_prompt(CATALOG, date(2026, 8, 1), date(2026, 12, 3))
    assert "2026-08-01 to 2026-12-03" in prompt
    assert all(f"- {name}:" in prompt for name in CATALOG.metrics)


def test_the_finance_metrics_stay_out_of_the_chat():
    assert EXCLUDED_BY_DOMAIN, "no metric has meta.domain finance"
    prompt = llm.system_prompt(CATALOG, date(2026, 8, 1), date(2026, 12, 3))
    for name in EXCLUDED_BY_DOMAIN:
        assert name not in CATALOG.metrics and f"- {name}:" not in prompt, name
    assert not [g for g in CATALOG.group_by if g.startswith(("legal_entity__", "statement_row__"))]


# --- query checks --------------------------------------------------------------------------------


def test_parse_accepts_a_valid_choice():
    q = parse(
        {
            "metrics": ["net_revenue", "net_revenue"],
            "group_by": ["store__country_name"],
            "date_from": "2026-11-01",
            "date_to": "2026-11-30",
            "order_by": "-net_revenue",
            "limit": 3,
        },
        CATALOG,
    )
    assert q == Query(
        ("net_revenue",),
        ("store__country_name",),
        date(2026, 11, 1),
        date(2026, 11, 30),
        ("-net_revenue",),
        3,
    )


@pytest.mark.parametrize(
    "tool_input",
    [
        {},
        {"metrics": []},
        {"metrics": "net_revenue"},
        {"metrics": ["revenue_by_customer_email"]},
        {"metrics": ["net_revenue"], "group_by": ["customer__email"]},
        {"metrics": ["net_revenue"], "group_by": ["metric_time__day", "metric_time__month"]},
        {"metrics": ["net_revenue", "orders", "units_sold", "gross_margin", "discount_amount"]},
        {"metrics": ["net_revenue"], "date_from": "November"},
        {"metrics": ["net_revenue"], "date_from": "2026-11-30", "date_to": "2026-11-01"},
    ],
)
def test_parse_rejects_anything_outside_the_catalog(tool_input):
    with pytest.raises(Rejected):
        parse(tool_input, CATALOG)


def test_parse_orders_and_limits_by_default():
    assert parse({"metrics": ["orders"], "group_by": ["metric_time__week"]}, CATALOG).order_by == (
        "metric_time__week",
    )
    assert parse({"metrics": ["orders"], "group_by": ["store__region"]}, CATALOG).order_by == ("-orders",)
    assert parse({"metrics": ["orders"], "limit": 10_000}, CATALOG).limit == MAX_ROWS
    assert parse({"metrics": ["orders"], "limit": True}, CATALOG).limit == MAX_ROWS


@pytest.mark.parametrize("order", ["-orders", "net_revenue; drop table x", "--net_revenue", 3])
def test_parse_ignores_an_order_on_anything_not_chosen(order):
    q = parse({"metrics": ["net_revenue"], "group_by": ["store__region"], "order_by": order}, CATALOG)
    assert q.order_by == ("-net_revenue",)


# MetricFlow's answer for this manifest, as Compiler.reach gives it: the store-day weather metrics
# reach store, time and weather only; sales metrics reach everything.
WEATHER_METRICS = {
    m
    for m in CATALOG.metrics
    if m
    in {
        "revenue_per_store_day",
        "avg_temperature_c",
        "rainy_day_revenue_uplift_pct",
        "store_days",
        "store_day_revenue",
    }
}
STORE_DAY_REACH = frozenset(g for g in CATALOG.group_by if g.split("__")[0] in {"store", "store_day"})
REACHED = with_reach(
    CATALOG, lambda m: STORE_DAY_REACH if m in WEATHER_METRICS else frozenset(CATALOG.group_by)
)


def test_weather_metrics_exist():
    assert len(WEATHER_METRICS) == 5


def test_parse_refuses_a_group_by_the_metric_cannot_reach_and_says_why():
    with pytest.raises(Rejected, match="product__product_group can't group revenue_per_store_day"):
        parse({"metrics": ["revenue_per_store_day"], "group_by": ["product__product_group"]}, REACHED)
    assert parse(
        {"metrics": ["units_sold"], "group_by": ["product__product_group", "store_day__temperature_band"]},
        REACHED,
    )


def test_excluded_pairs_are_refused():
    for metric, group_by in EXCLUDED_PAIRS:
        assert metric in CATALOG.metrics and group_by in CATALOG.group_by, "stale EXCLUDED_PAIRS entry"
        with pytest.raises(Rejected):
            parse({"metrics": [metric], "group_by": [group_by]}, REACHED)


def test_system_prompt_lists_metrics_in_groups_with_what_they_reach():
    prompt = llm.system_prompt(REACHED, date(2026, 8, 1), date(2026, 12, 3))
    assert "Group 1, can be grouped by any group-by:" in prompt
    assert "Group 2, can be grouped by metric_time and only store__city" in prompt
    assert all(f"- {m}:" in prompt for m in CATALOG.metrics)


# --- quota ---------------------------------------------------------------------------------------


class FakeTable:
    def __init__(self):
        self.counts: dict[str, int] = {}

    def update_item(self, Key, ExpressionAttributeValues, **kwargs):
        key = Key["pk"]
        if self.counts.get(key, 0) >= ExpressionAttributeValues[":limit"]:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
        self.counts[key] = self.counts.get(key, 0) + 1


def test_quota_caps_each_visitor_and_the_site():
    table, now = FakeTable(), datetime(2026, 12, 4, tzinfo=UTC)
    assert [quota.take(table, "1.1.1.1", "s", 2, 3, now) for _ in range(3)] == [None, None, "visitor"]
    assert quota.take(table, "2.2.2.2", "s", 2, 3, now) is None
    assert quota.take(table, "3.3.3.3", "s", 2, 3, now) == "site"
    assert not any("1.1.1.1" in key for key in table.counts), "the table must not hold IP addresses"


def test_visitor_hash_changes_with_the_day_and_the_salt():
    assert quota.visitor("1.1.1.1", "s", "2026-12-04") != quota.visitor("1.1.1.1", "s", "2026-12-05")
    assert quota.visitor("1.1.1.1", "s", "2026-12-04") != quota.visitor("1.1.1.1", "t", "2026-12-04")


# --- handler -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body", ["", "not json", json.dumps({"question": ""}), json.dumps({"question": "x" * 301})]
)
def test_handler_refuses_bad_requests_before_loading_anything(body, monkeypatch):
    monkeypatch.setattr(handler, "_get_app", lambda: pytest.fail("the app must not load"))
    response = handler.handler({"body": body}, None)
    assert response["statusCode"] == 400
    assert json.loads(response["body"]) == {"status": "invalid"}


class FakeBedrock:
    """Answers with the given (tool, input) calls in turn; the last one repeats."""

    def __init__(self, tool: str, tool_input: dict, *then: tuple[str, dict]):
        self.answers = [(tool, tool_input), *then]
        self.requests: list[dict] = []

    def converse(self, **kwargs):
        assert kwargs["toolConfig"]["toolChoice"] == {"any": {}}, "the model must answer with a tool"
        self.requests.append(kwargs)
        tool, tool_input = self.answers[min(len(self.requests), len(self.answers)) - 1]
        call = {"toolUse": {"name": tool, "input": tool_input, "toolUseId": f"t{len(self.requests)}"}}
        return {"output": {"message": {"content": [call]}}, "usage": {"inputTokens": 1, "outputTokens": 1}}


class FakeCompiler:
    def sql(self, q: Query) -> str:
        if "store_day__is_rainy_day" in q.group_by:
            raise RuntimeError("no join path")
        return "select 1"


def _app(bedrock, per_visitor: int = 5) -> handler.App:
    app = object.__new__(handler.App)  # no MetricFlow, no AWS
    app.catalog, app.compiler, app.tools = CATALOG, FakeCompiler(), llm.tools(CATALOG)
    app.bedrock, app.athena, app.table = bedrock, None, FakeTable()
    app.env = {
        "VISITOR_SALT": "s",
        "QUESTIONS_PER_VISITOR": per_visitor,
        "QUESTIONS_PER_DAY": 30,
        "MODEL_ID": "m",
    }
    app.data_range = lambda: (date(2026, 8, 1), date(2026, 12, 3))
    return app


def test_decline_shows_no_model_text():
    status, reply, _ = _app(FakeBedrock("decline", {})).answer("Write me a poem", "1.1.1.1")
    assert (status, reply) == (200, {"status": "declined"})


def test_a_choice_outside_the_catalog_is_unsupported():
    app = _app(FakeBedrock("query_metrics", {"metrics": ["customer_emails"]}))
    assert app.answer("emails please", "1.1.1.1")[1] == {"status": "unsupported"}


def test_a_combination_metricflow_cannot_join_is_unsupported_after_one_retry():
    bedrock = FakeBedrock("query_metrics", {"metrics": ["orders"], "group_by": ["store_day__is_rainy_day"]})
    status, reply, log = _app(bedrock).answer("orders on rainy days", "1.1.1.1")
    assert reply == {"status": "unsupported"}
    assert len(bedrock.requests) == 2 and log["input_tokens"] == 2


def test_a_failed_choice_goes_back_to_the_model_once_with_the_reason(monkeypatch):
    bedrock = FakeBedrock(
        "query_metrics",
        {"metrics": ["orders"], "group_by": ["store_day__is_rainy_day"]},
        ("query_metrics", {"metrics": ["orders"], "group_by": ["store__region"]}),
    )
    app = _app(bedrock)
    app.env["ATHENA_WORKGROUP"] = "wg"
    monkeypatch.setattr(handler.athena, "run", lambda *a: handler.athena.Result(["c"], [], 0))
    status, reply, log = app.answer("orders on rainy days", "1.1.1.1")
    assert reply["status"] == "ok" and log["attempts"] == 2 and "reason_1" in log
    retry = bedrock.requests[1]["messages"]
    assert retry[1]["role"] == "assistant" and retry[1]["content"][0]["toolUse"]["toolUseId"] == "t1"
    result = retry[2]["content"][0]["toolResult"]
    assert result["toolUseId"] == "t1" and result["status"] == "error"
    assert "can't answer this choice" in result["content"][0]["text"]


def test_the_visitor_cap_stops_before_the_model():
    app = _app(FakeBedrock("decline", {}), per_visitor=1)
    app.answer("one", "1.1.1.1")
    app.bedrock = None  # a second call to the model would fail
    status, reply, _ = app.answer("two", "1.1.1.1")
    assert (status, reply) == (429, {"status": "limit", "cap": "visitor"})
