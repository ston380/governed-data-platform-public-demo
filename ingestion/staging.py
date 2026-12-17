"""Drop dlt staging Iceberg tables whose metadata the S3 lifecycle rule has expired.

The lake bucket expires everything under ``<bronze>_staging/`` after a few days
(``expire-dlt-staging`` in infra/terraform/storage.tf). That suits the Parquet
staging tables, which simply read as empty, but dlt also keeps ``_dlt_version``
there as an Iceberg table. Once its metadata file expires, Glue still points at
it and every load fails with ICEBERG_MISSING_METADATA. Dropping the Glue entry
lets dlt recreate the table on the next load. See docs/lessons-learned.md (B5).
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import boto3
from botocore.exceptions import ClientError

log = logging.getLogger(__name__)


def _metadata_exists(s3, uri: str) -> bool:
    parsed = urlparse(uri)
    try:
        s3.head_object(Bucket=parsed.netloc, Key=parsed.path.lstrip("/"))
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise
    return True


def expired_iceberg_tables(tables: list[dict], s3) -> list[str]:
    """Names of Iceberg tables whose metadata_location no longer exists."""
    expired = []
    for table in tables:
        params = table.get("Parameters") or {}
        if params.get("table_type", "").upper() != "ICEBERG":
            continue
        location = params.get("metadata_location")
        if location and not _metadata_exists(s3, location):
            expired.append(table["Name"])
    return expired


def drop_expired_staging_tables(region: str, bronze_dataset: str) -> list[str]:
    """Delete the Glue entries of expired Iceberg tables in ``<bronze_dataset>_staging``."""
    database = f"{bronze_dataset}_staging"
    glue = boto3.client("glue", region_name=region)
    s3 = boto3.client("s3", region_name=region)
    try:
        tables = [
            t
            for page in glue.get_paginator("get_tables").paginate(DatabaseName=database)
            for t in page["TableList"]
        ]
    except glue.exceptions.EntityNotFoundException:
        return []
    expired = expired_iceberg_tables(tables, s3)
    for name in expired:
        glue.delete_table(DatabaseName=database, Name=name)
        log.warning("dropped %s.%s: its Iceberg metadata had expired; dlt recreates it", database, name)
    return expired
