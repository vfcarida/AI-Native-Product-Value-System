output "pvs_namespace" {
  value = kubernetes_namespace_v1.pvs.metadata[0].name
}

output "k8s_target_secret_name" {
  value = var.k8s_target_secret_name
}

output "eso_manifests_yaml" {
  description = "Ready-to-apply SecretStore and ExternalSecret YAML (apply after ESO CRDs install)."
  value       = local.eso_manifests_yaml
}
