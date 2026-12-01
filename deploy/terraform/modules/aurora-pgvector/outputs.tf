output "cluster_endpoint" {
  description = "Primary Aurora PostgreSQL writer endpoint."
  value       = aws_rds_cluster.this.endpoint
}

output "reader_endpoint" {
  description = "Aurora PostgreSQL read-replica endpoint."
  value       = aws_rds_cluster.this.reader_endpoint
}

output "database_name" {
  value = aws_rds_cluster.this.database_name
}

output "port" {
  value = aws_rds_cluster.this.port
}

output "master_user_secret_arn" {
  description = "AWS Secrets Manager ARN managed natively by RDS for the cluster master credentials."
  value       = try(aws_rds_cluster.this.master_user_secret[0].secret_arn, "")
}

output "security_group_id" {
  value = aws_security_group.aurora.id
}
