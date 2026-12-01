output "vpc_id" {
  description = "VPC identifier."
  value       = aws_vpc.this.id
}

output "vpc_cidr" {
  description = "VPC CIDR block."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "Public subnet IDs across Availability Zones."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Private application subnet IDs for EKS control plane, nodes, and internal ALB."
  value       = aws_subnet.private[*].id
}

output "data_subnet_ids" {
  description = "Isolated data subnet IDs for Aurora PostgreSQL and ElastiCache Redis."
  value       = aws_subnet.data[*].id
}

output "bedrock_vpce_id" {
  description = "VPC Interface Endpoint ID for private AWS Bedrock runtime."
  value       = aws_vpc_endpoint.interface["bedrock_runtime"].id
}

output "bedrock_private_endpoint_url" {
  description = "Private DNS URL for AWS Bedrock runtime inside the VPC."
  value       = "https://bedrock-runtime.${var.aws_region}.amazonaws.com"
}
