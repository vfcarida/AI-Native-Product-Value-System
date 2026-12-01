variable "name_prefix" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "data_subnet_ids" {
  type = list(string)
}

variable "allowed_security_group_ids" {
  description = "EKS cluster/node security group IDs permitted to connect on TCP 6379."
  type        = list(string)
}

variable "kms_key_arn" {
  description = "KMS key ARN for Redis at-rest encryption and Secrets Manager auth token."
  type        = string
}

variable "engine_version" {
  type    = string
  default = "7.1"
}

variable "node_type" {
  type    = string
  default = "cache.r7g.large"
}

variable "num_cache_clusters" {
  description = "Number of Redis nodes (2+ required for automatic Multi-AZ failover)."
  type        = number
  default     = 2

  validation {
    condition     = var.num_cache_clusters >= 2
    error_message = "num_cache_clusters must be >= 2 for Multi-AZ automatic failover."
  }
}

variable "tags" {
  type    = map(string)
  default = {}
}
