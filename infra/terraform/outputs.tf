output "region" {
  value = var.region
}

output "lake_bucket" {
  description = "Export as SDE_LAKE_BUCKET"
  value       = aws_s3_bucket.lake.bucket
}

output "athena_workgroup" {
  description = "Pipeline workgroup: export as SDE_ATHENA_WORKGROUP"
  value       = aws_athena_workgroup.sde["pipeline"].name
}

output "athena_workgroups" {
  description = "Workgroup per identity; each has its own result prefix athena-results/<workgroup>/"
  value       = { for k, wg in aws_athena_workgroup.sde : k => wg.name }
}

output "glue_databases" {
  value = sort([for db in aws_glue_catalog_database.layer : db.name])
}

output "pipeline_role_arn" {
  description = "Set as GitHub repo variable AWS_ROLE_ARN"
  value       = aws_iam_role.pipeline.arn
}

output "powerbi_user" {
  description = "IAM user for the Power BI Athena ODBC DSN (create its access key manually)"
  value       = aws_iam_user.powerbi.name
}

output "analyst_user" {
  description = "IAM user for SQL clients such as DBeaver: read-only on all sde_* layers (create its access key manually)"
  value       = aws_iam_user.analyst.name
}

output "data_admin_user" {
  description = "IAM user with full rights on this project's Athena/Glue/S3 data (create its access key manually)"
  value       = aws_iam_user.data_admin.name
}

output "chat_url" {
  description = "Function URL of the showcase chat: set as chat_url in showcase/config.json"
  value       = var.chat_enabled ? aws_lambda_function_url.chat[0].function_url : null
}
