# Interface Contract IC1 outputs for CI/CD automation, smoke tests, and runbooks.

# VPC
output "vpc_id" {
  description = "ID of the dedicated 3-tier VPC."
  value       = aws_vpc.main.id
}

output "public_subnet_ids" {
  description = "IDs of the public subnets hosting ALB and NAT Gateways."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "IDs of the private subnets hosting ECS Fargate tasks."
  value       = aws_subnet.private[*].id
}

output "isolated_subnet_ids" {
  description = "IDs of the isolated subnets hosting RDS PostgreSQL and ElastiCache Redis."
  value       = aws_subnet.isolated[*].id
}

output "ecs_tasks_security_group_id" {
  description = "Security group ID attached to ECS tasks and one-off migration runs."
  value       = aws_security_group.ecs_tasks.id
}

# ECS Fargate & ECR & ALB
output "ecs_cluster_name" {
  description = "Name of the ECS Fargate cluster."
  value       = aws_ecs_cluster.main.name
}

output "ecs_cluster_arn" {
  description = "ARN of the ECS Fargate cluster."
  value       = aws_ecs_cluster.main.arn
}

output "ecs_service_name" {
  description = "Name of the primary Control Plane API ECS service."
  value       = aws_ecs_service.main.name
}

output "task_definition_arn" {
  description = "ARN of the registered Control Plane API ECS task definition."
  value       = aws_ecs_task_definition.app.arn
}

output "migration_task_definition_arn" {
  description = "ARN of the one-shot Alembic migration ECS task definition."
  value       = aws_ecs_task_definition.migrations.arn
}

output "ecr_repository_url" {
  description = "URI of the encrypted Amazon ECR repository."
  value       = aws_ecr_repository.main.repository_url
}

output "load_balancer_dns" {
  description = "DNS hostname of the Application Load Balancer."
  value       = aws_lb.main.dns_name
}

output "load_balancer_arn" {
  description = "ARN of the Application Load Balancer."
  value       = aws_lb.main.arn
}

# RDS PostgreSQL
output "rds_identifier" {
  description = "RDS DB instance identifier used by backup and restore runbooks."
  value       = aws_db_instance.main.identifier
}

output "rds_endpoint" {
  description = "RDS PostgreSQL endpoint (host:port)."
  value       = aws_db_instance.main.endpoint
}

output "rds_address" {
  description = "RDS PostgreSQL hostname without port."
  value       = aws_db_instance.main.address
}

output "rds_port" {
  description = "RDS PostgreSQL TCP port."
  value       = aws_db_instance.main.port
}

output "rds_database_name" {
  description = "Initial PostgreSQL database name."
  value       = aws_db_instance.main.db_name
}

output "rds_master_user_secret_arn" {
  description = "ARN of the AWS-managed Secrets Manager secret containing RDS master credentials."
  value       = try(aws_db_instance.main.master_user_secret[0].secret_arn, "")
}

# ElastiCache Redis
output "redis_endpoint" {
  description = "Primary TLS endpoint address of the ElastiCache Redis replication group."
  value       = aws_elasticache_replication_group.main.primary_endpoint_address
}

output "redis_reader_endpoint" {
  description = "Reader endpoint address of the ElastiCache Redis replication group."
  value       = aws_elasticache_replication_group.main.reader_endpoint_address
}

output "redis_port" {
  description = "ElastiCache Redis TCP port."
  value       = aws_elasticache_replication_group.main.port
}

output "redis_auth_token_secret_arn" {
  description = "ARN of the Secrets Manager secret holding the generated Redis AUTH token."
  value       = aws_secretsmanager_secret.redis_auth_token.arn
}

# S3 Buckets
output "s3_bucket_logs" {
  description = "S3 bucket name storing ALB and S3 server access logs."
  value       = aws_s3_bucket.logs.id
}

output "s3_bucket_datasets" {
  description = "S3 bucket name storing golden datasets, baselines, and operational artifacts."
  value       = aws_s3_bucket.datasets.id
}

output "s3_bucket_audit" {
  description = "S3 bucket name storing signed compliance audit archives (Glacier lifecycle)."
  value       = aws_s3_bucket.audit.id
}

# Secrets & Observability & CI/CD
output "app_secret_arns" {
  description = "Map of runtime secret names to AWS Secrets Manager ARNs (populate values out-of-band)."
  value       = { for k, s in aws_secretsmanager_secret.app : k => s.arn }
}

output "sns_alerts_topic_arn" {
  description = "ARN of the encrypted SNS topic receiving CloudWatch and AWS Budgets alerts."
  value       = aws_sns_topic.alerts.arn
}

output "cloudwatch_dashboard_name" {
  description = "Name of the provisioned CloudWatch overview dashboard."
  value       = aws_cloudwatch_dashboard.main.dashboard_name
}

output "cloudwatch_log_group_ecs" {
  description = "CloudWatch Logs group name capturing ECS API and migration container logs."
  value       = aws_cloudwatch_log_group.ecs.name
}

output "github_oidc_deploy_role_arn" {
  description = "ARN of the optional GitHub Actions OIDC deployment role (empty if github_repository is unset)."
  value       = try(aws_iam_role.github_oidc_deploy[0].arn, "")
}
