"""Turn the model's tool call into a checked query, or refuse it.

The tool schema already limits the model to catalog names, but the schema is a request, not a
guarantee: every field is checked again here, and anything outside the catalog is rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from chat.catalog import Catalog

MAX_METRICS = 4
MAX_GROUP_BY = 2
MAX_ROWS = 50


class Rejected(ValueError):
    """The tool call can't become a query; the message is for logs, not for the page."""


@dataclass(frozen=True)
class Query:
    metrics: tuple[str, ...]
    group_by: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    order_by: tuple[str, ...] = ()  # names, "-" prefix for descending
    limit: int = MAX_ROWS


def _names(value, allowed, what: str, most: int) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Rejected(f"{what}: not a list of names")
    names = tuple(dict.fromkeys(value))  # drop repeats, keep order
    if len(names) > most:
        raise Rejected(f"{what}: more than {most}")
    if unknown := [n for n in names if n not in allowed]:
        raise Rejected(f"{what}: not in the catalog: {unknown}")
    return names


def _date(value, what: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as e:
        raise Rejected(f"{what}: not a yyyy-mm-dd date") from e


def parse(tool_input: dict, catalog: Catalog) -> Query:
    metrics = _names(tool_input.get("metrics"), catalog.metrics, "metrics", MAX_METRICS)
    if not metrics:
        raise Rejected("metrics: none chosen")
    group_by = _names(tool_input.get("group_by"), catalog.group_by, "group_by", MAX_GROUP_BY)
    if sum(g.startswith("metric_time__") for g in group_by) > 1:
        raise Rejected("group_by: more than one time grain")
    for g in group_by:
        if cannot := [m for m in metrics if not catalog.can_group(m, g)]:
            raise Rejected(
                f"group_by: {g} can't group {', '.join(cannot)}. Choose metrics from a group that "
                f"allows {g}, or group-bys that every chosen metric's group allows."
            )

    date_from, date_to = (
        _date(tool_input.get("date_from"), "date_from"),
        _date(tool_input.get("date_to"), "date_to"),
    )
    if date_from and date_to and date_from > date_to:
        raise Rejected("dates: date_from is after date_to")

    order_by = ()
    order = tool_input.get("order_by")
    if isinstance(order, str) and order.removeprefix("-") in metrics + group_by:
        order_by = (order,)
    # an order on anything else is ignored: the defaults below read well enough
    elif time := [g for g in group_by if g.startswith("metric_time__")]:
        order_by = (time[0],)  # a time series reads in time order
    elif group_by:
        order_by = (f"-{metrics[0]}",)  # otherwise the biggest first

    limit = tool_input.get("limit", MAX_ROWS)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_ROWS:
        limit = MAX_ROWS
    return Query(metrics, group_by, date_from, date_to, order_by, limit)
