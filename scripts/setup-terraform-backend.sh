#!/usr/bin/env bash
# Idempotently bootstrap an encrypted, versioned Amazon S3 remote state bucket
# and DynamoDB lock table for `infrastructure/terraform/` (W2-04).
#
# Usage:
#   ./scripts/setup-terraform-backend.sh [environment] [aws-region]
# Example:
#   ./scripts/setup-terraform-backend.sh prod us-east-1

set -euo pipefail

ENVIRONMENT="${1:-prod}"
AWS_REGION="${2:-us-east-1}"
PROJECT_NAME="product-value-system"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKEND_FILE="${REPO_ROOT}/infrastructure/terraform/backend.hcl"

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
BUCKET_NAME="${PROJECT_NAME}-terraform-state-${ACCOUNT_ID}"
LOCK_TABLE="${PROJECT_NAME}-terraform-lock"

echo "Bootstrapping Terraform backend in account ${ACCOUNT_ID} (${AWS_REGION})..."

if ! aws s3api head-bucket --bucket "${BUCKET_NAME}" 2>/dev/null; then
  if [ "${AWS_REGION}" = "us-east-1" ]; then
    aws s3api create-bucket --bucket "${BUCKET_NAME}" --region "${AWS_REGION}"
  else
    aws s3api create-bucket \
      --bucket "${BUCKET_NAME}" \
      --region "${AWS_REGION}" \
      --create-bucket-configuration "LocationConstraint=${AWS_REGION}"
  fi
  echo "Created S3 bucket: ${BUCKET_NAME}"
else
  echo "S3 bucket already exists: ${BUCKET_NAME}"
fi

aws s3api put-public-access-block \
  --bucket "${BUCKET_NAME}" \
  --public-access-block-configuration \
  "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

aws s3api put-bucket-versioning \
  --bucket "${BUCKET_NAME}" \
  --versioning-configuration "Status=Enabled"

aws s3api put-bucket-encryption \
  --bucket "${BUCKET_NAME}" \
  --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'

POLICY_JSON="$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DenyInsecureTransport",
      "Effect": "Deny",
      "Principal": "*",
      "Action": "s3:*",
      "Resource": [
        "arn:aws:s3:::${BUCKET_NAME}",
        "arn:aws:s3:::${BUCKET_NAME}/*"
      ],
      "Condition": {
        "Bool": {
          "aws:SecureTransport": "false"
        }
      }
    }
  ]
}
EOF
)"
aws s3api put-bucket-policy --bucket "${BUCKET_NAME}" --policy "${POLICY_JSON}"

if ! aws dynamodb describe-table --table-name "${LOCK_TABLE}" --region "${AWS_REGION}" >/dev/null 2>&1; then
  aws dynamodb create-table \
    --table-name "${LOCK_TABLE}" \
    --attribute-definitions AttributeName=LockID,AttributeType=S \
    --key-schema AttributeName=LockID,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST \
    --sse-specification Enabled=true \
    --region "${AWS_REGION}" >/dev/null
  aws dynamodb wait table-exists --table-name "${LOCK_TABLE}" --region "${AWS_REGION}"
  echo "Created DynamoDB lock table: ${LOCK_TABLE}"
else
  echo "DynamoDB lock table already exists: ${LOCK_TABLE}"
fi

cat > "${BACKEND_FILE}" <<EOF
bucket         = "${BUCKET_NAME}"
key            = "ecs-${ENVIRONMENT}/terraform.tfstate"
region         = "${AWS_REGION}"
dynamodb_table = "${LOCK_TABLE}"
encrypt        = true
EOF

echo "Wrote git-ignored backend config to ${BACKEND_FILE}"
echo "Next: cd infrastructure/terraform && terraform init -backend-config=backend.hcl"
