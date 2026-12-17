from botocore.exceptions import ClientError

from ingestion.staging import expired_iceberg_tables


class FakeS3:
    def __init__(self, existing: set[str]):
        self.existing = existing

    def head_object(self, Bucket: str, Key: str):
        if f"s3://{Bucket}/{Key}" not in self.existing:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {}


def _iceberg(name: str, location: str) -> dict:
    return {"Name": name, "Parameters": {"table_type": "ICEBERG", "metadata_location": location}}


def test_iceberg_table_with_expired_metadata_is_listed():
    live = "s3://lake/sde_bronze_staging/live/metadata/00001.metadata.json"
    gone = "s3://lake/sde_bronze_staging/_dlt_version/metadata/00010.metadata.json"
    tables = [_iceberg("live", live), _iceberg("_dlt_version", gone)]
    assert expired_iceberg_tables(tables, FakeS3({live})) == ["_dlt_version"]


def test_parquet_staging_tables_are_left_alone():
    tables = [{"Name": "orders", "Parameters": {"EXTERNAL": "TRUE"}}, {"Name": "stores"}]
    assert expired_iceberg_tables(tables, FakeS3(set())) == []


def test_other_s3_errors_are_not_treated_as_expired():
    class DeniedS3:
        def head_object(self, Bucket, Key):
            raise ClientError({"Error": {"Code": "403"}}, "HeadObject")

    tables = [_iceberg("_dlt_version", "s3://lake/x.metadata.json")]
    try:
        expired_iceberg_tables(tables, DeniedS3())
    except ClientError:
        return
    raise AssertionError("a 403 must not drop the table")
