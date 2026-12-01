output "observability_namespace" {
  description = "Kubernetes namespace hosting the observability stack."
  value       = kubernetes_namespace_v1.observability.metadata[0].name
}

output "otel_collector_grpc_endpoint" {
  description = "In-cluster OTLP gRPC endpoint for PVS API and Worker pods."
  value       = "http://otel-collector.${var.observability_namespace}.svc.cluster.local:4317"
}

output "otel_collector_http_endpoint" {
  description = "In-cluster OTLP HTTP endpoint for PVS services."
  value       = "http://otel-collector.${var.observability_namespace}.svc.cluster.local:4318"
}

output "prometheus_service_url" {
  description = "In-cluster Prometheus query service URL."
  value       = "http://kube-prometheus-stack-prometheus.${var.observability_namespace}.svc.cluster.local:9090"
}

output "grafana_service_name" {
  description = "Grafana Kubernetes Service name for port-forward or internal ALB."
  value       = "kube-prometheus-stack-grafana"
}

output "grafana_admin_secret_arn" {
  description = "AWS Secrets Manager ARN storing the KMS-encrypted Grafana admin credentials."
  value       = aws_secretsmanager_secret.grafana_admin.arn
}

output "tempo_otlp_endpoint" {
  description = "In-cluster Grafana Tempo OTLP gRPC endpoint (empty when Tempo is disabled)."
  value       = var.enable_tempo ? "tempo.${var.observability_namespace}.svc.cluster.local:4317" : ""
}
