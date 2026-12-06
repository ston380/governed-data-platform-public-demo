variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "eu-west-1"
}

variable "name_prefix" {
  description = "Prefix for resource names."
  type        = string
  default     = "sde-demo"
}

variable "github_owner_id" {
  description = "Numeric GitHub id of the account allowed to start jobs on the CodeBuild runner (gh api users/<login> --jq .id)."
  type        = string
}

variable "github_connection_ready" {
  description = "Set to true once the CodeConnections GitHub connection is approved in the console (see codebuild.tf)."
  type        = bool
  default     = false
}

variable "github_repo" {
  description = "GitHub repo allowed to assume the pipeline role, as owner/name."
  type        = string
}

variable "github_oidc_sub_prefix" {
  description = <<-EOT
    OIDC subject prefix that the pipeline role trusts. Leave empty to use "repo:<github_repo>".
    Repos on GitHub's immutable subject format send "repo:<owner>@<owner_id>/<repo>@<repo_id>". Get it with:
      gh api repos/<owner>/<repo>/actions/oidc/customization/sub --jq .sub_claim_prefix
  EOT
  type        = string
  default     = ""
}

variable "create_github_oidc_provider" {
  description = "Set false if the account already has the token.actions.githubusercontent.com OIDC provider."
  type        = bool
  default     = true
}

variable "bronze_database" {
  type    = string
  default = "sde_bronze"
}

variable "silver_database" {
  type    = string
  default = "sde_silver"
}

variable "gold_database" {
  type    = string
  default = "sde_gold"
}

variable "governance_database" {
  description = "Privacy bookkeeping (the customer erasure list). Pipeline role and data admin only."
  type        = string
  default     = "sde_governance"
}

variable "sandbox_database" {
  description = "Scratch database where the analyst user may create and drop its own objects."
  type        = string
  default     = "sde_sandbox"
}

variable "athena_workgroup" {
  type    = string
  default = "sde-demo"
}

variable "athena_bytes_scanned_cutoff" {
  description = "Per-query scan limit in bytes (cost guardrail). Default is 1 GiB."
  type        = number
  default     = 1073741824
}

variable "temp_object_expiry_days" {
  description = "Days before Athena query results and dlt staging files are deleted."
  type        = number
  default     = 7
}

variable "monthly_budget_usd" {
  description = "Account-wide monthly AWS budget for the alert."
  type        = string
  default     = "5"
}

variable "budget_alert_email" {
  description = "Email that receives budget alerts. Leave empty to skip creating the budget. Set it in terraform.tfvars (git-ignored)."
  type        = string
  default     = ""
}

# Ask the data (chat.tf)
variable "chat_enabled" {
  description = "Deploy the showcase chat. Build its package first: uv run python scripts/build_chat.py"
  type        = bool
  default     = false
}

variable "chat_package" {
  description = "Lambda zip built by scripts/build_chat.py."
  type        = string
  default     = "../../chat/dist/chat.zip"
}

variable "chat_allowed_origins" {
  description = "Origins allowed to call the chat from a browser (CORS), e.g. the showcase site. Set in terraform.tfvars."
  type        = list(string)
  default     = []
}

variable "chat_model_id" {
  description = "Bedrock inference profile for the chat. EU profiles keep processing in EU regions."
  type        = string
  default     = "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
}

variable "chat_questions_per_day" {
  description = "Questions the chat answers per day for the whole site (cost cap, about $0.004 each)."
  type        = number
  default     = 30
}

variable "chat_questions_per_visitor" {
  description = "Questions one visitor (hashed IP) may ask per day."
  type        = number
  default     = 10
}

variable "chat_bytes_scanned_cutoff" {
  description = "Per-query scan limit of the chat's Athena workgroup, in bytes (100 MB)."
  type        = number
  default     = 104857600
}
