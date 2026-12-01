# Dedicated Observability Namespace (Prometheus, Alertmanager, Grafana, Tempo, OpenTelemetry Collector)
resource "kubernetes_namespace_v1" "observability" {
  metadata {
    name = var.observability_namespace
    labels = {
      "app.kubernetes.io/part-of"          = "product-value-system-observability"
      "pod-security.kubernetes.io/enforce" = var.enable_node_exporter ? "privileged" : "baseline"
      "pod-security.kubernetes.io/audit"   = "restricted"
      "pod-security.kubernetes.io/warn"    = "restricted"
    }
  }
}

# Randomly generated Grafana admin credential stored KMS-encrypted in AWS Secrets Manager
resource "random_password" "grafana_admin" {
  length           = 32
  special          = true
  override_special = "!@#%&*-_=+"
}

resource "aws_secretsmanager_secret" "grafana_admin" {
  name                    = "${var.name_prefix}/grafana-admin-credentials"
  description             = "Grafana admin credentials for PVS EKS observability stack"
  kms_key_id              = var.kms_key_arn
  recovery_window_in_days = 30
  tags                    = var.tags
}

resource "aws_secretsmanager_secret_version" "grafana_admin" {
  secret_id = aws_secretsmanager_secret.grafana_admin.id
  secret_string = jsonencode({
    admin_user = "pvs-grafana-admin"
    credential = random_password.grafana_admin.result
  })
}

resource "kubernetes_secret_v1" "grafana_admin" {
  count = var.install_observability_stack ? 1 : 0

  metadata {
    name      = "grafana-admin-credentials"
    namespace = kubernetes_namespace_v1.observability.metadata[0].name
  }

  data = {
    "admin-user"     = "pvs-grafana-admin"
    "admin-password" = random_password.grafana_admin.result
  }

  type = "Opaque"
}

# 1. kube-prometheus-stack (Prometheus Operator, Prometheus, Alertmanager, Grafana)
resource "helm_release" "kube_prometheus_stack" {
  count            = var.install_observability_stack ? 1 : 0
  name             = "kube-prometheus-stack"
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  version          = var.kube_prometheus_stack_chart_version
  namespace        = kubernetes_namespace_v1.observability.metadata[0].name
  create_namespace = false
  atomic           = true
  wait             = true
  timeout          = 600

  values = [
    yamlencode({
      defaultRules = {
        create = true
      }
      nodeExporter = {
        enabled = var.enable_node_exporter
      }
      prometheus = {
        prometheusSpec = {
          retention                               = var.prometheus_retention
          enableRemoteWriteReceiver               = true
          serviceMonitorSelectorNilUsesHelmValues = false
          serviceMonitorNamespaceSelector         = {}
          podMonitorSelectorNilUsesHelmValues     = false
          podMonitorNamespaceSelector             = {}
          ruleSelectorNilUsesHelmValues           = false
          ruleNamespaceSelector                   = {}
          securityContext = {
            runAsNonRoot = true
            runAsUser    = 1000
            fsGroup      = 2000
            seccompProfile = {
              type = "RuntimeDefault"
            }
          }
          storageSpec = {
            volumeClaimTemplate = {
              spec = {
                storageClassName = var.storage_class_name
                accessModes      = ["ReadWriteOnce"]
                resources = {
                  requests = {
                    storage = var.prometheus_storage_size
                  }
                }
              }
            }
          }
          resources = {
            requests = {
              cpu    = "500m"
              memory = "1Gi"
            }
            limits = {
              cpu    = "2"
              memory = "4Gi"
            }
          }
        }
      }
      alertmanager = {
        alertmanagerSpec = {
          replicas = 2
          securityContext = {
            runAsNonRoot = true
            runAsUser    = 1000
            fsGroup      = 2000
            seccompProfile = {
              type = "RuntimeDefault"
            }
          }
          storage = {
            volumeClaimTemplate = {
              spec = {
                storageClassName = var.storage_class_name
                accessModes      = ["ReadWriteOnce"]
                resources = {
                  requests = {
                    storage = "10Gi"
                  }
                }
              }
            }
          }
        }
      }
      grafana = {
        enabled = true
        admin = {
          existingSecret = kubernetes_secret_v1.grafana_admin[0].metadata[0].name
          userKey        = "admin-user"
          passwordKey    = "admin-password"
        }
        "grafana.ini" = {
          users = {
            allow_sign_up = false
          }
          "auth.anonymous" = {
            enabled = false
          }
          security = {
            cookie_secure    = true
            disable_gravatar = true
          }
        }
        sidecar = {
          dashboards = {
            enabled         = true
            label           = "grafana_dashboard"
            labelValue      = "1"
            searchNamespace = "ALL"
          }
          datasources = {
            enabled = true
          }
        }
        additionalDataSources = var.enable_tempo ? [
          {
            name      = "Tempo"
            type      = "tempo"
            uid       = "tempo"
            access    = "proxy"
            url       = "http://tempo.${var.observability_namespace}.svc.cluster.local:3100"
            isDefault = false
            jsonData = {
              tracesToMetrics = {
                datasourceUid = "prometheus"
              }
              nodeGraph = {
                enabled = true
              }
            }
          }
        ] : []
        ingress = var.grafana_domain != "" ? {
          enabled          = true
          ingressClassName = "alb"
          annotations = merge(
            {
              "alb.ingress.kubernetes.io/scheme"       = "internal"
              "alb.ingress.kubernetes.io/target-type"  = "ip"
              "alb.ingress.kubernetes.io/listen-ports" = "[{\"HTTPS\":443}]"
              "alb.ingress.kubernetes.io/ssl-redirect" = "443"
            },
            var.acm_certificate_arn != "" ? {
              "alb.ingress.kubernetes.io/certificate-arn" = var.acm_certificate_arn
            } : {}
          )
          hosts = [var.grafana_domain]
        } : { enabled = false }
        securityContext = {
          runAsNonRoot = true
          runAsUser    = 472
          fsGroup      = 472
        }
        resources = {
          requests = {
            cpu    = "200m"
            memory = "256Mi"
          }
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }
      }
    })
  ]

  depends_on = [kubernetes_secret_v1.grafana_admin]
}

# 2. Grafana Tempo (Distributed Tracing Backend for OTLP GenAI Spans)
resource "helm_release" "tempo" {
  count            = var.install_observability_stack && var.enable_tempo ? 1 : 0
  name             = "tempo"
  repository       = "https://grafana.github.io/helm-charts"
  chart            = "tempo"
  version          = var.tempo_chart_version
  namespace        = kubernetes_namespace_v1.observability.metadata[0].name
  create_namespace = false
  atomic           = true
  wait             = true
  timeout          = 300

  values = [
    yamlencode({
      fullnameOverride = "tempo"
      tempo = {
        retention = "72h"
        receivers = {
          otlp = {
            protocols = {
              grpc = {
                endpoint = "0.0.0.0:4317"
              }
              http = {
                endpoint = "0.0.0.0:4318"
              }
            }
          }
        }
        metricsGenerator = {
          enabled        = true
          remoteWriteUrl = "http://kube-prometheus-stack-prometheus.${var.observability_namespace}.svc.cluster.local:9090/api/v1/write"
        }
      }
      securityContext = {
        runAsNonRoot = true
        runAsUser    = 10001
        fsGroup      = 10001
      }
      persistence = {
        enabled          = true
        storageClassName = var.storage_class_name
        size             = "20Gi"
      }
      serviceMonitor = {
        enabled = true
      }
    })
  ]

  depends_on = [helm_release.kube_prometheus_stack]
}

# 3. OpenTelemetry Collector (OTLP gRPC 4317 / HTTP 4318 -> Prometheus 8889 & Tempo 4317)
resource "helm_release" "otel_collector" {
  count            = var.install_observability_stack ? 1 : 0
  name             = "otel-collector"
  repository       = "https://open-telemetry.github.io/opentelemetry-helm-charts"
  chart            = "opentelemetry-collector"
  version          = var.otel_collector_chart_version
  namespace        = kubernetes_namespace_v1.observability.metadata[0].name
  create_namespace = false
  atomic           = true
  wait             = true
  timeout          = 300

  values = [
    yamlencode({
      fullnameOverride = "otel-collector"
      mode             = "deployment"
      replicaCount     = var.otel_collector_replicas
      image = {
        repository = "otel/opentelemetry-collector-contrib"
      }
      podSecurityContext = {
        runAsNonRoot = true
        runAsUser    = 10001
        runAsGroup   = 10001
        fsGroup      = 10001
        seccompProfile = {
          type = "RuntimeDefault"
        }
      }
      securityContext = {
        allowPrivilegeEscalation = false
        readOnlyRootFilesystem   = true
        capabilities = {
          drop = ["ALL"]
        }
      }
      ports = {
        otlp = {
          enabled       = true
          containerPort = 4317
          servicePort   = 4317
          protocol      = "TCP"
        }
        otlp-http = {
          enabled       = true
          containerPort = 4318
          servicePort   = 4318
          protocol      = "TCP"
        }
        metrics = {
          enabled       = true
          containerPort = 8888
          servicePort   = 8888
          protocol      = "TCP"
        }
        prometheus = {
          enabled       = true
          containerPort = 8889
          servicePort   = 8889
          protocol      = "TCP"
        }
      }
      serviceMonitor = {
        enabled = true
        extraEndpoints = [
          {
            port     = "prometheus"
            interval = "30s"
          }
        ]
      }
      resources = {
        requests = {
          cpu    = "200m"
          memory = "256Mi"
        }
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }
      config = {
        receivers = {
          otlp = {
            protocols = {
              grpc = {
                endpoint = "0.0.0.0:4317"
              }
              http = {
                endpoint = "0.0.0.0:4318"
              }
            }
          }
        }
        processors = {
          memory_limiter = {
            check_interval         = "5s"
            limit_percentage       = 75
            spike_limit_percentage = 20
          }
          batch = {
            timeout         = "5s"
            send_batch_size = 512
          }
        }
        exporters = merge(
          {
            prometheus = {
              endpoint  = "0.0.0.0:8889"
              namespace = ""
            }
            debug = {
              verbosity = "basic"
            }
          },
          var.enable_tempo ? {
            "otlp/tempo" = {
              endpoint = "tempo.${var.observability_namespace}.svc.cluster.local:4317"
              tls = {
                insecure = true
              }
            }
          } : {}
        )
        service = {
          pipelines = {
            traces = {
              receivers  = ["otlp"]
              processors = ["memory_limiter", "batch"]
              exporters  = var.enable_tempo ? ["otlp/tempo"] : ["debug"]
            }
            metrics = {
              receivers  = ["otlp"]
              processors = ["memory_limiter", "batch"]
              exporters  = ["prometheus"]
            }
            logs = {
              receivers  = ["otlp"]
              processors = ["memory_limiter", "batch"]
              exporters  = ["debug"]
            }
          }
        }
      }
    })
  ]

  depends_on = [
    helm_release.kube_prometheus_stack,
    helm_release.tempo,
  ]
}

# 4. Zero-Trust NetworkPolicy scoping OTLP ingestion & Prometheus scraping to authorized namespaces
resource "kubernetes_network_policy_v1" "otel_collector" {
  count = var.install_observability_stack ? 1 : 0

  metadata {
    name      = "otel-collector-zero-trust"
    namespace = kubernetes_namespace_v1.observability.metadata[0].name
  }

  spec {
    pod_selector {
      match_labels = {
        "app.kubernetes.io/name" = "opentelemetry-collector"
      }
    }

    policy_types = ["Ingress", "Egress"]

    ingress {
      from {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.pvs_namespace
          }
        }
      }
      from {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.observability_namespace
          }
        }
      }
      ports {
        protocol = "TCP"
        port     = "4317"
      }
      ports {
        protocol = "TCP"
        port     = "4318"
      }
    }

    ingress {
      from {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.observability_namespace
          }
        }
      }
      ports {
        protocol = "TCP"
        port     = "8888"
      }
      ports {
        protocol = "TCP"
        port     = "8889"
      }
    }

    egress {
      ports {
        protocol = "UDP"
        port     = "53"
      }
      ports {
        protocol = "TCP"
        port     = "53"
      }
    }

    egress {
      to {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.observability_namespace
          }
        }
      }
      ports {
        protocol = "TCP"
        port     = "4317"
      }
      ports {
        protocol = "TCP"
        port     = "9090"
      }
    }
  }
}

# 5. Provisioned Grafana Dashboard (GenAI Bedrock, OTel Collector & EKS Platform Health)
resource "kubernetes_config_map_v1" "otel_genai_dashboard" {
  count = var.install_observability_stack ? 1 : 0

  metadata {
    name      = "pvs-eks-otel-genai-dashboard"
    namespace = kubernetes_namespace_v1.observability.metadata[0].name
    labels = {
      "grafana_dashboard"         = "1"
      "app.kubernetes.io/part-of" = "product-value-system-observability"
    }
  }

  data = {
    "pvs-eks-otel-genai.json" = jsonencode({
      title         = "PVS EKS — OpenTelemetry GenAI, Bedrock & FinOps"
      uid           = "pvs-eks-otel-genai"
      schemaVersion = 39
      version       = 1
      refresh       = "30s"
      panels = [
        {
          id    = 1
          type  = "timeseries"
          title = "GenAI Token Consumption by Model (OTel)"
          targets = [
            {
              expr = "sum(rate(gen_ai_client_token_usage_sum[5m])) by (gen_ai_system, gen_ai_request_model)"
            }
          ]
        },
        {
          id    = 2
          type  = "timeseries"
          title = "Bedrock & LLM Inference Latency p95 (s)"
          targets = [
            {
              expr = "histogram_quantile(0.95, sum(rate(gen_ai_client_operation_duration_seconds_bucket[5m])) by (le, gen_ai_request_model))"
            }
          ]
        },
        {
          id    = 3
          type  = "stat"
          title = "OTel Collector Spans Accepted / s"
          targets = [
            {
              expr = "sum(rate(otelcol_receiver_accepted_spans_total[5m]))"
            }
          ]
        },
        {
          id    = 4
          type  = "stat"
          title = "OTel Collector Exporter Dropped Spans / s"
          targets = [
            {
              expr = "sum(rate(otelcol_exporter_send_failed_spans_total[5m]))"
            }
          ]
        }
      ]
    })
  }
}
