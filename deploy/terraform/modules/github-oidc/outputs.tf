output "oidc_provider_arn" {
  description = "GitHub Actions IAM OIDC identity provider ARN."
  value       = local.oidc_provider_arn
}

output "plan_role_arn" {
  description = "Read-only AWS IAM role ARN for Terraform Plan (set as GitHub variable AWS_TERRAFORM_PLAN_ROLE_ARN)."
  value       = aws_iam_role.terraform_plan.arn
}

output "apply_role_arn" {
  description = "Environment-locked AWS IAM role ARN for Terraform Apply (set as GitHub variable AWS_TERRAFORM_APPLY_ROLE_ARN)."
  value       = aws_iam_role.terraform_apply.arn
}
