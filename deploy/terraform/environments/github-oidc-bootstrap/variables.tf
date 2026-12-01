variable "aws_region" {
  description = "Primary AWS region hosting Terraform state and OIDC IAM roles."
  type        = string
  default     = "us-east-1"
}

variable "name_prefix" {
  description = "Naming prefix for state bucket, DynamoDB table, and OIDC IAM roles."
  type        = string
  default     = "pvs-prod"
}

variable "github_org" {
  description = "GitHub organization or username owning the repository."
  type        = string
  default     = "vfcarida"
}

variable "github_repo" {
  description = "GitHub repository name."
  type        = string
  default     = "AI-Native-Product-Value-System"
}

variable "github_plan_environment" {
  description = "GitHub Environment used by read-only terraform plan."
  type        = string
  default     = "eks-production-plan"
}

variable "github_apply_environment" {
  description = "Protected GitHub Environment (with Required Reviewers) used by terraform apply."
  type        = string
  default     = "eks-production"
}

variable "create_oidc_provider" {
  description = "Create the GitHub Actions OIDC identity provider (set false if already created in this AWS account)."
  type        = bool
  default     = true
}

variable "existing_oidc_provider_arn" {
  description = "Existing GitHub Actions OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = ""
}

variable "permissions_boundary_arn" {
  description = "Optional IAM Permissions Boundary ARN attached to both OIDC roles."
  type        = string
  default     = ""
}

variable "tags" {
  type    = map(string)
  default = {}
}
