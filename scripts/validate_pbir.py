"""Validate the Power BI report definition (PBIR JSON) against Microsoft's published schemas.

Use it after editing report files by hand or by script, before opening the project in Desktop.
It fetches each file's $schema (and the schemas it references) from developer.microsoft.com.
Desktop remains the final check: schemas cover structure, not whether a formatting property
name is one Power BI actually uses.

usage (from the repo root):
  uv run --with jsonschema --with referencing python scripts/validate_pbir.py
"""

from __future__ import annotations

import functools
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from jsonschema import Draft7Validator, validators
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

REPORT = Path(__file__).resolve().parents[1] / "powerbi" / "SalesDemo.Report" / "definition"


@functools.lru_cache(None)
def fetch(uri: str) -> dict:
    with urllib.request.urlopen(uri.split("#")[0], timeout=30) as resp:
        return json.load(resp)


registry = Registry(retrieve=lambda uri: Resource.from_contents(fetch(uri), default_specification=DRAFT7))


def schema_for(uri: str) -> tuple[dict, str]:
    """Return the schema; fall back to the newest published version if Desktop is ahead of the docs."""
    try:
        return fetch(uri), uri
    except urllib.error.HTTPError:
        base, version = uri.rsplit("/", 2)[0], uri.rsplit("/", 2)[1]
        major, minor, _ = (int(x) for x in version.split("."))
        for m in range(minor - 1, -1, -1):
            candidate = f"{base}/{major}.{m}.0/schema.json"
            try:
                return fetch(candidate), candidate
            except urllib.error.HTTPError:
                continue
        raise


def main() -> int:
    files = [REPORT / "report.json", REPORT / "pages" / "pages.json"]
    files += sorted(REPORT.glob("pages/*/page.json")) + sorted(REPORT.glob("pages/*/visuals/*/visual.json"))
    failed = 0
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        schema, used = schema_for(doc["$schema"])
        cls = validators.validator_for(schema, default=Draft7Validator)
        errors = [
            e
            for e in cls(schema, registry=registry).iter_errors(doc)
            # a fallback schema pins its own $schema URL and may not know newer properties
            if used == doc["$schema"] or e.validator not in ("const", "additionalProperties")
        ]
        rel = f.relative_to(REPORT)
        note = "" if used == doc["$schema"] else f"  (checked against {used.rsplit('/', 2)[1]})"
        if errors:
            failed += 1
            print(f"FAIL {rel}{note}")
            for e in errors[:6]:
                print("    ", "/".join(map(str, e.path)) or "<root>", "->", e.message[:200])
        else:
            print(f"ok   {rel}{note}")
    print(f"{len(files)} files, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
