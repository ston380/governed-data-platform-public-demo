"""Report rules for the Power BI report (docs/operations-guide.md section 2.6).

1. Visuals never show raw model names. Every field on a visual (axis, legend, values, slicer,
   table column, card) and every filter card must carry a natural-language ``displayName``,
   for example "Product" for ``product_name`` and "Date" for ``calendar_date``.
2. A subtitle expands on its title and never repeats it. With nothing to add, it is switched off.
   A title or subtitle may be bound to a measure (dynamic text); then the two must be different measures.
3. The time series charts follow the shared Daily / Weekly / Monthly slicer (the Granularity field parameter)
   and hide incomplete weeks and months.
4. Cards never show (Blank). A card whose number comes from a rolling window, which is blank until the window
   has enough history, shows a hidden text "... Label" measure that returns --- instead.
5. Every chart and table uses a custom report-page tooltip (a hidden tooltip* page), never the default one.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

REPORT = Path(__file__).resolve().parents[1] / "powerbi" / "SalesDemo.Report" / "definition"
VISUALS = sorted(REPORT.glob("pages/*/visuals/*/visual.json"))


def _fields(visual: dict):
    """Yield (where, field, displayName) for every projection and filter of a visual.

    A projection filled by a field parameter is named by the parameter's label (Daily, Weekly, ...),
    so it needs no displayName of its own; a displayName it does carry is still checked.
    """
    for role, part in visual["visual"].get("query", {}).get("queryState", {}).items():
        by_param = {
            i
            for fp in part.get("fieldParameters", [])
            for i in range(fp["index"], fp["index"] + max(int(fp.get("length", 1)), 1))
        }
        for i, proj in enumerate(part["projections"]):
            if i in by_param and not proj.get("displayName"):
                continue
            yield f"{role} {proj['queryRef']}", proj["field"], proj.get("displayName")
    for flt in visual.get("filterConfig", {}).get("filters", []):
        yield f"filter {flt['name']}", flt["field"], flt.get("displayName")


def _raw_name(field: dict) -> str:
    kind = next(iter(field))
    return field[kind].get("Property", "")


def test_report_has_visuals():
    assert VISUALS, f"no visuals found under {REPORT}"


@pytest.mark.parametrize("path", VISUALS, ids=lambda p: f"{p.parts[-4]}/{p.parts[-2]}")
def test_fields_have_natural_language_names(path: Path):
    visual = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    for where, field, name in _fields(visual):
        if not name or not name.strip():
            problems.append(f"{where}: no displayName")
        elif "_" in name or name == _raw_name(field):
            problems.append(f"{where}: displayName {name!r} looks like a raw model name")
    assert not problems, "\n".join(problems)


def _literal(props: dict, key: str):
    value = props.get(key, {}).get("expr", {}).get("Literal", {}).get("Value")
    return value.strip("'").replace("''", "'") if isinstance(value, str) else value


def _measure(props: dict, key: str):
    """Name of the measure a text property is bound to (dynamic title or subtitle), else None."""
    return props.get(key, {}).get("expr", {}).get("Measure", {}).get("Property")


@pytest.mark.parametrize("path", VISUALS, ids=lambda p: f"{p.parts[-4]}/{p.parts[-2]}")
def test_subtitle_adds_to_the_title(path: Path):
    """Rule: a subtitle expands on the title and never repeats it; with nothing to add it is switched off.

    The base theme turns subtitles on, and an empty subtitle repeats the title, so every visual sets
    its subtitle explicitly: shown with its own text, or hidden.
    """
    vco = json.loads(path.read_text(encoding="utf-8"))["visual"].get("visualContainerObjects", {})
    sub = (vco.get("subTitle") or [{}])[0].get("properties", {})
    assert _literal(sub, "show") in ("true", "false"), "subTitle.show must be set explicitly"
    if _literal(sub, "show") == "true":
        title_props = (vco.get("title") or [{}])[0].get("properties", {})
        if _measure(sub, "text"):
            assert _measure(sub, "text") != _measure(title_props, "text"), (
                "subtitle is bound to the title's measure"
            )
            return
        title = (_literal(title_props, "text") or "").strip()
        text = (_literal(sub, "text") or "").strip()
        assert text, "a shown subtitle needs its own text"
        assert text.lower() != title.lower(), f"subtitle repeats the title {title!r}"


TIME_SERIES_CHARTS = ["overview/visuals/comboRevenueTrend", "trends/visuals/lineBollinger"]


@pytest.mark.parametrize("chart", TIME_SERIES_CHARTS)
def test_time_series_chart_follows_granularity(chart: str):
    visual = json.loads((REPORT / "pages" / chart / "visual.json").read_text(encoding="utf-8"))
    category = visual["visual"]["query"]["queryState"]["Category"]
    params = [fp["parameterExpr"]["Column"] for fp in category.get("fieldParameters", [])]
    assert [(p["Expression"]["SourceRef"]["Entity"], p["Property"]) for p in params] == [
        ("Granularity", "Granularity")
    ], "the axis must be the Granularity field parameter"
    filters = {f["name"]: f for f in visual.get("filterConfig", {}).get("filters", [])}
    assert "periodComplete" in filters, (
        "incomplete weeks and months must be filtered out (Period Is Complete = 1)"
    )
    assert filters["periodComplete"]["field"]["Measure"]["Property"] == "Period Is Complete"


@pytest.mark.parametrize("page", sorted({c.split("/")[0] for c in TIME_SERIES_CHARTS}))
def test_granularity_slicer_is_synced(page: str):
    path = REPORT / "pages" / page / "visuals" / "slicerGranularity" / "visual.json"
    assert path.exists(), f"{page} has no granularity slicer"
    visual = json.loads(path.read_text(encoding="utf-8"))["visual"]
    field = visual["query"]["queryState"]["Values"]["projections"][0]["field"]["Column"]
    assert (field["Expression"]["SourceRef"]["Entity"], field["Property"]) == ("Granularity", "Granularity")
    assert visual.get("syncGroup", {}).get("groupName") == "granularity", (
        "the slicers must share one sync group"
    )


def _measures() -> dict[str, tuple[str, dict]]:
    """name -> (expression, properties), parsed from the TMDL with the generator's own parser."""
    path = Path(__file__).resolve().parents[1] / "scripts" / "gen_measures_dax.py"
    spec = importlib.util.spec_from_file_location("gen_measures_dax", path)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return {
        name: (expr, props)
        for name, _, expr, props in gen.parse_measures(gen.TMDL.read_text(encoding="utf-8"))
    }


def _blank_until_history(measures: dict[str, tuple[str, dict]]) -> set[str]:
    """Measures that stay blank until a rolling window has enough history, directly or via another measure.

    A measure wrapped in COALESCE handles the blank itself and stops the chain.
    """
    blank = {n for n, (expr, _) in measures.items() if "_hasWindow" in expr}
    changed = True
    while changed:
        changed = False
        for name, (expr, _) in measures.items():
            if name in blank or expr.lstrip().startswith("COALESCE"):
                continue
            if any(ref in blank for ref in re.findall(r"\[([^\]]+)\]", expr)):
                blank.add(name)
                changed = True
    return blank


def test_cards_never_show_blank():
    measures = _measures()
    blank = _blank_until_history(measures)
    problems = []
    for path in VISUALS:
        visual = json.loads(path.read_text(encoding="utf-8"))["visual"]
        if visual["visualType"] != "card":
            continue
        for part in visual["query"]["queryState"].values():
            for proj in part["projections"]:
                name = proj["field"].get("Measure", {}).get("Property")
                # Text measures (no format string) return their own placeholder; numbers show (Blank).
                if name in blank and measures[name][1].get("formatString"):
                    problems.append(
                        f"{path.parts[-4]}/{path.parts[-2]}: [{name}] can be blank; show a text Label measure"
                    )
    assert not problems, "\n".join(problems)


CHART_TYPES = {"clusteredBarChart", "lineChart", "lineClusteredColumnComboChart", "pivotTable", "tableEx"}


def _literal_prop(entries: list, key: str):
    value = (
        (entries or [{}])[0]
        .get("properties", {})
        .get(key, {})
        .get("expr", {})
        .get("Literal", {})
        .get("Value")
    )
    return value.strip("'") if isinstance(value, str) else value


CHARTS = [
    p for p in VISUALS if json.loads(p.read_text(encoding="utf-8"))["visual"]["visualType"] in CHART_TYPES
]


@pytest.mark.parametrize("path", CHARTS, ids=lambda p: f"{p.parts[-4]}/{p.parts[-2]}")
def test_charts_use_a_custom_tooltip(path: Path):
    visual = json.loads(path.read_text(encoding="utf-8"))["visual"]
    tip = visual.get("visualContainerObjects", {}).get("visualTooltip")
    # Desktop's "Report page" is stored as 'Canvas'; 'ReportPage' is silently ignored (lessons-learned F9).
    assert _literal_prop(tip, "type") == "Canvas", "set the tooltip to a report page (type 'Canvas')"
    section = _literal_prop(tip, "section")
    page = REPORT / "pages" / str(section) / "page.json"
    assert page.exists(), f"tooltip page {section!r} does not exist"
    assert json.loads(page.read_text(encoding="utf-8")).get("type") == "Tooltip", (
        f"{section} is not a tooltip page"
    )
