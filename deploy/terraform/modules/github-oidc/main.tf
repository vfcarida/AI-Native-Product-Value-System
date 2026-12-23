data "aws_partition" "current" {}

data "tls_certificate" "github" {
  count = var.create_oidc_provider ? 1 : 0
  url   = "https://token.actions.githubusercontent.com/.well-known/openid-configuration"
}

resource "aws_iam_openid_connect_provider" "github" {
  count           = var.create_oidc_provider ? 1 : 0
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = [data.tls_certificate.github[0].certificates[0].sha1_fingerprint]

  tags = var.tags
}

locals {
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : var.existing_oidc_provider_arn
  repo_slug         = "${var.github_org}/${var.github_repo}"
}

# Read-only remote state + DynamoDB lock lease policy for untrusted PR plan runs
data "aws_iam_policy_document" "tf_state_read" {
  statement {
    sid    = "AllowTerraformStateBucketList"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:GetBucketVersioning",
    ]
    resources = [var.tf_state_bucket_arn]
  }

  statement {
    sid    = "AllowTerraformStateObjectReadOnly"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = ["${var.tf_state_bucket_arn}/*"]
  }

  statement {
    sid    = "AllowTerraformStateLocking"
    effect = "Allow"
    actions = [
      "dynamodb:DescribeTable",
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:DeleteItem",
    ]
    resources = [var.tf_state_lock_table_arn]
  }

  dynamic "statement" {
    for_each = var.tf_state_kms_key_arn != "" ? [1] : []
    content {
      sid    = "AllowTerraformStateKmsReadOnly"
      effect = "Allow"
      actions = [
        "kms:Decrypt",
        "kms:DescribeKey",
      ]
      resources = [var.tf_state_kms_key_arn]
    }
  }
}

resource "aws_iam_policy" "tf_state_read" {
  name        = "${var.name_prefix}-gha-tf-state-read"
  description = "Read-only S3 remote state & DynamoDB locking access for PR Terraform plan runs"
  policy      = data.aws_iam_policy_document.tf_state_read.json
  tags        = var.tags
}

# Read-write remote state & DynamoDB lock access (strictly scoped to protected Apply role)
data "aws_iam_policy_document" "tf_state_access" {
  statement {
    sid    = "AllowTerraformStateBucketList"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:GetBucketVersioning",
    ]
    resources = [var.tf_state_bucket_arn]
  }

  statement {
    sid    = "AllowTerraformStateObjectRW"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
    ]
    resources = ["${var.tf_state_bucket_arn}/*"]
  }

  statement {
    sid    = "AllowTerraformStateLocking"
    effect = "Allow"
    actions = [
      "dynamodb:DescribeTable",
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:DeleteItem",
    ]
    resources = [var.tf_state_lock_table_arn]
  }

  dynamic "statement" {
    for_each = var.tf_state_kms_key_arn != "" ? [1] : []
    content {
      sid    = "AllowTerraformStateKms"
      effect = "Allow"
      actions = [
        "kms:Decrypt",
        "kms:Encrypt",
        "kms:GenerateDataKey",
        "kms:DescribeKey",
      ]
      resources = [var.tf_state_kms_key_arn]
    }
  }
}

resource "aws_iam_policy" "tf_state_access" {
  name        = "${var.name_prefix}-gha-tf-state-access"
  description = "Scoped S3 remote state & DynamoDB locking access for GitHub Actions Terraform CD"
  policy      = data.aws_iam_policy_document.tf_state_access.json
  tags        = var.tags
}

# ------------------------------------------------------------------------------
# 1. Read-Only Plan Role (Pull Requests, main branch, and plan environment only)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "plan_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values = [
        "repo:${local.repo_slug}:pull_request",
        "repo:${local.repo_slug}:ref:refs/heads/main",
        "repo:${local.repo_slug}:environment:${var.github_plan_environment}",
      ]
    }
  }
}

resource "aws_iam_role" "terraform_plan" {
  name                 = "${var.name_prefix}-gha-terraform-plan"
  assume_role_policy   = data.aws_iam_policy_document.plan_assume.json
  permissions_boundary = var.permissions_boundary_arn != "" ? var.permissions_boundary_arn : null
  max_session_duration = 3600
  tags                 = var.tags
}

resource "aws_iam_role_policy_attachment" "plan_readonly" {
  role       = aws_iam_role.terraform_plan.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy_attachment" "plan_state" {
  role       = aws_iam_role.terraform_plan.name
  policy_arn = aws_iam_policy.tf_state_read.arn
}

# ------------------------------------------------------------------------------
# 2. Apply Role (Strictly locked to Protected GitHub Environment with Reviewers)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "apply_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${local.repo_slug}:environment:${var.github_apply_environment}"]
    }
  }
}

resource "aws_iam_role" "terraform_apply" {
  name                 = "${var.name_prefix}-gha-terraform-apply"
  assume_role_policy   = data.aws_iam_policy_document.apply_assume.json
  permissions_boundary = var.permissions_boundary_arn != "" ? var.permissions_boundary_arn : null
  max_session_duration = 3600
  tags                 = var.tags
}

resource "aws_iam_role_policy_attachment" "apply_state" {
  role       = aws_iam_role.terraform_apply.name
  policy_arn = aws_iam_policy.tf_state_access.arn
}

resource "aws_iam_role_policy_attachment" "apply_managed" {
  for_each   = toset(var.apply_managed_policy_arns)
  role       = aws_iam_role.terraform_apply.name
  policy_arn = each.value
}

data "aws_iam_policy_document" "apply_scoped_iam" {
  count = var.allow_apply_iam_management ? 1 : 0

  statement {
    sid    = "ManageScopedPvsIamAndOidcRoles"
    effect = "Allow"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRole",
      "iam:GetRole",
      "iam:PassRole",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:UpdateAssumeRolePolicy",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy",
      "iam:GetRolePolicy",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole",
      "iam:CreatePolicy",
      "iam:DeletePolicy",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:ListPolicyVersions",
      "iam:CreatePolicyVersion",
      "iam:DeletePolicyVersion",
      "iam:CreateOpenIDConnectProvider",
      "iam:DeleteOpenIDConnectProvider",
      "iam:GetOpenIDConnectProvider",
      "iam:TagOpenIDConnectProvider",
      "iam:CreateServiceLinkedRole",
    ]
    resources = [
      "arn:${data.aws_partition.current.partition}:iam::*:role/${var.name_prefix}-*",
      "arn:${data.aws_partition.current.partition}:iam::*:policy/${var.name_prefix}-*",
      "arn:${data.aws_partition.current.partition}:iam::*:oidc-provider/*",
      "arn:${data.aws_partition.current.partition}:iam::*:role/aws-service-role/*",
    ]
  }
}

resource "aws_iam_policy" "apply_scoped_iam" {
  count       = var.allow_apply_iam_management ? 1 : 0
  name        = "${var.name_prefix}-gha-terraform-scoped-iam"
  description = "Prefix-scoped IAM & EKS OIDC provider permissions for GitHub Actions Terraform Apply"
  policy      = data.aws_iam_policy_document.apply_scoped_iam[0].json
  tags        = var.tags
}

resource "aws_iam_role_policy_attachment" "apply_scoped_iam" {
  count      = var.allow_apply_iam_management ? 1 : 0
  role       = aws_iam_role.terraform_apply.name
  policy_arn = aws_iam_policy.apply_scoped_iam[0].arn
}
