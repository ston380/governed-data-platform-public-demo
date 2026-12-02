############################################
# Lake Formation: column-level access for the analyst on bronze and silver
############################################
# Hybrid access mode: only the principals opted in per table are checked by Lake Formation.
# Everyone else (pipeline role, data admin, Power BI reader, CI) keeps plain IAM access, so
# dlt, dbt and the ci_* databases work as before.
#
# How the analyst is restricted:
#   - every bronze and silver table is tagged sensitivity=internal, and the columns declared
#     `meta: {sensitivity: pii}` or `confidential` in the dbt YAML get that value instead;
#   - the analyst may SELECT only what is tagged internal, so PII and confidential columns
#     (customer identifiers, payroll amounts, loan terms) are invisible;
#   - the analyst is opted in to Lake Formation per table;
#   - the analyst has no IAM S3 read on these prefixes, so a table that is not yet tagged and
#     opted in (dlt or dbt recreated it) is unreadable: it fails closed, not open.
# Tags and opt-ins are per table, and dlt and dbt can recreate tables, so they are applied by
# scripts/apply_lf_governance.py after every pipeline run, not by Terraform.

locals {
  lf_governed_databases = toset([var.bronze_database, var.silver_database])
  lf_restricted_users   = [aws_iam_user.analyst.arn]
}

data "aws_iam_session_context" "current" {
  arn = data.aws_caller_identity.current.arn
}

# Replaces the account's whole Lake Formation settings. The IAM_ALLOWED_PRINCIPALS defaults keep
# new databases and tables (CI's ci_*, new dlt/dbt tables) on IAM-only access, as before.
resource "aws_lakeformation_data_lake_settings" "this" {
  admins = [
    data.aws_iam_session_context.current.issuer_arn, # whoever runs Terraform
    aws_iam_role.pipeline.arn,                       # tags tables and opts the analyst in after each run
  ]

  create_database_default_permissions {
    principal   = "IAM_ALLOWED_PRINCIPALS"
    permissions = ["ALL"]
  }

  create_table_default_permissions {
    principal   = "IAM_ALLOWED_PRINCIPALS"
    permissions = ["ALL"]
  }

  parameters = {
    CROSS_ACCOUNT_VERSION = "4"
    SET_CONTEXT           = "TRUE"
  }
}

# Lake Formation reads the data with its service-linked role and hands the opted-in principal
# temporary credentials scoped to the columns it may see.
resource "aws_lakeformation_resource" "governed" {
  for_each                = local.lf_governed_databases
  arn                     = "${aws_s3_bucket.lake.arn}/${each.key}"
  use_service_linked_role = true
  hybrid_access_enabled   = true

  depends_on = [aws_lakeformation_data_lake_settings.this]
}

import {
  to = aws_lakeformation_lf_tag.sensitivity
  id = "${local.account_id}:sensitivity"
}

resource "aws_lakeformation_lf_tag" "sensitivity" {
  key    = "sensitivity"
  values = ["internal", "confidential", "pii"]

  depends_on = [aws_lakeformation_data_lake_settings.this]
}

# Being a data lake admin doesn't let the pipeline attach a tag that another principal created:
# AddLFTagsToResource needs ASSOCIATE on the tag itself. Without this grant every table the
# pipeline creates stays untagged, and so unreadable for the analyst (lessons-learned D10).
resource "aws_lakeformation_permissions" "pipeline_tag_associate" {
  principal   = aws_iam_role.pipeline.arn
  permissions = ["ASSOCIATE", "DESCRIBE"]

  lf_tag {
    key    = aws_lakeformation_lf_tag.sensitivity.key
    values = aws_lakeformation_lf_tag.sensitivity.values
  }

  # Lake Formation stores a grant on all of a tag's values as "*", so the read-back never matches
  # the list and every plan would replace the grant: ignore it. But "*" means the values at grant
  # time, not values added later (lessons-learned D11), so re-grant whenever the tag changes.
  lifecycle {
    ignore_changes       = [lf_tag]
    replace_triggered_by = [aws_lakeformation_lf_tag.sensitivity]
  }

  depends_on = [aws_lakeformation_data_lake_settings.this]
}

resource "aws_lakeformation_permissions" "restricted_describe_db" {
  for_each    = { for pair in setproduct(local.lf_restricted_users, local.lf_governed_databases) : "${pair[0]}|${pair[1]}" => pair }
  principal   = each.value[0]
  permissions = ["DESCRIBE"]

  database {
    name = each.value[1]
  }

  # The provider reads IAM_ALLOWED_PRINCIPALS' ALL on the database into this grant, so every plan
  # would replace it. The real grant is DESCRIBE only (aws lakeformation list-permissions).
  lifecycle {
    ignore_changes = [permissions]
  }

  depends_on = [aws_lakeformation_data_lake_settings.this]
}

resource "aws_lakeformation_permissions" "restricted_internal_columns" {
  for_each    = toset(local.lf_restricted_users)
  principal   = each.value
  permissions = ["SELECT", "DESCRIBE"]

  lf_tag_policy {
    resource_type = "TABLE"
    expression {
      key    = aws_lakeformation_lf_tag.sensitivity.key
      values = ["internal"]
    }
  }

  depends_on = [aws_lakeformation_data_lake_settings.this]
}
