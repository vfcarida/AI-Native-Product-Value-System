variable "name_prefix" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "oidc_provider_arn" {
  description = "EKS OIDC Provider ARN."
  type        = string
}

variable "oidc_issuer_url" {
  description = "EKS OIDC Issuer URL (https://oidc.eks.<region>.amazonaws.com/id/...)."
  type        = string
}

variable "pvs_namespace" {
  type    = string
  default = "pvs-prod"
}

variable "pvs_service_account_name" {
  type    = string
  default = "pvs-product-value-system"
}

variable "eso_namespace" {
  type    = string
  default = "external-secrets"
}

variable "eso_service_account_name" {
  type    = string
  default = "external-secrets-sa"
}

variable "bedrock_allowed_model_arns" {
  description = "Approved AWS Bedrock foundation model or inference profile ARNs."
  type        = list(string)
  default = [
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-*",
    "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-*",
  ]
}

variable "runtime_secret_arns" {
  description = "AWS Secrets Manager ARNs readable by the External Secrets Operator IRSA role."
  type        = list(string)
}

variable "kms_key_arn" {
  description = "KMS Key ARN used to encrypt runtime secrets."
  type        = string
}

variable "tags" {
  type    = map(string)
  default = {}
}
