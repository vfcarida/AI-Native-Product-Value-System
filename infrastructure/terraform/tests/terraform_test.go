// Opt-in Terratest end-to-end infrastructure suite (requires Go 1.22+, Terraform 1.5+,
// and isolated test AWS credentials; NEVER run against the live production state).
//
// Usage (in an isolated AWS sandbox account):
//   cd infrastructure/terraform/tests
//   go mod init github.com/vfcarida/pvs-terraform-test && go mod tidy
//   RUN_TERRAFORM_E2E=1 go test -v -timeout 45m ./...

package test

import (
	"os"
	"testing"

	"github.com/gruntwork-io/terratest/modules/terraform"
	"github.com/stretchr/testify/assert"
)

func TestTerraformECSInfrastructure(t *testing.T) {
	if os.Getenv("RUN_TERRAFORM_E2E") != "1" {
		t.Skip("Skipping live AWS Terratest suite — set RUN_TERRAFORM_E2E=1 in a sandbox AWS account")
	}

	varFile := os.Getenv("TF_TEST_VAR_FILE")
	if varFile == "" {
		varFile = "terraform.tfvars.test"
	}

	opts := terraform.WithDefaultRetryableErrors(t, &terraform.Options{
		TerraformDir: "../",
		VarFiles:     []string{varFile},
		NoColor:      true,
	})

	defer terraform.Destroy(t, opts)
	terraform.InitAndApply(t, opts)

	assert.NotEmpty(t, terraform.Output(t, opts, "vpc_id"))
	assert.Contains(t, terraform.Output(t, opts, "ecs_cluster_name"), "product-value-system")
	assert.Contains(t, terraform.Output(t, opts, "ecs_service_name"), "product-value-system")
	assert.NotEmpty(t, terraform.Output(t, opts, "load_balancer_dns"))
	assert.NotEmpty(t, terraform.Output(t, opts, "rds_endpoint"))
	assert.NotEmpty(t, terraform.Output(t, opts, "redis_endpoint"))
	assert.NotEmpty(t, terraform.Output(t, opts, "s3_bucket_logs"))
	assert.NotEmpty(t, terraform.Output(t, opts, "s3_bucket_datasets"))
	assert.NotEmpty(t, terraform.Output(t, opts, "s3_bucket_audit"))
}
