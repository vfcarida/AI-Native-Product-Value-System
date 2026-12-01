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
  description = "EKS cluster/node security group IDs permitted to connect on TCP 5432."
  type        = list(string)
}

variable "kms_key_arn" {
  description = "KMS key ARN for Aurora storage and managed master secret encryption."
  type        = string
}

variable "database_name" {
  type    = string
  default = "pvs_prod"
}

variable "master_username" {
  type    = string
  default = "pvs_admin"
}

variable "engine_version" {
  description = "Aurora PostgreSQL 16 version supporting pgvector and RLS."
  type        = string
  default     = "16.4"
}

variable "min_acu" {
  description = "Minimum Aurora Serverless v2 ACUs."
  type        = number
  default     = 1.0
}

variable "max_acu" {
  description = "Maximum Aurora Serverless v2 ACUs."
  type        = number
  default     = 16.0
}

variable "instance_count" {
  description = "Number of Aurora instances (2+ recommended for Multi-AZ HA failover)."
  type        = number
  default     = 2
}

variable "backup_retention_days" {
  type    = number
  default = 30
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "tags" {
  type    = map(string)
  default = {}
}
