# Platform Namespace enforcing Kubernetes Restricted Pod Security Standard (UID 10001)
resource "kubernetes_namespace_v1" "pvs" {
  metadata {
    name = var.pvs_namespace
    labels = {
      "app.kubernetes.io/part-of"          = "product-value-system"
      "pod-security.kubernetes.io/enforce" = "restricted"
      "pod-security.kubernetes.io/audit"   = "restricted"
      "pod-security.kubernetes.io/warn"    = "restricted"
    }
  }
}

# Dedicated ServiceAccount inside pvs namespace referenced by SecretStore
resource "kubernetes_service_account_v1" "eso" {
  metadata {
    name      = var.eso_service_account_name
    namespace = kubernetes_namespace_v1.pvs.metadata[0].name
    annotations = {
      "eks.amazonaws.com/role-arn" = var.eso_irsa_role_arn
    }
  }
  automount_service_account_token = true
}

# Install External Secrets Operator via official pinned Helm chart
resource "helm_release" "external_secrets" {
  count            = var.install_eso_helm_release ? 1 : 0
  name             = "external-secrets"
  repository       = "https://charts.external-secrets.io"
  chart            = "external-secrets"
  version          = var.eso_chart_version
  namespace        = var.eso_namespace
  create_namespace = true
  atomic           = true
  wait             = true

  set {
    name  = "installCRDs"
    value = "true"
  }

  set {
    name  = "serviceAccount.name"
    value = var.eso_service_account_name
  }

  set {
    name  = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    value = var.eso_irsa_role_arn
  }
}

# gVisor RuntimeClass targeting the tainted EKS sandbox node group
resource "kubernetes_runtime_class_v1" "gvisor" {
  count = var.create_gvisor_runtime_class ? 1 : 0
  metadata {
    name = "gvisor"
  }
  handler = "runsc"

  scheduling {
    node_selector = {
      "pvs.io/node-role" = "sandbox"
    }
    toleration {
      key      = "pvs.io/sandbox"
      operator = "Equal"
      value    = "true"
      effect   = "NoSchedule"
    }
  }
}

locals {
  eso_manifests_yaml = <<-EOT
apiVersion: external-secrets.io/v1beta1
kind: SecretStore
metadata:
  name: aws-secretsmanager
  namespace: ${var.pvs_namespace}
spec:
  provider:
    aws:
      service: SecretsManager
      region: ${var.aws_region}
      auth:
        jwt:
          serviceAccountRef:
            name: ${var.eso_service_account_name}
---
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: ${var.k8s_target_secret_name}
  namespace: ${var.pvs_namespace}
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: aws-secretsmanager
    kind: SecretStore
  target:
    name: ${var.k8s_target_secret_name}
    creationPolicy: Owner
  dataFrom:
    - extract:
        key: ${var.runtime_secret_name}
EOT
}
