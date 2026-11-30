"""Regenerate powerbi/measures.dax and powerbi/measures_query.dax from the TMDL model.

The TMDL file (_Measures.tmdl) is the source of truth; the two .dax files are readable copies:
  measures.dax        every measure grouped by display folder, with description and format
  measures_query.dax  the same measures as DEFINE MEASURE statements for DAX query view

usage (from the repo root):  uv run python scripts/gen_measures_dax.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "powerbi"
TMDL = ROOT / "SalesDemo.SemanticModel" / "definition" / "tables" / "_Measures.tmdl"


def parse_measures(text: str) -> list[tuple[str, str, str, dict]]:
    lines = text.replace("\r\n", "\n").split("\n")
    measures, i = [], 0
    while i < len(lines):
        m = re.match(r"^\tmeasure ('(?:[^']|'')+'|[^ =]+) =(.*)$", lines[i])
        if m:
            name = m.group(1).strip("'").replace("''", "'")
            desc = lines[i - 1][5:].strip() if lines[i - 1].startswith("\t///") else ""
            rest = m.group(2).strip()
            if rest in ("```", ""):  # multi-line expression: ``` fenced, or (as Desktop saves it) bare
                body = []
                i += 1
                if rest == "```":
                    while lines[i].strip() != "```":
                        body.append(lines[i][3:] if lines[i].startswith("\t\t\t") else lines[i].strip())
                        i += 1
                else:  # bare block: lines indented 3 tabs; blank lines inside count if more body follows
                    while i < len(lines) and (
                        lines[i].startswith("\t\t\t")
                        or (
                            not lines[i].strip()
                            and any(ln.strip() for ln in lines[i:])
                            and next(ln for ln in lines[i:] if ln.strip()).startswith("\t\t\t")
                        )
                    ):
                        body.append(lines[i][3:])
                        i += 1
                    i -= 1  # leave i on the last body line; properties follow
                nonblank = [b for b in body if b.strip()]
                indent = min(len(b) - len(b.lstrip()) for b in nonblank)
                expr = "\n".join(b[indent:] for b in body).strip("\n")
            else:
                expr = m.group(2).strip()
            props, j = {}, i + 1
            while j < len(lines) and lines[j].startswith("\t\t"):
                key, _, value = lines[j].strip().partition(":")
                props[key] = value.strip() or True
                j += 1
            measures.append((name, desc, expr, props))
        i += 1
    return measures


def indent(expr: str, n: int) -> str:
    return "\n".join((" " * n + line) if line.strip() else "" for line in expr.split("\n"))


def main() -> None:
    measures = parse_measures(TMDL.read_text(encoding="utf-8"))
    folders = list(dict.fromkeys(p.get("displayFolder") for *_, p in measures))
    doc = [
        "// All measures in the _Measures table, generated from SalesDemo.SemanticModel"
        " (TMDL is the source of truth).",
        "// Regenerate with: uv run python scripts/gen_measures_dax.py",
        "// Amounts are EUR; revenue counts completed orders only."
        " Rolling windows end on the last date in context,",
        "// capped at the last sales date, and stay blank until a full window of history exists.",
        "",
    ]
    query = [
        "// Bulk-add every measure via Power BI Desktop's DAX query view"
        " (paste, then 'Update model with changes').",
        "// Needs an empty _Measures table first (Home > Enter data > Name: _Measures)."
        " Generated from the TMDL model;",
        "// set format strings / folders afterwards, or just open SalesDemo.pbip, which already has them.",
        "",
        "DEFINE",
    ]
    for folder in folders:
        doc += [f"// ===== {folder}" + (" (hidden)" if folder == "Helpers" else ""), ""]
        for name, desc, expr, p in (m for m in measures if m[3].get("displayFolder") == folder):
            if desc:
                doc.append(f"// {desc}")
            if p.get("formatString"):
                doc.append(f"// format: {p['formatString']}")
            doc += [f"{name} =", indent(expr, 4), ""]
            query.append(f"    MEASURE '_Measures'[{name}] =\n{indent(expr, 8)}")
    query += [
        "",
        "EVALUATE",
        "SUMMARIZECOLUMNS (",
        "    dim_date[year_month],",
        '    "Net Revenue", [Net Revenue],',
        '    "Net Revenue 30d Avg", [Net Revenue 30d Avg],',
        '    "Bollinger Upper", [Bollinger Upper (+1 SD)],',
        '    "Bollinger Lower", [Bollinger Lower (-1 SD)],',
        '    "Days Above Band", [Days Above Band],',
        '    "Days Below Band", [Days Below Band]',
        ")",
        "ORDER BY dim_date[year_month]",
        "",
    ]
    (ROOT / "measures.dax").write_text("\n".join(doc), encoding="utf-8", newline="\n")
    (ROOT / "measures_query.dax").write_text("\n".join(query), encoding="utf-8", newline="\n")
    print(f"wrote {len(measures)} measures in {len(folders)} folders")


if __name__ == "__main__":
    main()
