# Data lake bucket. Prefixes match the Glue database names:
#   sde_bronze/          Iceberg tables written by dlt
#   sde_bronze_staging/  transient parquet staging files (dlt), expired; this also expires dlt's
#                        Iceberg _dlt_version staging table, which ingestion/staging.py drops and dlt recreates
#   sde_silver/ sde_gold/  Iceberg tables written by dbt-athena
#   sde_governance/      the customer erasure list (scripts/privacy.py); pipeline and data admin only
#   athena-results/<workgroup>/  query results, one prefix per workgroup, expired
# Versioning stays off: Iceberg keeps its own snapshots, and S3 versions would only add cost.

resource "aws_s3_bucket" "lake" {
  bucket        = local.lake_bucket
  force_destroy = true # demo: `terraform destroy` removes the data as well
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    id     = "expire-athena-results"
    status = "Enabled"
    filter {
      prefix = "athena-results/"
    }
    expiration {
      days = var.temp_object_expiry_days
    }
  }

  rule {
    id     = "expire-dlt-staging"
    status = "Enabled"
    filter {
      prefix = "${var.bronze_database}_staging/"
    }
    expiration {
      days = var.temp_object_expiry_days
    }
  }

  rule {
    id     = "abort-incomplete-multipart"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_glue_catalog_database" "layer" {
  for_each     = local.glue_dbs
  name         = each.key
  location_uri = "s3://${aws_s3_bucket.lake.bucket}/${each.key}/"
  description  = "simple-data-env-demo ${each.key} layer"
}

# One workgroup per identity, each with its own enforced result prefix, so no identity can
# read another's query results (they hold whatever was selected, from any layer).
#   sde-demo           pipeline role (dlt, dbt, CI) and the data admin
#   sde-demo-powerbi   Power BI reader
#   sde-demo-analyst   analyst (DBeaver)
#   sde-demo-chat      the showcase chat (chat.tf), when enabled
locals {
  athena_workgroups = merge(
    {
      pipeline = var.athena_workgroup
      powerbi  = "${var.name_prefix}-powerbi"
      analyst  = "${var.name_prefix}-analyst"
    },
    var.chat_enabled ? { chat = "${var.name_prefix}-chat" } : {},
  )
}

moved {
  from = aws_athena_workgroup.sde
  to   = aws_athena_workgroup.sde["pipeline"]
}

resource "aws_athena_workgroup" "sde" {
  for_each      = local.athena_workgroups
  name          = each.value
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = each.key == "chat" ? var.chat_bytes_scanned_cutoff : var.athena_bytes_scanned_cutoff

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.lake.bucket}/athena-results/${each.value}/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
