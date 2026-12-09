# Remote state backend using Amazon S3 (versioned + SSE-KMS) and DynamoDB locking.
# Supply environment-specific coordinates via `-backend-config=backend.hcl` (never commit
# account-specific identifiers or backend.hcl into source control).
#
# Bootstrap once with:
#   ./scripts/setup-terraform-backend.sh <env> <aws-region>
#
# Initialize with:
#   terraform init -backend-config=backend.hcl
#
# Validate offline without AWS credentials:
#   terraform init -backend=false -input=false && terraform validate

terraform {
  backend "s3" {
    encrypt = true
  }
}
