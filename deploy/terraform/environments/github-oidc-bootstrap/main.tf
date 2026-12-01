data "aws_caller_identity" "current" {}

# 1. KMS CMK encrypting Terraform remote state & DynamoDB lock table
resource "aws_kms_key" "tf_state" {
  description             = "CMK for ${var.name_prefix} Terraform remote state & locks"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  tags = merge(var.tags, {
    Name = "${var.name_prefix}-tf-state-cmk"
  })
}

resource "aws_kms_alias" "tf_state" {
  name          = "alias/${var.name_prefix}-tf-state"
  target_key_id = aws_kms_key.tf_state.key_id
}

# 2. Hardened S3 Remote State Bucket (versioned, KMS-encrypted, public-access-blocked, TLS-only)
resource "aws_s3_bucket" "tf_state" {
  bucket = "${var.name_prefix}-terraform-state-${data.aws_caller_identity.current.account_id}"
  tags   = var.tags
}

resource "aws_s3_bucket_versioning" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.tf_state.arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "tf_state" {
  bucket                  = aws_s3_bucket.tf_state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "tf_state_tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.tf_state.arn,
      "${aws_s3_bucket.tf_state.arn}/*",
    ]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "tf_state_tls_only" {
  bucket = aws_s3_bucket.tf_state.id
  policy = data.aws_iam_policy_document.tf_state_tls_only.json
}

# 3. DynamoDB State Lock Table (KMS-encrypted + Point-in-Time Recovery)
resource "aws_dynamodb_table" "tf_locks" {
  name         = "${var.name_prefix}-terraform-locks"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "LockID"

  attribute {
    name = "LockID"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.tf_state.arn
  }

  tags = var.tags
}

# 4. GitHub Actions OIDC Provider + Separated Plan (Read-Only) & Apply (Environment-Locked) Roles
module "github_oidc" {
  source = "../../modules/github-oidc"

  name_prefix                = var.name_prefix
  github_org                 = var.github_org
  github_repo                = var.github_repo
  github_plan_environment    = var.github_plan_environment
  github_apply_environment   = var.github_apply_environment
  create_oidc_provider       = var.create_oidc_provider
  existing_oidc_provider_arn = var.existing_oidc_provider_arn
  tf_state_bucket_arn        = aws_s3_bucket.tf_state.arn
  tf_state_lock_table_arn    = aws_dynamodb_table.tf_locks.arn
  tf_state_kms_key_arn       = aws_kms_key.tf_state.arn
  permissions_boundary_arn   = var.permissions_boundary_arn
  tags                       = var.tags
}
