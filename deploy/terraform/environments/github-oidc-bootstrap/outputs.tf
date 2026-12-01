output "tf_state_bucket_name" {
  description = "S3 bucket name for Terraform remote state (set as GitHub variable TF_STATE_BUCKET)."
  value       = aws_s3_bucket.tf_state.bucket
}

output "tf_state_lock_table_name" {
  description = "DynamoDB table name for Terraform state locking (set as GitHub variable TF_STATE_LOCK_TABLE)."
  value       = aws_dynamodb_table.tf_locks.name
}

output "plan_role_arn" {
  description = "Read-only AWS OIDC role ARN for terraform plan."
  value       = module.github_oidc.plan_role_arn
}

output "apply_role_arn" {
  description = "Environment-locked AWS OIDC role ARN for manual-approved terraform apply."
  value       = module.github_oidc.apply_role_arn
}

output "gh_cli_setup_commands" {
  description = "Run these GitHub CLI commands to configure OIDC variables for .github/workflows/terraform-eks-cd.yml."

  value = <<-EOT
gh variable set AWS_REGION --body "${var.aws_region}"
gh variable set TF_STATE_BUCKET --body "${aws_s3_bucket.tf_state.bucket}"
gh variable set TF_STATE_LOCK_TABLE --body "${aws_dynamodb_table.tf_locks.name}"
gh variable set AWS_TERRAFORM_PLAN_ROLE_ARN --body "${module.github_oidc.plan_role_arn}"
gh variable set AWS_TERRAFORM_APPLY_ROLE_ARN --body "${module.github_oidc.apply_role_arn}"
EOT
}
