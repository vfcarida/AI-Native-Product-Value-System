data "aws_caller_identity" "current" {}

# Customer-Managed KMS Key encrypting EKS Secrets, EBS, Aurora, ElastiCache & Secrets Manager
resource "aws_kms_key" "platform" {
  description             = "CMK for ${var.name_prefix} AI-Native Product Value System"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "EnableRootAccountPermissions"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid    = "AllowAWSServicesUseOfCMK"
        Effect = "Allow"
        Principal = {
          Service = [
            "eks.amazonaws.com",
            "rds.amazonaws.com",
            "elasticache.amazonaws.com",
            "secretsmanager.amazonaws.com",
            "logs.${var.aws_region}.amazonaws.com",
          ]
        }
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:CreateGrant",
          "kms:DescribeKey",
        ]
        Resource = "*"
      }
    ]
  })

  tags = merge(var.tags, {
    Name = "${var.name_prefix}-cmk"
  })
}

resource "aws_kms_alias" "platform" {
  name          = "alias/${var.name_prefix}-platform"
  target_key_id = aws_kms_key.platform.key_id
}

# Secrets Manager container populated out-of-band (zero secret values stored in Terraform state)
resource "aws_secretsmanager_secret" "runtime" {
  name                    = "pvs/${var.environment}/runtime-secrets"
  description             = "Runtime secrets synced by ESO into Kubernetes Secret pvs-eks-runtime-secrets"
  kms_key_id              = aws_kms_key.platform.arn
  recovery_window_in_days = 30
  tags                    = var.tags
}

# 1. Private VPC + Bedrock / SecretsManager / ECR / STS / Logs PrivateLink + S3 Gateway
module "vpc_privatelink" {
  source = "../../modules/vpc-privatelink"

  name_prefix        = var.name_prefix
  aws_region         = var.aws_region
  vpc_cidr           = var.vpc_cidr
  az_count           = var.az_count
  cluster_name       = var.cluster_name
  single_nat_gateway = var.single_nat_gateway
  tags               = var.tags
}

# 2. Amazon EKS Cluster + General NodeGroup + Tainted gVisor Sandbox NodeGroup
module "eks" {
  source = "../../modules/eks"

  cluster_name                 = var.cluster_name
  kubernetes_version           = var.kubernetes_version
  vpc_id                       = module.vpc_privatelink.vpc_id
  private_subnet_ids           = module.vpc_privatelink.private_subnet_ids
  kms_key_arn                  = aws_kms_key.platform.arn
  endpoint_public_access       = var.eks_endpoint_public_access
  endpoint_public_access_cidrs = var.eks_endpoint_public_access_cidrs
  tags                         = var.tags
}

# 3. RDS Aurora PostgreSQL 16 (pgvector + RLS + Serverless v2 Multi-AZ + KMS)
module "aurora_pgvector" {
  source = "../../modules/aurora-pgvector"

  name_prefix                = var.name_prefix
  vpc_id                     = module.vpc_privatelink.vpc_id
  data_subnet_ids            = module.vpc_privatelink.data_subnet_ids
  allowed_security_group_ids = [module.eks.cluster_security_group_id]
  kms_key_arn                = aws_kms_key.platform.arn
  min_acu                    = var.aurora_min_acu
  max_acu                    = var.aurora_max_acu
  deletion_protection        = var.aurora_deletion_protection
  tags                       = var.tags
}

# 4. ElastiCache Redis 7 (TLS + KMS + Multi-AZ Failover)
module "elasticache_redis" {
  source = "../../modules/elasticache-redis"

  name_prefix                = var.name_prefix
  vpc_id                     = module.vpc_privatelink.vpc_id
  data_subnet_ids            = module.vpc_privatelink.data_subnet_ids
  allowed_security_group_ids = [module.eks.cluster_security_group_id]
  kms_key_arn                = aws_kms_key.platform.arn
  node_type                  = var.redis_node_type
  tags                       = var.tags
}

# 5. Least-Privilege IRSA Roles (Bedrock, ESO, AWS Load Balancer Controller)
module "irsa" {
  source = "../../modules/irsa"

  name_prefix                = var.name_prefix
  aws_region                 = var.aws_region
  oidc_provider_arn          = module.eks.oidc_provider_arn
  oidc_issuer_url            = module.eks.oidc_issuer_url
  pvs_namespace              = var.pvs_namespace
  pvs_service_account_name   = var.pvs_service_account_name
  bedrock_allowed_model_arns = var.bedrock_allowed_model_arns
  runtime_secret_arns = [
    aws_secretsmanager_secret.runtime.arn,
    module.elasticache_redis.auth_token_secret_arn,
  ]
  kms_key_arn = aws_kms_key.platform.arn
  tags        = var.tags
}

# 6. Restricted PSS Namespace, gVisor RuntimeClass & External Secrets Operator Bootstrap
module "eso_bootstrap" {
  source = "../../modules/eso-bootstrap"

  name_prefix              = var.name_prefix
  aws_region               = var.aws_region
  pvs_namespace            = var.pvs_namespace
  eso_irsa_role_arn        = module.irsa.eso_irsa_role_arn
  runtime_secret_name      = aws_secretsmanager_secret.runtime.name
  install_eso_helm_release = var.install_eso_helm_release
}

# 7. EKS Observability Stack (OpenTelemetry Collector + Prometheus + Alertmanager + Grafana + Tempo)
module "observability_eks" {
  source = "../../modules/observability-eks"

  name_prefix                 = var.name_prefix
  pvs_namespace               = var.pvs_namespace
  observability_namespace     = var.observability_namespace
  kms_key_arn                 = aws_kms_key.platform.arn
  install_observability_stack = var.install_observability_stack
  enable_tempo                = var.enable_tempo
  prometheus_retention        = var.prometheus_retention
  grafana_domain              = var.grafana_domain
  acm_certificate_arn         = var.acm_certificate_arn
  tags                        = var.tags

  depends_on = [module.eso_bootstrap]
}
