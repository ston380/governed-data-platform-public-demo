############################################
# GitHub Actions runner in eu-west-1 (CodeBuild-hosted)
############################################
# The jobs that handle row data (pipeline.yml, and the dbt-build job in ci.yml) run here instead
# of on GitHub-hosted runners, whose region we don't choose. A job asks for it with:
#   runs-on: codebuild-sde-demo-gha-runner-${{ github.run_id }}-${{ github.run_attempt }}
# CodeBuild starts one short-lived build per queued job and bills per minute, so there is no idle
# cost. The job still logs in to AWS with GitHub OIDC (the pipeline role). The CodeBuild role
# below can only write the build log and use the GitHub connection.
#
# Two steps (the GitHub connection needs a one-time approval in the console):
#   1. terraform apply. This creates the connection in PENDING state.
#   2. Console: Developer Tools → Settings → Connections → sde-demo-github → Update pending
#      connection. Install the "AWS Connector for GitHub" app on this repo only.
#   3. Set github_connection_ready = true in terraform.tfvars, then terraform apply again. This
#      registers the webhook.

locals {
  runner_project = "${var.name_prefix}-gha-runner"
}

resource "aws_codeconnections_connection" "github" {
  name          = "${var.name_prefix}-github"
  provider_type = "GitHub"
}

resource "aws_cloudwatch_log_group" "runner" {
  name              = "/aws/codebuild/${local.runner_project}"
  retention_in_days = 14
}

data "aws_iam_policy_document" "codebuild_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "runner" {
  name               = "${var.name_prefix}-gha-runner"
  assume_role_policy = data.aws_iam_policy_document.codebuild_trust.json
}

data "aws_iam_policy_document" "runner" {
  statement {
    sid       = "BuildLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.runner.arn}:*"]
  }
  statement {
    sid       = "GitHubConnection"
    actions   = ["codeconnections:GetConnectionToken", "codeconnections:GetConnection", "codeconnections:UseConnection"]
    resources = [aws_codeconnections_connection.github.arn]
  }
}

resource "aws_iam_role_policy" "runner" {
  name   = "runner"
  role   = aws_iam_role.runner.id
  policy = data.aws_iam_policy_document.runner.json
}

resource "aws_codebuild_project" "runner" {
  name                   = local.runner_project
  description            = "Self-hosted GitHub Actions runner in ${var.region} for the jobs that handle row data"
  service_role           = aws_iam_role.runner.arn
  build_timeout          = 60
  concurrent_build_limit = 2 # caps cost if jobs pile up

  source {
    type     = "GITHUB"
    location = "https://github.com/${var.github_repo}.git"
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type         = "LINUX_CONTAINER"
    compute_type = "BUILD_GENERAL1_SMALL" # 2 vCPU, 3 GB
    image        = "aws/codebuild/amazonlinux-x86_64-standard:5.0"
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.runner.name
    }
  }

  depends_on = [aws_iam_role_policy.runner]
}

resource "aws_codebuild_source_credential" "github" {
  count       = var.github_connection_ready ? 1 : 0
  auth_type   = "CODECONNECTIONS"
  server_type = "GITHUB"
  token       = aws_codeconnections_connection.github.arn
}

# Only jobs started by the repo owner reach the runner. If the repo is public, a fork PR could
# otherwise ask for this runner in its own copy of a workflow file. (It's private since 2026-11-30.)
resource "aws_codebuild_webhook" "runner" {
  count        = var.github_connection_ready ? 1 : 0
  project_name = aws_codebuild_project.runner.name
  build_type   = "BUILD"

  filter_group {
    filter {
      type    = "EVENT"
      pattern = "WORKFLOW_JOB_QUEUED"
    }
    filter {
      type    = "ACTOR_ACCOUNT_ID"
      pattern = "^${var.github_owner_id}$"
    }
  }

  depends_on = [aws_codebuild_source_credential.github]
}
