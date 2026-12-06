############################################
# Ask the data: the showcase chat over the semantic layer (chat/)
############################################
# Public Function URL -> Lambda -> Claude on Bedrock (EU inference profile) picks governed metrics
# -> MetricFlow compiles the SQL -> Athena runs it in the sde-demo-chat workgroup, gold only.
# Off by default (chat_enabled): build the package first with scripts/build_chat.py.
#
# Cost guardrails: a daily cap on questions for the site and per visitor (DynamoDB counters),
# reserved concurrency 2, a small max_tokens, and a 100 MB scan cap on the chat's workgroup.

locals {
  chat          = var.chat_enabled ? 1 : 0
  chat_name     = "${var.name_prefix}-chat"
  chat_workgrp  = "arn:${local.partition}:athena:${var.region}:${local.account_id}:workgroup/${local.chat_name}"
  chat_fm_id    = trimprefix(trimprefix(var.chat_model_id, "eu."), "global.")
  chat_pkg_hash = fileexists(var.chat_package) ? filebase64sha256(var.chat_package) : null
}

# Salt for the visitor hash in the quota table (chat/quota.py), so a hash can't be matched to an IP.
resource "random_password" "chat_salt" {
  count   = local.chat
  length  = 32
  special = false
}

resource "aws_dynamodb_table" "chat_quota" {
  count        = local.chat
  name         = "${local.chat_name}-quota"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

resource "aws_cloudwatch_log_group" "chat" {
  count             = local.chat
  name              = "/aws/lambda/${local.chat_name}"
  retention_in_days = 7 # metadata only: status, chosen metrics, tokens, timings; never the question
}

data "aws_iam_policy_document" "chat_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "chat" {
  count              = local.chat
  name               = local.chat_name
  assume_role_policy = data.aws_iam_policy_document.chat_trust.json
}

# Same gold-only reach as the Power BI reader (iam.tf), in its own workgroup, plus the one model.
data "aws_iam_policy_document" "chat" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:${local.partition}:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${local.chat_name}:*"]
  }
  # The EU inference profile, and the model behind it in EU regions only: the profile may route a
  # request to any EU region, never outside the EU.
  statement {
    sid       = "BedrockProfile"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:${local.partition}:bedrock:${var.region}:${local.account_id}:inference-profile/${var.chat_model_id}"]
  }
  statement {
    sid       = "BedrockModelViaProfile"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:${local.partition}:bedrock:eu-*::foundation-model/${local.chat_fm_id}"]
    condition {
      test     = "StringLike"
      variable = "bedrock:InferenceProfileArn"
      values   = ["arn:${local.partition}:bedrock:${var.region}:${local.account_id}:inference-profile/${var.chat_model_id}"]
    }
  }
  statement {
    sid       = "AthenaQueryInWorkgroup"
    actions   = ["athena:StartQueryExecution", "athena:StopQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:GetWorkGroup"]
    resources = [local.chat_workgrp]
  }
  statement {
    sid       = "GlueGoldReadOnly"
    actions   = ["glue:GetCatalog", "glue:GetDatabase", "glue:GetTable", "glue:GetPartition", "glue:GetPartitions"]
    resources = [local.catalog_arn, "${local.db_arn}/${var.gold_database}", "${local.table_arn}/${var.gold_database}/*"]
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
    resources = ["${local.results_arn}/${local.chat_name}/*"]
  }
  statement {
    sid       = "QuotaCounters"
    actions   = ["dynamodb:UpdateItem"]
    resources = ["arn:${local.partition}:dynamodb:${var.region}:${local.account_id}:table/${local.chat_name}-quota"]
  }
}

resource "aws_iam_role_policy" "chat" {
  count  = local.chat
  name   = "chat"
  role   = aws_iam_role.chat[0].id
  policy = data.aws_iam_policy_document.chat.json
}

resource "aws_lambda_function" "chat" {
  count                          = local.chat
  function_name                  = local.chat_name
  role                           = aws_iam_role.chat[0].arn
  runtime                        = "python3.12"
  architectures                  = ["arm64"]
  handler                        = "chat.handler.handler"
  filename                       = var.chat_package
  source_code_hash               = local.chat_pkg_hash
  memory_size                    = 1024 # more memory, more CPU: MetricFlow loads in under a second
  timeout                        = 30
  reserved_concurrent_executions = 2

  environment {
    variables = {
      MODEL_ID              = var.chat_model_id
      ATHENA_WORKGROUP      = local.chat_name
      GOLD_DATABASE         = var.gold_database
      QUOTA_TABLE           = aws_dynamodb_table.chat_quota[0].name
      QUESTIONS_PER_DAY     = tostring(var.chat_questions_per_day)
      QUESTIONS_PER_VISITOR = tostring(var.chat_questions_per_visitor)
      VISITOR_SALT          = random_password.chat_salt[0].result
    }
  }

  depends_on = [aws_cloudwatch_log_group.chat, aws_iam_role_policy.chat]

  lifecycle {
    precondition {
      condition     = local.chat_pkg_hash != null
      error_message = "No chat package at chat_package: run `uv run python scripts/build_chat.py` first."
    }
  }
}

# Public endpoint for the static showcase page. Only the showcase origins pass CORS; the caps above
# bound the cost of anything else that calls it.
resource "aws_lambda_function_url" "chat" {
  count              = local.chat
  function_name      = aws_lambda_function.chat[0].function_name
  authorization_type = "NONE"

  cors {
    allow_origins = var.chat_allowed_origins
    allow_methods = ["POST"]
    allow_headers = ["content-type"]
    max_age       = 86400
  }
}

# A public (NONE) Function URL needs both permissions since October 2025.
resource "aws_lambda_permission" "chat_url" {
  count                  = local.chat
  statement_id           = "public-function-url"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.chat[0].function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "chat_invoke" {
  count                    = local.chat
  statement_id             = "public-function-url-invoke"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.chat[0].function_name
  principal                = "*"
  invoked_via_function_url = true
}
