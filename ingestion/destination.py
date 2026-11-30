"""Shared dlt pipeline factory: Athena destination with Iceberg tables staged through S3."""

from __future__ import annotations

import dlt

from ingestion.config import Settings


def make_pipeline(pipeline_name: str, settings: Settings) -> dlt.Pipeline:
    """Create a pipeline that writes Iceberg tables into the bronze Glue database.

    Layout in the lake bucket:
      s3://<bucket>/sde_bronze/<table>/          Iceberg tables (data + metadata)
      s3://<bucket>/sde_bronze_staging/<table>/  transient parquet staging files
    AWS credentials come from the default boto3 chain (env vars, profile, or GitHub OIDC).
    """
    credentials = {"region_name": settings.region}
    destination = dlt.destinations.athena(
        query_result_bucket=settings.athena_results_url,
        athena_work_group=settings.athena_workgroup,
        credentials=credentials,
    )
    staging = dlt.destinations.filesystem(bucket_url=settings.lake_url, credentials=credentials)
    return dlt.pipeline(
        pipeline_name=pipeline_name,
        destination=destination,
        staging=staging,
        dataset_name=settings.bronze_dataset,
        progress="log",
    )
