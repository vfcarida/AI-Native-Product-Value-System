terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
      Stack       = "ecs-fargate"
      Owner       = var.owner_team
      CostCenter  = var.cost_center
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_region" "current" {}

locals {
  name_prefix = "${var.environment}-${var.project_name}"
  account_id  = data.aws_caller_identity.current.account_id
  partition   = data.aws_partition.current.partition
  region      = data.aws_region.current.name
  az_count    = length(var.availability_zones)
  is_prod     = var.environment == "prod"

  create_acm_cert = var.certificate_arn == "" && var.domain_name != ""
  effective_certificate_arn = (
    var.certificate_arn != ""
    ? var.certificate_arn
    : try(aws_acm_certificate_validation.main[0].certificate_arn, try(aws_acm_certificate.main[0].arn, ""))
  )
}

# ---------------------------------------------------------------------------
# Customer-Managed KMS Keys (annual rotation enabled)
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "kms_logs" {
  statement {
    sid       = "EnableRootPermissions"
    effect    = "Allow"
    actions   = ["kms:*"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["arn:${local.partition}:iam::${local.account_id}:root"]
    }
  }

  statement {
    sid    = "AllowCloudWatchLogsEncryption"
    effect = "Allow"
    actions = [
      "kms:Encrypt*",
      "kms:Decrypt*",
      "kms:ReEncrypt*",
      "kms:GenerateDataKey*",
      "kms:Describe*",
    ]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["logs.${local.region}.amazonaws.com"]
    }

    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:${local.partition}:logs:${local.region}:${local.account_id}:*"]
    }
  }

  statement {
    sid    = "AllowCloudWatchAlarmsToPublishSNS"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey*",
    ]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com", "budgets.amazonaws.com"]
    }
  }
}

resource "aws_kms_key" "logs" {
  description             = "${local.name_prefix} KMS key for CloudWatch Logs and SNS alerts"
  deletion_window_in_days = var.kms_deletion_window_days
  enable_key_rotation     = true
  policy                  = data.aws_iam_policy_document.kms_logs.json

  tags = {
    Name = "${local.name_prefix}-logs-kms"
  }
}

resource "aws_kms_alias" "logs" {
  name          = "alias/${local.name_prefix}-logs"
  target_key_id = aws_kms_key.logs.key_id
}

resource "aws_kms_key" "data" {
  description             = "${local.name_prefix} KMS key for RDS, ElastiCache, S3, and Secrets Manager"
  deletion_window_in_days = var.kms_deletion_window_days
  enable_key_rotation     = true

  tags = {
    Name = "${local.name_prefix}-data-kms"
  }
}

resource "aws_kms_alias" "data" {
  name          = "alias/${local.name_prefix}-data"
  target_key_id = aws_kms_key.data.key_id
}

resource "aws_kms_key" "ecr" {
  description             = "${local.name_prefix} KMS key for Amazon ECR container images"
  deletion_window_in_days = var.kms_deletion_window_days
  enable_key_rotation     = true

  tags = {
    Name = "${local.name_prefix}-ecr-kms"
  }
}

resource "aws_kms_alias" "ecr" {
  name          = "alias/${local.name_prefix}-ecr"
  target_key_id = aws_kms_key.ecr.key_id
}

# ---------------------------------------------------------------------------
# AWS Secrets Manager Shells (populate secret values out-of-band; never in Git)
# ---------------------------------------------------------------------------

locals {
  external_secret_names = toset([
    "openai-api-key",
    "anthropic-api-key",
    "gemini-api-key",
    "database-url",
    "redis-url",
    "audit-signing-key",
    "metrics-api-key",
  ])
}

resource "aws_secretsmanager_secret" "app" {
  for_each = local.external_secret_names

  name                    = "${var.project_name}/${var.environment}/${each.key}"
  description             = "Managed runtime secret (${each.key}) for ${local.name_prefix} — populate out-of-band via AWS CLI."
  kms_key_id              = aws_kms_key.data.arn
  recovery_window_in_days = local.is_prod ? 30 : 0

  tags = {
    Name = "${local.name_prefix}-${each.key}"
  }
}

# ---------------------------------------------------------------------------
# Optional ACM TLS Certificate + Route 53 DNS Validation
# ---------------------------------------------------------------------------

resource "aws_acm_certificate" "main" {
  count = local.create_acm_cert ? 1 : 0

  domain_name       = var.domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${local.name_prefix}-tls"
  }
}

resource "aws_route53_record" "cert_validation" {
  for_each = (
    local.create_acm_cert && var.route53_zone_id != ""
    ? {
      for dvo in aws_acm_certificate.main[0].domain_validation_options : dvo.domain_name => {
        name   = dvo.resource_record_name
        record = dvo.resource_record_value
        type   = dvo.resource_record_type
      }
    }
    : {}
  )

  allow_overwrite = true
  name            = each.value.name
  records         = [each.value.record]
  ttl             = 60
  type            = each.value.type
  zone_id         = var.route53_zone_id
}

resource "aws_acm_certificate_validation" "main" {
  count = local.create_acm_cert && var.route53_zone_id != "" ? 1 : 0

  certificate_arn         = aws_acm_certificate.main[0].arn
  validation_record_fqdns = [for rec in aws_route53_record.cert_validation : rec.fqdn]
}

resource "aws_route53_record" "alb_alias" {
  count = var.domain_name != "" && var.route53_zone_id != "" ? 1 : 0

  zone_id = var.route53_zone_id
  name    = var.domain_name
  type    = "A"

  alias {
    name                   = aws_lb.main.dns_name
    zone_id                = aws_lb.main.zone_id
    evaluate_target_health = true
  }
}

# ---------------------------------------------------------------------------
# Terraform 1.5+ Continuous Configuration Assertions (Non-Destructive)
# ---------------------------------------------------------------------------

check "production_high_availability" {
  assert {
    condition     = !local.is_prod || (!var.single_nat_gateway && var.rds_multi_az && var.ecs_min_count >= 2 && var.enable_deletion_protection)
    error_message = "Production should run Multi-AZ NAT Gateways, Multi-AZ RDS, ecs_min_count >= 2, and enable_deletion_protection = true."
  }
}
