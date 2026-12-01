variable "cluster_name" {
  description = "Amazon EKS cluster name."
  type        = string
}

variable "kubernetes_version" {
  description = "EKS Kubernetes control plane version."
  type        = string
  default     = "1.31"
}

variable "vpc_id" {
  description = "Target VPC ID."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnet IDs for EKS cluster ENIs and managed node groups."
  type        = list(string)
}

variable "kms_key_arn" {
  description = "KMS Key ARN for envelope encryption of Kubernetes Secrets in etcd."
  type        = string
}

variable "endpoint_public_access" {
  description = "Allow public access to the EKS API server (set false for strict private VPN/bastion access)."
  type        = bool
  default     = false
}

variable "endpoint_public_access_cidrs" {
  description = "Allowed CIDRs when endpoint_public_access is enabled."
  type        = list(string)
  default     = []
}

variable "general_instance_types" {
  description = "EC2 instance types for the general platform workload node group (API, Worker, Web)."
  type        = list(string)
  default     = ["m6i.large", "m6a.large"]
}

variable "general_min_size" {
  type    = number
  default = 3
}

variable "general_desired_size" {
  type    = number
  default = 3
}

variable "general_max_size" {
  type    = number
  default = 10
}

variable "sandbox_instance_types" {
  description = "EC2 instance types for the isolated gVisor sandbox node group."
  type        = list(string)
  default     = ["c6i.xlarge", "c6a.xlarge"]
}

variable "sandbox_min_size" {
  type    = number
  default = 1
}

variable "sandbox_desired_size" {
  type    = number
  default = 2
}

variable "sandbox_max_size" {
  type    = number
  default = 8
}

variable "tags" {
  type    = map(string)
  default = {}
}
