output "cluster_name" {
  value = module.eks.cluster_name
}

output "cluster_endpoint" {
  value = module.eks.cluster_endpoint
}

output "vpc_id" {
  value = module.vpc_privatelink.vpc_id
}

output "bedrock_vpce_id" {
  value = module.vpc_privatelink.bedrock_vpce_id
}

output "bedrock_private_endpoint_url" {
  value = module.vpc_privatelink.bedrock_private_endpoint_url
}

output "aurora_writer_endpoint" {
  value = module.aurora_pgvector.cluster_endpoint
}

output "aurora_master_secret_arn" {
  value = module.aurora_pgvector.master_user_secret_arn
}

output "redis_primary_endpoint" {
  value = module.elasticache_redis.primary_endpoint_address
}

output "redis_auth_token_secret_arn" {
  value = module.elasticache_redis.auth_token_secret_arn
}

output "bedrock_irsa_role_arn" {
  value = module.irsa.bedrock_irsa_role_arn
}

output "eso_irsa_role_arn" {
  value = module.irsa.eso_irsa_role_arn
}

output "alb_controller_irsa_role_arn" {
  value = module.irsa.alb_controller_irsa_role_arn
}

output "runtime_secret_name" {
  value = aws_secretsmanager_secret.runtime.name
}

output "eso_manifests_yaml" {
  description = "Apply with: terraform output -raw eso_manifests_yaml | kubectl apply -f -"
  value       = module.eso_bootstrap.eso_manifests_yaml
}

output "otel_collector_grpc_endpoint" {
  description = "In-cluster OTLP gRPC endpoint consumed by PVS API & Worker pods."
  value       = module.observability_eks.otel_collector_grpc_endpoint
}

output "otel_collector_http_endpoint" {
  description = "In-cluster OTLP HTTP endpoint."
  value       = module.observability_eks.otel_collector_http_endpoint
}

output "prometheus_service_url" {
  description = "In-cluster Prometheus query endpoint."
  value       = module.observability_eks.prometheus_service_url
}

output "grafana_admin_secret_arn" {
  description = "AWS Secrets Manager ARN holding the KMS-encrypted Grafana admin credentials."
  value       = module.observability_eks.grafana_admin_secret_arn
}

output "tempo_otlp_endpoint" {
  description = "In-cluster Grafana Tempo OTLP endpoint."
  value       = module.observability_eks.tempo_otlp_endpoint
}

output "helm_override_values_yaml" {
  description = "Ready-to-use Helm override YAML layered on top of deploy/helm/product-value-system/values-eks-production.yaml."

  value = <<-EOT
serviceAccount:
  annotations:
    eks.amazonaws.com/role-arn: "${module.irsa.bedrock_irsa_role_arn}"

ingress:
  annotations:
    alb.ingress.kubernetes.io/certificate-arn: "${var.acm_certificate_arn}"
  hosts:
    - host: ${var.pvs_domain}
      paths:
        - path: /
          pathType: Prefix

config:
  otelExporterOtlpEndpoint: "${module.observability_eks.otel_collector_grpc_endpoint}"
  modelProvider: bedrock
  bedrock:
    enabled: true
    region: "${var.aws_region}"
    defaultModel: "${var.bedrock_default_model}"
    endpointUrl: "${module.vpc_privatelink.bedrock_private_endpoint_url}"
  jwtIssuer: "${var.oidc_issuer}"
  jwksUrl: "${var.oidc_jwks_url}"

secrets:
  existingSecret: "${module.eso_bootstrap.k8s_target_secret_name}"
  create: false

serviceMonitor:
  enabled: true

slo:
  enabled: true

grafanaDashboards:
  enabled: true

web:
  enabled: true
  allowDevLogin: "false"
  publicOrigin: "https://${var.pvs_domain}"
  frameAncestors: "'self' ${var.backstage_origin}"
  oidc:
    issuer: "${var.oidc_issuer}"
    clientId: "${var.oidc_client_id}"
    redirectUri: "https://${var.pvs_domain}/api/auth/callback"
EOT
}
