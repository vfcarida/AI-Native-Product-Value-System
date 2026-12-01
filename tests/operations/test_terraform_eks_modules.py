"""Automated structure, security posture, and Helm parity tests for AWS EKS Terraform modules."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from product_value_system.security.secret_detection import SecretDetector
from product_value_system.security.secret_detector import HybridSecretDetector

REPO_ROOT = Path(__file__).resolve().parents[2]
TF_ROOT = REPO_ROOT / "deploy" / "terraform"
MODULES_DIR = TF_ROOT / "modules"
ENV_DIR = TF_ROOT / "environments" / "eks-production"


@pytest.mark.unit
def test_terraform_modules_and_eks_production_stack_complete_and_balanced() -> None:
    """All 6 AWS EKS modules and the eks-production root stack exist with balanced HCL blocks."""
    expected_modules = (
        "vpc-privatelink",
        "eks",
        "aurora-pgvector",
        "elasticache-redis",
        "irsa",
        "eso-bootstrap",
    )
    for mod in expected_modules:
        mod_dir = MODULES_DIR / mod
        for fname in ("main.tf", "variables.tf", "outputs.tf"):
            assert (mod_dir / fname).is_file(), f"Missing {mod}/{fname}"

    for fname in (
        "versions.tf",
        "backend.tf.example",
        "providers.tf",
        "variables.tf",
        "main.tf",
        "outputs.tf",
        "terraform.tfvars.example",
    ):
        assert (ENV_DIR / fname).is_file(), f"Missing eks-production/{fname}"

    assert (TF_ROOT / "README.md").is_file()

    # Check balanced braces across all .tf files
    tf_files = sorted(TF_ROOT.rglob("*.tf"))
    assert len(tf_files) >= 23
    for tf_file in tf_files:
        text = tf_file.read_text(encoding="utf-8")
        assert text.count("{") == text.count("}"), f"Unbalanced braces in {tf_file}"


@pytest.mark.unit
def test_terraform_enforces_privatelink_imdsv2_kms_tls_irsa_and_zero_secrets() -> None:
    """Verify defense-in-depth security invariants across all Terraform modules."""
    vpc_tf = (MODULES_DIR / "vpc-privatelink" / "main.tf").read_text(encoding="utf-8")
    assert "bedrock-runtime" in vpc_tf
    assert "private_dns_enabled = true" in vpc_tf
    assert 'vpc_endpoint_type   = "Interface"' in vpc_tf
    assert "aws_flow_log" in vpc_tf
    # VPC endpoint SG must only permit internal VPC CIDR, never 0.0.0.0/0
    vpce_sg_section = vpc_tf.split('resource "aws_security_group" "vpce"')[1].split(
        'resource "aws_vpc_endpoint"'
    )[0]
    assert "0.0.0.0/0" not in vpce_sg_section

    eks_tf = (MODULES_DIR / "eks" / "main.tf").read_text(encoding="utf-8")
    assert "encryption_config" in eks_tf
    assert 'resources = ["secrets"]' in eks_tf
    assert 'enableNetworkPolicy = "true"' in eks_tf
    assert 'http_tokens                 = "required"' in eks_tf
    assert "http_put_response_hop_limit = 1" in eks_tf
    assert 'key    = "pvs.io/sandbox"' in eks_tf
    assert 'effect = "NO_SCHEDULE"' in eks_tf
    assert "aws_iam_openid_connect_provider" in eks_tf

    aurora_tf = (MODULES_DIR / "aurora-pgvector" / "main.tf").read_text(encoding="utf-8")
    assert re.search(r'name\s*=\s*"rds\.force_ssl"', aurora_tf)
    assert re.search(r"storage_encrypted\s*=\s*true", aurora_tf)
    assert re.search(r"manage_master_user_password\s*=\s*true", aurora_tf)
    assert re.search(r"publicly_accessible\s*=\s*false", aurora_tf)
    assert "0.0.0.0/0" not in aurora_tf

    redis_tf = (MODULES_DIR / "elasticache-redis" / "main.tf").read_text(encoding="utf-8")
    assert re.search(r"transit_encryption_enabled\s*=\s*true", redis_tf)
    assert re.search(r"at_rest_encryption_enabled\s*=\s*true", redis_tf)
    assert re.search(r"multi_az_enabled\s*=\s*true", redis_tf)
    assert re.search(r"automatic_failover_enabled\s*=\s*true", redis_tf)
    assert "0.0.0.0/0" not in redis_tf

    irsa_tf = (MODULES_DIR / "irsa" / "main.tf").read_text(encoding="utf-8")
    assert "sts:AssumeRoleWithWebIdentity" in irsa_tf
    assert "system:serviceaccount:${var.pvs_namespace}:${var.pvs_service_account_name}" in irsa_tf
    assert '"bedrock:InvokeModel"' in irsa_tf
    assert '"bedrock:InvokeModelWithResponseStream"' in irsa_tf
    assert '"bedrock:*"' not in irsa_tf
    assert '"secretsmanager:GetSecretValue"' in irsa_tf

    eso_tf = (MODULES_DIR / "eso-bootstrap" / "main.tf").read_text(encoding="utf-8")
    assert re.search(r'"pod-security\.kubernetes\.io/enforce"\s*=\s*"restricted"', eso_tf)
    assert "kubernetes_runtime_class_v1" in eso_tf
    assert re.search(r'handler\s*=\s*"runsc"', eso_tf)
    assert "external-secrets" in eso_tf

    # Zero leaked secrets anywhere under deploy/terraform/ (both hybrid ML and regex pre-commit)
    detector = HybridSecretDetector()
    regex_detector = SecretDetector()
    for tf_file in sorted(TF_ROOT.rglob("*")):
        if tf_file.is_file():
            content = tf_file.read_text(encoding="utf-8")
            findings = detector.detect(content)
            assert findings == [], f"Unexpected secret finding in {tf_file}: {findings}"
            regex_findings = regex_detector.find_secrets(content)
            assert regex_findings == [], f"Unexpected regex finding in {tf_file}: {regex_findings}"


@pytest.mark.unit
def test_terraform_outputs_match_helm_eks_profile_and_ci_job_exists() -> None:
    """Terraform outputs align with Helm values-eks-production.yaml and CI validates Terraform."""
    eks_values = yaml.safe_load(
        (
            REPO_ROOT / "deploy" / "helm" / "product-value-system" / "values-eks-production.yaml"
        ).read_text(encoding="utf-8")
    )
    outputs_tf = (ENV_DIR / "outputs.tf").read_text(encoding="utf-8")
    eso_vars = (MODULES_DIR / "eso-bootstrap" / "variables.tf").read_text(encoding="utf-8")

    assert eks_values["secrets"]["existingSecret"] in eso_vars
    assert 'output "helm_override_values_yaml"' in outputs_tf
    assert "modelProvider: bedrock" in outputs_tf
    assert 'allowDevLogin: "false"' in outputs_tf

    ci_cfg = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    assert "terraform-validate" in ci_cfg["jobs"]
    tf_job_text = json.dumps(ci_cfg["jobs"]["terraform-validate"])
    assert "terraform fmt -check" in tf_job_text
    assert "terraform validate" in tf_job_text
