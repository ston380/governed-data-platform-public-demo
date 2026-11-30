############################################
# GitHub Actions -> AWS via OIDC (no stored access keys)
############################################

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_github_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 0 : 1
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  github_sub_prefix = var.github_oidc_sub_prefix != "" ? var.github_oidc_sub_prefix : "repo:${var.github_repo}"
  github_oidc_arn   = var.create_github_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn

  # Built from the names (not the resource ARNs) so the policies are known at plan time.
  workgroup_arn         = "arn:${local.partition}:athena:${var.region}:${local.account_id}:workgroup/${local.athena_workgroups.pipeline}"
  powerbi_workgroup_arn = "arn:${local.partition}:athena:${var.region}:${local.account_id}:workgroup/${local.athena_workgroups.powerbi}"
  analyst_workgroup_arn = "arn:${local.partition}:athena:${var.region}:${local.account_id}:workgroup/${local.athena_workgroups.analyst}"
  datacatalog_arn       = "arn:${local.partition}:athena:${var.region}:${local.account_id}:datacatalog/AwsDataCatalog"
  results_arn           = "${aws_s3_bucket.lake.arn}/athena-results"
  catalog_arn           = "arn:${local.partition}:glue:${var.region}:${local.account_id}:catalog"
  db_arn                = "arn:${local.partition}:glue:${var.region}:${local.account_id}:database"
  table_arn             = "arn:${local.partition}:glue:${var.region}:${local.account_id}:table"

  athena_query_actions = [
    "athena:StartQueryExecution",
    "athena:StopQueryExecution",
    "athena:GetQueryExecution",
    "athena:GetQueryResults",
    "athena:GetQueryResultsStream",
    "athena:BatchGetQueryExecution",
    "athena:ListQueryExecutions",
    "athena:GetWorkGroup",
  ]
}

data "aws_iam_policy_document" "github_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.github_oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${local.github_sub_prefix}:*"]
    }
  }
}

resource "aws_iam_role" "pipeline" {
  name                 = "${var.name_prefix}-github-pipeline"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = 3600
}

# Read/write on the whole lake, plus managing tables in the sde_* Glue databases.
# Local developers use their own admin profile, so this role covers what CI needs.
data "aws_iam_policy_document" "pipeline" {
  statement {
    sid       = "LakeBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
    resources = [aws_s3_bucket.lake.arn]
  }
  statement {
    sid = "LakeObjects"
    actions = [
      "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
      "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts",
    ]
    resources = ["${aws_s3_bucket.lake.arn}/*"]
  }
  statement {
    sid       = "Athena"
    actions   = concat(local.athena_query_actions, ["athena:GetDataCatalog", "athena:ListDatabases", "athena:GetDatabase", "athena:ListTableMetadata", "athena:GetTableMetadata"])
    resources = [local.workgroup_arn, local.datacatalog_arn]
  }
  statement {
    sid = "GlueCatalog"
    actions = [
      "glue:GetCatalog", "glue:GetCatalogs",
      "glue:GetDatabase", "glue:GetDatabases", "glue:CreateDatabase", "glue:UpdateDatabase",
      "glue:GetTable", "glue:GetTables", "glue:CreateTable", "glue:UpdateTable", "glue:DeleteTable",
      "glue:BatchDeleteTable", "glue:GetTableVersion", "glue:GetTableVersions", "glue:DeleteTableVersion",
      "glue:BatchDeleteTableVersion",
      "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition", "glue:CreatePartition",
      "glue:BatchCreatePartition", "glue:UpdatePartition", "glue:DeletePartition", "glue:BatchDeletePartition",
    ]
    resources = [
      local.catalog_arn,
      "${local.db_arn}/default",
      "${local.db_arn}/sde_*",
      "${local.db_arn}/ci_*",
      "${local.table_arn}/sde_*/*",
      "${local.table_arn}/ci_*/*",
    ]
  }
  # CI drops its throwaway ci_<run id>_* databases. The real sde_* layers cannot be deleted.
  statement {
    sid     = "DropCiDatabases"
    actions = ["glue:DeleteDatabase"]
    resources = [
      local.catalog_arn,
      "${local.db_arn}/ci_*",
      "${local.table_arn}/ci_*/*",
      "arn:${local.partition}:glue:${var.region}:${local.account_id}:userDefinedFunction/ci_*/*",
    ]
  }
  # scripts/apply_lf_governance.py: tag bronze/silver tables and opt the analyst in after each run.
  # The role is a Lake Formation admin (lakeformation.tf); it already reads the whole lake via IAM.
  statement {
    sid = "LakeFormationGovernance"
    actions = [
      "lakeformation:GetResourceLFTags", "lakeformation:AddLFTagsToResource", "lakeformation:GetLFTag",
      "lakeformation:ListLakeFormationOptIns", "lakeformation:CreateLakeFormationOptIn",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "lake-access"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}

############################################
# Power BI Desktop: read-only access to the gold layer
############################################
# No access key is created here, so no secret ends up in Terraform state. Create one with:
#   aws iam create-access-key --user-name sde-demo-powerbi-reader

resource "aws_iam_user" "powerbi" {
  name = "${var.name_prefix}-powerbi-reader"

  # The console stores access-key descriptions as user tags (key = access key id); keep them.
  lifecycle {
    ignore_changes = [tags]
  }
}

data "aws_iam_policy_document" "powerbi" {
  # Queries run only in the sde-demo-powerbi workgroup, so results land in its own prefix.
  statement {
    sid       = "AthenaQueryInWorkgroup"
    actions   = local.athena_query_actions
    resources = [local.powerbi_workgroup_arn]
  }
  statement {
    sid       = "AthenaCatalogMetadata"
    actions   = ["athena:GetDataCatalog", "athena:ListDatabases", "athena:GetDatabase", "athena:ListTableMetadata", "athena:GetTableMetadata"]
    resources = [local.datacatalog_arn]
  }
  statement {
    sid       = "AthenaList"
    actions   = ["athena:ListDataCatalogs", "athena:ListWorkGroups"]
    resources = ["*"]
  }
  statement {
    sid       = "GlueGoldReadOnly"
    actions   = ["glue:GetCatalog", "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = [local.catalog_arn, "${local.db_arn}/default", "${local.db_arn}/${var.gold_database}", "${local.table_arn}/${var.gold_database}/*"]
  }
  statement {
    sid       = "ListLake"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.lake.arn]
  }
  statement {
    sid       = "ReadGoldData"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.lake.arn}/${var.gold_database}/*"]
  }
  statement {
    sid       = "OwnQueryResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${local.results_arn}/${local.athena_workgroups.powerbi}/*"]
  }
}

resource "aws_iam_user_policy" "powerbi" {
  name   = "gold-read-only"
  user   = aws_iam_user.powerbi.name
  policy = data.aws_iam_policy_document.powerbi.json
}

############################################
# SQL client (e.g. DBeaver): read-only on every sde_* layer, read/write in sde_sandbox
############################################
# Same approach as the Power BI user: no access key in Terraform state. Create one with:
#   aws iam create-access-key --user-name sde-demo-analyst
# Queries run only through the sde-demo-analyst workgroup, so its scan limit and result location apply.

resource "aws_iam_user" "analyst" {
  name = "${var.name_prefix}-analyst"

  # The console stores access-key descriptions as user tags (key = access key id); keep them.
  lifecycle {
    ignore_changes = [tags]
  }
}

locals {
  # Not sde_governance (the erasure list) and not the dlt staging prefix.
  analyst_readable_databases = [var.bronze_database, var.silver_database, var.gold_database, var.sandbox_database]
}

data "aws_iam_policy_document" "analyst" {
  statement {
    sid       = "AthenaQueryInWorkgroup"
    actions   = local.athena_query_actions
    resources = [local.analyst_workgroup_arn]
  }
  statement {
    sid       = "AthenaCatalogMetadata"
    actions   = ["athena:GetDataCatalog", "athena:ListDatabases", "athena:GetDatabase", "athena:ListTableMetadata", "athena:GetTableMetadata"]
    resources = [local.datacatalog_arn]
  }
  statement {
    sid       = "AthenaList"
    actions   = ["athena:ListDataCatalogs", "athena:ListWorkGroups"]
    resources = ["*"]
  }
  statement {
    sid     = "GlueReadOnly"
    actions = ["glue:GetCatalog", "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition"]
    resources = concat(
      [local.catalog_arn, "${local.db_arn}/default", "${local.db_arn}/sde_*"],
      [for db in local.analyst_readable_databases : "${local.table_arn}/${db}/*"],
    )
  }
  statement {
    sid       = "ListLake"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.lake.arn]
  }
  statement {
    sid       = "ReadUngovernedLayers"
    actions   = ["s3:GetObject"]
    resources = [for db in [var.gold_database, var.sandbox_database] : "${aws_s3_bucket.lake.arn}/${db}/*"]
  }
  # Bronze and silver are read through Lake Formation only (lakeformation.tf), which hides the
  # PII columns. No direct S3 read there, so an untagged (recreated) table stays unreadable.
  statement {
    sid       = "LakeFormationDataAccess"
    actions   = ["lakeformation:GetDataAccess"]
    resources = ["*"]
  }
  statement {
    sid       = "OwnQueryResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${local.results_arn}/${local.athena_workgroups.analyst}/*"]
  }
  # Sandbox: create, alter and drop tables, views and partitions, and write their data.
  # The database itself is Terraform-managed, so the analyst cannot drop it.
  statement {
    sid = "GlueSandboxWrite"
    actions = [
      "glue:CreateTable", "glue:UpdateTable", "glue:DeleteTable", "glue:BatchDeleteTable",
      "glue:GetTableVersion", "glue:GetTableVersions", "glue:DeleteTableVersion", "glue:BatchDeleteTableVersion",
      "glue:CreatePartition", "glue:BatchCreatePartition", "glue:UpdatePartition", "glue:BatchUpdatePartition",
      "glue:DeletePartition", "glue:BatchDeletePartition",
    ]
    resources = [local.catalog_arn, "${local.db_arn}/${var.sandbox_database}", "${local.table_arn}/${var.sandbox_database}/*"]
  }
  statement {
    sid = "SandboxData"
    actions = [
      "s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts",
    ]
    resources = ["${aws_s3_bucket.lake.arn}/${var.sandbox_database}/*"]
  }
  # Saved (named) queries and prepared statements in the sde-demo-analyst workgroup.
  statement {
    sid = "AthenaSavedQueries"
    actions = [
      "athena:CreateNamedQuery", "athena:GetNamedQuery", "athena:BatchGetNamedQuery", "athena:ListNamedQueries",
      "athena:UpdateNamedQuery", "athena:DeleteNamedQuery",
      "athena:CreatePreparedStatement", "athena:GetPreparedStatement", "athena:BatchGetPreparedStatement",
      "athena:ListPreparedStatements", "athena:UpdatePreparedStatement", "athena:DeletePreparedStatement",
    ]
    resources = [local.analyst_workgroup_arn]
  }
}

# A managed policy rather than an inline one: inline user policies are capped at 2,048 bytes.
resource "aws_iam_policy" "analyst" {
  name        = "${var.name_prefix}-analyst"
  description = "Read-only on all sde_* layers, read/write in ${var.sandbox_database}, via the ${local.athena_workgroups.analyst} workgroup"
  policy      = data.aws_iam_policy_document.analyst.json
}

resource "aws_iam_user_policy_attachment" "analyst" {
  user       = aws_iam_user.analyst.name
  policy_arn = aws_iam_policy.analyst.arn
}

############################################
# Data-lake admin (e.g. DBeaver with write access): full rights on this project's data
############################################
# Create, alter and drop databases, tables and views in the sde_* (and ci_*) Glue databases.
# Any Athena workgroup, and read/write/delete on the lake bucket's objects. No IAM, billing,
# bucket configuration or other services, so a leaked key cannot take over the account.
# New databases must follow the sde_* naming convention. No access key in state; create one with:
#   aws iam create-access-key --user-name sde-demo-data-admin

resource "aws_iam_user" "data_admin" {
  name = "${var.name_prefix}-data-admin"

  # The console stores access-key descriptions as user tags (key = access key id); keep them.
  lifecycle {
    ignore_changes = [tags]
  }
}

data "aws_iam_policy_document" "data_admin" {
  statement {
    sid       = "AthenaFull"
    actions   = ["athena:*"]
    resources = ["*"]
  }
  statement {
    sid     = "GlueProjectCatalogFull"
    actions = ["glue:*"]
    resources = [
      local.catalog_arn,
      "${local.db_arn}/default",
      "${local.db_arn}/sde_*",
      "${local.db_arn}/ci_*",
      "${local.table_arn}/sde_*/*",
      "${local.table_arn}/ci_*/*",
      "arn:${local.partition}:glue:${var.region}:${local.account_id}:userDefinedFunction/sde_*/*",
      "arn:${local.partition}:glue:${var.region}:${local.account_id}:userDefinedFunction/ci_*/*",
    ]
  }
  statement {
    sid       = "LakeBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads", "s3:ListBucketVersions"]
    resources = [aws_s3_bucket.lake.arn]
  }
  statement {
    sid = "LakeObjects"
    actions = [
      "s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion",
      "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts",
    ]
    resources = ["${aws_s3_bucket.lake.arn}/*"]
  }
}

resource "aws_iam_user_policy" "data_admin" {
  name   = "lake-admin"
  user   = aws_iam_user.data_admin.name
  policy = data.aws_iam_policy_document.data_admin.json
}
