output "primary_endpoint_address" {
  description = "Primary ElastiCache Redis writer endpoint (TLS)."
  value       = aws_elasticache_replication_group.this.primary_endpoint_address
}

output "reader_endpoint_address" {
  description = "ElastiCache Redis reader endpoint (TLS)."
  value       = aws_elasticache_replication_group.this.reader_endpoint_address
}

output "port" {
  value = aws_elasticache_replication_group.this.port
}

output "auth_token_secret_arn" {
  description = "AWS Secrets Manager ARN containing the generated Redis AUTH token."
  value       = aws_secretsmanager_secret.redis_auth.arn
}

output "security_group_id" {
  value = aws_security_group.redis.id
}
