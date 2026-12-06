"""Build the chat Lambda package: chat/dist/chat.zip (Python 3.12, arm64).

The zip holds the chat/ code, the production semantic manifest and MetricFlow with its
dependencies, without dbt: the Lambda only compiles SQL (chat/compiler.py). boto3 comes from the
Lambda runtime. Terraform deploys the zip (infra/terraform/chat.tf, chat_enabled = true).

usage:  uv run python scripts/build_chat.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT / "chat"
BUILD = CHAT / "build"
ZIP = CHAT / "dist" / "chat.zip"
GOLD = "sde_gold"


def run(cmd: list[str], cwd: Path = ROOT) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def manifest() -> Path:
    """Parse the dbt project with the default (production) target and check it points at gold."""
    env = os.environ | {"DBT_TARGET": "dev", "SDE_LAKE_BUCKET": os.environ.get("SDE_LAKE_BUCKET", "unused")}
    subprocess.run(
        ["dbt", "parse", "--no-partial-parse", "--quiet", "--profiles-dir", "."],
        cwd=ROOT / "transform",
        env=env,
        check=True,
    )
    path = ROOT / "transform" / "target" / "semantic_manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    schemas = {m["node_relation"]["schema_name"] for m in data["semantic_models"]}
    if schemas != {GOLD}:
        sys.exit(f"semantic models read {sorted(schemas)}, expected only {GOLD}: wrong dbt target?")
    return path


def main() -> int:
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    run(
        [
            "uv", "pip", "install", "--quiet", "--target", str(BUILD),
            "--python-platform", "aarch64-manylinux2014", "--python-version", "3.12",
            f"metricflow=={version('metricflow')}",
        ]
    )  # fmt: skip
    shutil.copytree(CHAT, BUILD / "chat", ignore=shutil.ignore_patterns("build", "dist", "__pycache__"))
    shutil.copy(manifest(), BUILD / "chat" / "semantic_manifest.json")
    ZIP.parent.mkdir(exist_ok=True)
    archive = shutil.make_archive(str(ZIP.with_suffix("")), "zip", BUILD)
    print(f"{archive}: {Path(archive).stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
