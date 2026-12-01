locals {
  oidc_issuer_hostpath = replace(var.oidc_issuer_url, "https://", "")
}

# ------------------------------------------------------------------------------
# 1. PVS Runtime IRSA Role — Strictly AWS Bedrock Inference (Zero Wildcard IAM)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "bedrock_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [var.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:sub"
      values   = ["system:serviceaccount:${var.pvs_namespace}:${var.pvs_service_account_name}"]
    }
  }
}

resource "aws_iam_role" "bedrock" {
  name               = "${var.name_prefix}-bedrock-irsa"
  assume_role_policy = data.aws_iam_policy_document.bedrock_assume.json
  tags               = var.tags
}

data "aws_iam_policy_document" "bedrock_inference" {
  statement {
    sid    = "AllowApprovedBedrockModels"
    effect = "Allow"
    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
    ]
    resources = var.bedrock_allowed_model_arns
  }
}

resource "aws_iam_policy" "bedrock" {
  name        = "${var.name_prefix}-bedrock-inference-policy"
  description = "Least-privilege AWS Bedrock model invocation for PVS API & Worker pods"
  policy      = data.aws_iam_policy_document.bedrock_inference.json
  tags        = var.tags
}

resource "aws_iam_role_policy_attachment" "bedrock" {
  role       = aws_iam_role.bedrock.name
  policy_arn = aws_iam_policy.bedrock.arn
}

# ------------------------------------------------------------------------------
# 2. External Secrets Operator (ESO) IRSA Role — Scoped SecretsManager + KMS
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "eso_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [var.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:sub"
      values = [
        "system:serviceaccount:${var.eso_namespace}:${var.eso_service_account_name}",
        "system:serviceaccount:${var.pvs_namespace}:${var.eso_service_account_name}",
      ]
    }
  }
}

resource "aws_iam_role" "eso" {
  name               = "${var.name_prefix}-eso-irsa"
  assume_role_policy = data.aws_iam_policy_document.eso_assume.json
  tags               = var.tags
}

data "aws_iam_policy_document" "eso_secrets" {
  statement {
    sid    = "ReadPvsRuntimeSecrets"
    effect = "Allow"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
      "secretsmanager:ListSecretVersionIds",
    ]
    resources = var.runtime_secret_arns
  }

  statement {
    sid    = "DecryptPvsRuntimeSecretsKms"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_policy" "eso" {
  name        = "${var.name_prefix}-eso-secrets-policy"
  description = "Least-privilege AWS Secrets Manager read for PVS External Secrets Operator"
  policy      = data.aws_iam_policy_document.eso_secrets.json
  tags        = var.tags
}

resource "aws_iam_role_policy_attachment" "eso" {
  role       = aws_iam_role.eso.name
  policy_arn = aws_iam_policy.eso.arn
}

# ------------------------------------------------------------------------------
# 3. AWS Load Balancer Controller IRSA Role (Internal ALB Ingress)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "alb_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [var.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_issuer_hostpath}:sub"
      values   = ["system:serviceaccount:kube-system:aws-load-balancer-controller"]
    }
  }
}

resource "aws_iam_role" "alb_controller" {
  name               = "${var.name_prefix}-alb-controller-irsa"
  assume_role_policy = data.aws_iam_policy_document.alb_assume.json
  tags               = var.tags
}
