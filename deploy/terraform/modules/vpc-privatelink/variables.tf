variable "name_prefix" {
  description = "Resource naming prefix (e.g. pvs-prod)."
  type        = string
}

variable "aws_region" {
  description = "AWS region for VPC Interface Endpoints (e.g. us-east-1)."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block for the private platform VPC."
  type        = string
  default     = "10.42.0.0/16"
}

variable "az_count" {
  description = "Number of Availability Zones (2 or 3 recommended for Multi-AZ HA)."
  type        = number
  default     = 3

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count must be 2 or 3 for High Availability."
  }
}

variable "cluster_name" {
  description = "EKS cluster name used to tag subnets for AWS Load Balancer Controller discovery."
  type        = string
}

variable "single_nat_gateway" {
  description = "Use a single NAT Gateway (cost savings for non-prod; set false for HA production)."
  type        = bool
  default     = false
}

variable "enable_flow_logs" {
  description = "Enable VPC Flow Logs to CloudWatch for network forensics and SOC2 compliance."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Common tags applied to all resources."
  type        = map(string)
  default     = {}
}
