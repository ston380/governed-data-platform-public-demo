"""Runtime settings for the ingestion pipelines, read from environment variables.

Every variable has a demo-friendly default except ``SDE_LAKE_BUCKET``, which comes from
``terraform output lake_bucket``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Settings:
    region: str
    lake_bucket: str
    athena_workgroup: str
    bronze_dataset: str
    start_date: date

    @property
    def lake_url(self) -> str:
        return f"s3://{self.lake_bucket}"

    @property
    def athena_results_url(self) -> str:
        return f"s3://{self.lake_bucket}/athena-results/dlt/"


def load_settings() -> Settings:
    bucket = os.environ.get("SDE_LAKE_BUCKET", "").strip()
    if not bucket:
        raise RuntimeError(
            "SDE_LAKE_BUCKET is not set. Run `terraform -chdir=infra/terraform output lake_bucket` "
            "and export it (see .env.example)."
        )
    start = os.environ.get("SDE_START_DATE")
    return Settings(
        region=os.environ.get("SDE_AWS_REGION", os.environ.get("AWS_REGION", "eu-west-1")),
        lake_bucket=bucket,
        athena_workgroup=os.environ.get("SDE_ATHENA_WORKGROUP", "sde-demo"),
        bronze_dataset=os.environ.get("SDE_BRONZE_DATASET", "sde_bronze"),
        start_date=date.fromisoformat(start) if start else date.today() - timedelta(days=90),
    )
