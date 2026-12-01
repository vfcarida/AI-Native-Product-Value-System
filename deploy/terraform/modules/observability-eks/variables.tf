variable "name_prefix" {
  description = "Resource naming prefix (e.g. pvs-prod)."
  type        = string
}

variable "pvs_namespace" {
  description = "Application namespace permitted to send OTLP telemetry to OpenTelemetry Collector."
  type        = string
  default     = "pvs-prod"
}

variable "observability_namespace" {
  description = "Dedicated Kubernetes namespace hosting OpenTelemetry Collector, Prometheus, Alertmanager, Grafana, and Tempo."
  type        = string
  default     = "observability"
}

variable "kms_key_arn" {
  description = "Customer-managed KMS Key ARN encrypting Grafana admin credentials in AWS Secrets Manager."
  type        = string
}

variable "install_observability_stack" {
  description = "Set true to deploy kube-prometheus-stack, OpenTelemetry Collector, and Tempo via Helm."
  type        = bool
  default     = true
}

variable "enable_tempo" {
  description = "Deploy Grafana Tempo for OTLP distributed tracing correlation in Grafana."
  type        = bool
  default     = true
}

variable "enable_node_exporter" {
  description = "Enable host-level Prometheus node-exporter DaemonSet (requires privileged PSS in observability namespace)."
  type        = bool
  default     = false
}

variable "kube_prometheus_stack_chart_version" {
  description = "Pinned Helm chart version for prometheus-community/kube-prometheus-stack."
  type        = string
  default     = "65.1.1"
}

variable "otel_collector_chart_version" {
  description = "Pinned Helm chart version for open-telemetry/opentelemetry-collector."
  type        = string
  default     = "0.108.0"
}

variable "tempo_chart_version" {
  description = "Pinned Helm chart version for grafana/tempo."
  type        = string
  default     = "1.10.3"
}

variable "prometheus_retention" {
  description = "Prometheus TSDB local retention window."
  type        = string
  default     = "15d"
}

variable "prometheus_storage_size" {
  description = "PersistentVolumeClaim size for Prometheus TSDB."
  type        = string
  default     = "50Gi"
}

variable "storage_class_name" {
  description = "EKS StorageClass name backed by KMS-encrypted GP3 EBS volumes."
  type        = string
  default     = "gp3"
}

variable "otel_collector_replicas" {
  description = "Replica count for stateless OpenTelemetry Collector deployment."
  type        = number
  default     = 2
}

variable "grafana_domain" {
  description = "Optional internal DNS hostname for Grafana ALB Ingress (leave empty for ClusterIP / port-forward only)."
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "Optional ACM TLS certificate ARN for Grafana internal ALB Ingress."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Tags applied to AWS Secrets Manager resources."
  type        = map(string)
  default     = {}
}
