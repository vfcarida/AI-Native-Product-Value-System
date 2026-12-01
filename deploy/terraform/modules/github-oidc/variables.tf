variable "name_prefix" {
  description = "Resource naming prefix (e.g. pvs-prod)."
  type        = string
}

variable "github_org" {
  description = "GitHub organization or owner hosting the repository."
  type        = string
}

variable "github_repo" {
  description = "GitHub repository name authorized to assume OIDC roles."
  type        = string
}

variable "github_plan_environment" {
  description = "GitHub Environment name allowed to run read-only terraform plan."
  type        = string
  default     = "eks-production-plan"
}

variable "github_apply_environment" {
  description = "Protected GitHub Environment (with Required Reviewers) allowed to assume the apply role."
  type        = string
  default     = "eks-production"
}

variable "create_oidc_provider" {
  description = "Create the GitHub Actions IAM OIDC identity provider in this AWS account (set false if already present)."
  type        = bool
  default     = true
}

variable "existing_oidc_provider_arn" {
  description = "Existing GitHub Actions IAM OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = ""
}

variable "tf_state_bucket_arn" {
  description = "ARN of the S3 bucket storing Terraform remote state."
  type        = string
}

variable "tf_state_lock_table_arn" {
  description = "ARN of the DynamoDB table storing Terraform state locks."
  type        = string
}

variable "tf_state_kms_key_arn" {
  description = "Optional KMS Key ARN encrypting the Terraform remote state bucket and DynamoDB table."
  type        = string
  default     = ""
}

variable "permissions_boundary_arn" {
  description = "Optional IAM Permissions Boundary ARN enforcing corporate guardrails on the apply role."
  type        = string
  default     = ""
}

variable "apply_managed_policy_arns" {
  description = "List of IAM managed policy ARNs attached to the environment-locked apply role (replace with scoped custom policies in regulated accounts)."
  type        = list(string)
  default     = ["arn:aws:iam::aws:policy/PowerUserAccess"]
}

variable "allow_apply_iam_management" {
  description = "Grant scoped IAM management required to create EKS cluster, node, and IRSA roles."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags applied to created IAM resources."
  type        = map(string)
  default     = {}
}
