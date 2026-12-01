variable "environment" {
  description = "Deployment environment label (e.g. prod, staging)."
  type        = string
  default     = "prod"
}

variable "aws_region" {
  description = "Primary AWS region."
  type        = string
  default     = "us-east-1"
}

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
  default     = "pvs-prod"
}

variable "cluster_name" {
  description = "EKS cluster name."
  type        = string
  default     = "pvs-prod-eks"
}

variable "kubernetes_version" {
  type    = string
  default = "1.31"
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
}

variable "az_count" {
  type    = number
  default = 3
}

variable "single_nat_gateway" {
  type    = bool
  default = false
}

variable "eks_endpoint_public_access" {
  description = "Set false in hardened private clusters accessed via VPN / AWS Direct Connect."
  type        = bool
  default     = false
}

variable "eks_endpoint_public_access_cidrs" {
  type    = list(string)
  default = []
}

variable "pvs_namespace" {
  type    = string
  default = "pvs-prod"
}

variable "pvs_service_account_name" {
  type    = string
  default = "pvs-product-value-system"
}

variable "pvs_domain" {
  description = "Internal DNS hostname for the PVS portal & Control Plane API."
  type        = string
  default     = "pvs-platform.internal.example.com"
}

variable "acm_certificate_arn" {
  description = "ACM TLS certificate ARN attached to the internal ALB Ingress."
  type        = string
  default     = ""
}

variable "backstage_origin" {
  description = "Optional Backstage origin allowed in runtime CSP frame-ancestors."
  type        = string
  default     = "https://backstage.internal.example.com"
}

variable "oidc_issuer" {
  description = "Corporate Entra ID or Okta OIDC issuer URL."
  type        = string
  default     = "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000000/v2.0"
}

variable "oidc_jwks_url" {
  description = "Corporate OIDC JWKS discovery endpoint."
  type        = string
  default     = "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000000/discovery/v2.0/keys"
}

variable "oidc_client_id" {
  type    = string
  default = "pvs-web-portal-client"
}

variable "bedrock_default_model" {
  type    = string
  default = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "bedrock_allowed_model_arns" {
  type = list(string)
  default = [
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-*",
    "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-*",
  ]
}

variable "aurora_min_acu" {
  type    = number
  default = 1.0
}

variable "aurora_max_acu" {
  type    = number
  default = 16.0
}

variable "aurora_deletion_protection" {
  type    = bool
  default = true
}

variable "redis_node_type" {
  type    = string
  default = "cache.r7g.large"
}

variable "install_eso_helm_release" {
  type    = bool
  default = true
}

variable "install_observability_stack" {
  description = "Deploy OpenTelemetry Collector, kube-prometheus-stack (Prometheus + Grafana + Alertmanager), and Tempo in EKS."
  type        = bool
  default     = true
}

variable "observability_namespace" {
  description = "Dedicated namespace for OpenTelemetry Collector, Prometheus, Grafana, and Tempo."
  type        = string
  default     = "observability"
}

variable "enable_tempo" {
  description = "Deploy Grafana Tempo for OTLP distributed tracing correlation in Grafana."
  type        = bool
  default     = true
}

variable "prometheus_retention" {
  description = "Prometheus TSDB retention window."
  type        = string
  default     = "15d"
}

variable "grafana_domain" {
  description = "Optional internal DNS hostname for Grafana ALB Ingress (empty keeps Grafana ClusterIP-only)."
  type        = string
  default     = ""
}

variable "tags" {
  type    = map(string)
  default = {}
}
