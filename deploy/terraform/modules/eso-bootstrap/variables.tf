variable "name_prefix" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "pvs_namespace" {
  type    = string
  default = "pvs-prod"
}

variable "eso_namespace" {
  type    = string
  default = "external-secrets"
}

variable "eso_service_account_name" {
  type    = string
  default = "external-secrets-sa"
}

variable "eso_chart_version" {
  description = "Pinned External Secrets Operator Helm chart version."
  type        = string
  default     = "0.12.1"
}

variable "eso_irsa_role_arn" {
  description = "IRSA Role ARN granted SecretsManager read permissions."
  type        = string
}

variable "runtime_secret_name" {
  description = "AWS Secrets Manager secret name synced into Kubernetes."
  type        = string
}

variable "k8s_target_secret_name" {
  description = "Target Kubernetes Secret name referenced by Helm `secrets.existingSecret`."
  type        = string
  default     = "pvs-eks-runtime-secrets"
}

variable "install_eso_helm_release" {
  description = "Install the External Secrets Operator Helm chart into the cluster."
  type        = bool
  default     = true
}

variable "create_gvisor_runtime_class" {
  description = "Create the gVisor RuntimeClass targeting the tainted sandbox node group."
  type        = bool
  default     = true
}
