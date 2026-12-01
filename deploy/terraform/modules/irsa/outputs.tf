output "bedrock_irsa_role_arn" {
  description = "IRSA Role ARN to annotate on the PVS Helm ServiceAccount."
  value       = aws_iam_role.bedrock.arn
}

output "eso_irsa_role_arn" {
  description = "IRSA Role ARN for External Secrets Operator ServiceAccount."
  value       = aws_iam_role.eso.arn
}

output "alb_controller_irsa_role_arn" {
  description = "IRSA Role ARN for AWS Load Balancer Controller."
  value       = aws_iam_role.alb_controller.arn
}
