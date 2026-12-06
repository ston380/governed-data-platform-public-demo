terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }

  # Partial config: values live in backend.hcl (created from infra/bootstrap output).
  #   terraform init -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "simple-data-env-demo"
      ManagedBy = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account_id  = data.aws_caller_identity.current.account_id
  partition   = data.aws_partition.current.partition
  lake_bucket = "${var.name_prefix}-lake-${local.account_id}"
  glue_dbs    = toset([var.bronze_database, "${var.bronze_database}_staging", var.silver_database, var.gold_database, var.sandbox_database, var.governance_database])
}
