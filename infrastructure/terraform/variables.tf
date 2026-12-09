variable "project_name" {
  description = "Short slug used to prefix all AWS resources."
  type        = string
  default     = "product-value-system"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,28}$", var.project_name))
    error_message = "project_name must be lowercase alphanumeric with hyphens (3-29 chars)."
  }
}

variable "environment" {
  description = "Deployment environment identifier (dev, staging, prod)."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "aws_region" {
  description = "Primary AWS region where resources are provisioned."
  type        = string
  default     = "us-east-1"
}

variable "cost_center" {
  description = "FinOps cost-center tag propagated to every taggable AWS resource."
  type        = string
  default     = "platform-engineering"
}

variable "owner_team" {
  description = "Owning SRE/platform team tag."
  type        = string
  default     = "ai-platform-sre"
}

# ---------------------------------------------------------------------------
# Networking (VPC)
# ---------------------------------------------------------------------------

variable "vpc_cidr" {
  description = "IPv4 CIDR block allocated to the dedicated VPC."
  type        = string
  default     = "10.0.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "availability_zones" {
  description = "List of at least two AWS Availability Zones for Multi-AZ resilience."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]

  validation {
    condition     = length(var.availability_zones) >= 2
    error_message = "Specify at least two Availability Zones for high availability."
  }
}

variable "single_nat_gateway" {
  description = "Use one shared NAT Gateway (lower cost for dev/staging). Keep false in prod."
  type        = bool
  default     = false
}

variable "enable_interface_endpoints" {
  description = "Provision PrivateLink endpoints for Bedrock Runtime, ECR, Logs, and Secrets Manager."
  type        = bool
  default     = false
}

variable "flow_log_retention_days" {
  description = "Retention period in days for encrypted VPC Flow Logs."
  type        = number
  default     = 90
}

# ---------------------------------------------------------------------------
# TLS & Ingress (ALB / ACM)
# ---------------------------------------------------------------------------

variable "certificate_arn" {
  description = "Existing ACM certificate ARN attached to the HTTPS listener (required if domain_name is empty)."
  type        = string
  default     = ""
}

variable "domain_name" {
  description = "Optional custom FQDN for issuing an ACM DNS-validated certificate."
  type        = string
  default     = ""
}

variable "route53_zone_id" {
  description = "Optional Route 53 hosted zone ID used for ACM validation and ALB alias record."
  type        = string
  default     = ""
}

variable "allowed_ingress_cidrs" {
  description = "IPv4 CIDR blocks permitted to reach the Application Load Balancer on TCP 80/443."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "alb_internal" {
  description = "Deploy ALB as internal-only (recommended for corporate VPN/PrivateLink ingress)."
  type        = bool
  default     = false
}

variable "enable_deletion_protection" {
  description = "Enable deletion protection on ALB and RDS PostgreSQL instances."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------------------
# Compute (ECS Fargate & ECR)
# ---------------------------------------------------------------------------

variable "container_image_tag" {
  description = "Initial immutable container image tag (e.g. git SHA or release tag) deployed to ECS."
  type        = string
  default     = "v4.10.0"

  validation {
    condition     = length(trimspace(var.container_image_tag)) > 0
    error_message = "container_image_tag must not be blank."
  }
}

variable "container_port" {
  description = "TCP port exposed by the FastAPI/Uvicorn container (matches Dockerfile EXPOSE 8000)."
  type        = number
  default     = 8000
}

variable "health_check_path" {
  description = "HTTP path probed by the ALB target group (real readiness probe returning 200/503)."
  type        = string
  default     = "/health/ready"
}

variable "liveness_check_path" {
  description = "HTTP path probed by the ECS container health check."
  type        = string
  default     = "/health/live"
}

variable "ecs_task_cpu" {
  description = "Fargate task CPU units (e.g. 512, 1024, 2048, 4096)."
  type        = number
  default     = 1024

  validation {
    condition     = contains([256, 512, 1024, 2048, 4096, 8192, 16384], var.ecs_task_cpu)
    error_message = "ecs_task_cpu must be a valid AWS Fargate CPU allocation."
  }
}

variable "ecs_task_memory" {
  description = "Fargate task memory in MiB (must match AWS Fargate CPU/memory matrix)."
  type        = number
  default     = 2048

  validation {
    condition     = var.ecs_task_memory >= 512 && var.ecs_task_memory <= 32768
    error_message = "ecs_task_memory must be between 512 and 32768 MiB."
  }
}

variable "ecs_desired_count" {
  description = "Initial desired number of ECS Fargate tasks."
  type        = number
  default     = 2
}

variable "ecs_min_count" {
  description = "Minimum ECS Fargate tasks maintained by Application Auto Scaling."
  type        = number
  default     = 2
}

variable "ecs_max_count" {
  description = "Maximum ECS Fargate tasks permitted by Application Auto Scaling."
  type        = number
  default     = 10
}

variable "ecs_cpu_target_percent" {
  description = "Target average CPU utilization (%) for ECS task auto-scaling."
  type        = number
  default     = 70
}

variable "ecs_memory_target_percent" {
  description = "Target average memory utilization (%) for ECS task auto-scaling."
  type        = number
  default     = 75
}

variable "ecs_alb_requests_per_target" {
  description = "Target ALB request count per ECS task for burst auto-scaling."
  type        = number
  default     = 1000
}

variable "enable_ecs_exec" {
  description = "Allow audited SSM Session Manager exec into running tasks (keep false unless debugging)."
  type        = bool
  default     = false
}

variable "ecr_image_tag_mutability" {
  description = "ECR tag mutability setting; IMMUTABLE enforces SHA/SemVer provenance."
  type        = string
  default     = "IMMUTABLE"

  validation {
    condition     = contains(["IMMUTABLE", "MUTABLE"], var.ecr_image_tag_mutability)
    error_message = "ecr_image_tag_mutability must be IMMUTABLE or MUTABLE."
  }
}

variable "model_provider" {
  description = "Default PVS_MODEL_PROVIDER setting (auto, bedrock, openai, anthropic, gemini, azure_openai, ollama, mock)."
  type        = string
  default     = "auto"
}

variable "bedrock_default_model" {
  description = "Default AWS Bedrock model identifier for runtime invocations."
  type        = string
  default     = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "log_level" {
  description = "Application structured log level."
  type        = string
  default     = "INFO"
}

# ---------------------------------------------------------------------------
# Database (RDS PostgreSQL)
# ---------------------------------------------------------------------------

variable "rds_engine_version" {
  description = "PostgreSQL engine version deployed on Amazon RDS."
  type        = string
  default     = "15.8"
}

variable "rds_instance_class" {
  description = "RDS DB instance class."
  type        = string
  default     = "db.t3.medium"
}

variable "rds_allocated_storage" {
  description = "Initial allocated gp3 storage in GiB."
  type        = number
  default     = 100
}

variable "rds_max_allocated_storage" {
  description = "Upper autoscaling ceiling for gp3 RDS storage in GiB."
  type        = number
  default     = 500
}

variable "rds_database_name" {
  description = "Initial PostgreSQL application database name."
  type        = string
  default     = "productvalue"
}

variable "rds_master_username" {
  description = "Master username for RDS PostgreSQL (password managed natively in Secrets Manager)."
  type        = string
  default     = "pvsadmin"
}

variable "rds_multi_az" {
  description = "Deploy RDS PostgreSQL synchronously across two Availability Zones."
  type        = bool
  default     = true
}

variable "rds_backup_retention_days" {
  description = "Number of days to retain automated backups and continuous PITR WAL logs (5-min RPO)."
  type        = number
  default     = 14

  validation {
    condition     = var.rds_backup_retention_days >= 1 && var.rds_backup_retention_days <= 35
    error_message = "rds_backup_retention_days must be between 1 and 35 days."
  }
}

variable "rds_backup_window" {
  description = "Preferred daily UTC automated backup window."
  type        = string
  default     = "02:00-03:00"
}

variable "rds_maintenance_window" {
  description = "Preferred weekly UTC maintenance window."
  type        = string
  default     = "sun:04:00-sun:05:00"
}

variable "rds_connection_alarm_threshold" {
  description = "CloudWatch alarm threshold for active PostgreSQL DatabaseConnections (~80% of max_connections)."
  type        = number
  default     = 320
}

# ---------------------------------------------------------------------------
# Cache (ElastiCache Redis)
# ---------------------------------------------------------------------------

variable "redis_engine_version" {
  description = "Redis engine version for Amazon ElastiCache."
  type        = string
  default     = "7.1"
}

variable "redis_node_type" {
  description = "ElastiCache Redis node class."
  type        = string
  default     = "cache.t3.medium"
}

variable "redis_num_cache_clusters" {
  description = "Total nodes in the Redis replication group (1 = single node; >=2 enables Multi-AZ failover)."
  type        = number
  default     = 2

  validation {
    condition     = var.redis_num_cache_clusters >= 1 && var.redis_num_cache_clusters <= 6
    error_message = "redis_num_cache_clusters must be between 1 and 6."
  }
}

variable "redis_snapshot_retention_days" {
  description = "Daily Redis snapshot retention in days."
  type        = number
  default     = 7
}

# ---------------------------------------------------------------------------
# Storage, Monitoring, Budgets & CI/CD OIDC
# ---------------------------------------------------------------------------

variable "kms_deletion_window_days" {
  description = "Waiting period before scheduled KMS key deletion (7-30 days)."
  type        = number
  default     = 30
}

variable "app_log_retention_days" {
  description = "CloudWatch Logs retention period in days for ECS container logs."
  type        = number
  default     = 30
}

variable "audit_cold_storage_days" {
  description = "Retention period in days for immutable compliance audit logs in Glacier/Deep Archive."
  type        = number
  default     = 2555
}

variable "alarm_email" {
  description = "Optional email endpoint subscribed to the SNS operations alert topic."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Monthly AWS Budgets alert threshold in USD (notifications sent at 80% and 100%)."
  type        = number
  default     = 600
}

variable "github_repository" {
  description = "Optional GitHub repo slug (org/repo) allowed to assume the OIDC deployment role."
  type        = string
  default     = ""
}

variable "github_oidc_provider_arn" {
  description = "Optional existing IAM OIDC provider ARN for token.actions.githubusercontent.com."
  type        = string
  default     = ""
}
