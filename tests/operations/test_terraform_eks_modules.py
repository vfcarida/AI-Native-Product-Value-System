"""Automated structure, security posture, observability, OIDC CD, and Helm parity tests."""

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
OIDC_ENV_DIR = TF_ROOT / "environments" / "github-oidc-bootstrap"
TF_CD_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "terraform-eks-cd.yml"


@pytest.mark.unit
def test_terraform_modules_and_eks_production_stack_complete_and_balanced() -> None:
    """All 8 AWS EKS/Observability/OIDC modules and both root stacks exist with balanced HCL."""
    expected_modules = (
        "vpc-privatelink",
        "eks",
        "aurora-pgvector",
        "elasticache-redis",
        "irsa",
        "eso-bootstrap",
        "observability-eks",
        "github-oidc",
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

    for fname in (
        "versions.tf",
        "providers.tf",
        "variables.tf",
        "main.tf",
        "outputs.tf",
        "terraform.tfvars.example",
    ):
        assert (OIDC_ENV_DIR / fname).is_file(), f"Missing github-oidc-bootstrap/{fname}"

    assert (TF_ROOT / "README.md").is_file()
    assert 'backend "s3" {}' in (ENV_DIR / "versions.tf").read_text(encoding="utf-8")

    # Check balanced braces across all .tf files
    tf_files = sorted(TF_ROOT.rglob("*.tf"))
    assert len(tf_files) >= 34
    for tf_file in tf_files:
        text = tf_file.read_text(encoding="utf-8")
        assert text.count("{") == text.count("}"), f"Unbalanced braces in {tf_file}"


@pytest.mark.unit
def test_terraform_enforces_security_observability_and_zero_secrets() -> None:
    """Verify defense-in-depth security & observability invariants across all 8 modules."""
    vpc_tf = (MODULES_DIR / "vpc-privatelink" / "main.tf").read_text(encoding="utf-8")
    assert "bedrock-runtime" in vpc_tf
    assert "private_dns_enabled = true" in vpc_tf
    assert 'vpc_endpoint_type   = "Interface"' in vpc_tf
    assert "aws_flow_log" in vpc_tf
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

    # Observability: kube-prometheus-stack, OTel Collector, Tempo, NetworkPolicy & KMS secret
    obs_tf = (MODULES_DIR / "observability-eks" / "main.tf").read_text(encoding="utf-8")
    assert "kube-prometheus-stack" in obs_tf
    assert "opentelemetry-collector" in obs_tf
    assert "serviceMonitorSelectorNilUsesHelmValues" in obs_tf
    assert "ruleSelectorNilUsesHelmValues" in obs_tf
    assert 'searchNamespace = "ALL"' in obs_tf
    assert 'fullnameOverride = "otel-collector"' in obs_tf
    assert "kubernetes_network_policy_v1" in obs_tf
    assert "aws_secretsmanager_secret" in obs_tf
    assert "allow_sign_up = false" in obs_tf
    assert 'enabled = false' in obs_tf  # auth.anonymous disabled
    assert "pvs-eks-otel-genai-dashboard" in obs_tf

    # GitHub OIDC module: separated plan (ReadOnly) & apply (environment-locked) roles
    oidc_tf = (MODULES_DIR / "github-oidc" / "main.tf").read_text(encoding="utf-8")
    assert "token.actions.githubusercontent.com" in oidc_tf
    assert "policy/ReadOnlyAccess" in oidc_tf
    assert "repo:${local.repo_slug}:environment:${var.github_apply_environment}" in oidc_tf
    assert "permissions_boundary" in oidc_tf

    bootstrap_tf = (OIDC_ENV_DIR / "main.tf").read_text(encoding="utf-8")
    assert "block_public_acls" in bootstrap_tf
    assert "aws:SecureTransport" in bootstrap_tf
    assert "point_in_time_recovery" in bootstrap_tf
    assert "enable_key_rotation" in bootstrap_tf

    # Zero leaked secrets anywhere under deploy/terraform/ or terraform-eks-cd.yml
    detector = HybridSecretDetector()
    regex_detector = SecretDetector()
    scan_targets = [*sorted(TF_ROOT.rglob("*")), TF_CD_WORKFLOW]
    for tf_file in scan_targets:
        if tf_file.is_file():
            content = tf_file.read_text(encoding="utf-8")
            findings = detector.detect(content)
            assert findings == [], f"Unexpected secret finding in {tf_file}: {findings}"
            regex_findings = regex_detector.find_secrets(content)
            assert regex_findings == [], f"Unexpected regex finding in {tf_file}: {regex_findings}"


@pytest.mark.unit
def test_terraform_outputs_match_helm_eks_profile_and_ci_job_exists() -> None:
    """Terraform outputs align with Helm values-eks-production.yaml and CI validates both stacks."""
    eks_values = yaml.safe_load(
        (
            REPO_ROOT / "deploy" / "helm" / "product-value-system" / "values-eks-production.yaml"
        ).read_text(encoding="utf-8")
    )
    outputs_tf = (ENV_DIR / "outputs.tf").read_text(encoding="utf-8")
    eso_vars = (MODULES_DIR / "eso-bootstrap" / "variables.tf").read_text(encoding="utf-8")
    obs_outputs = (MODULES_DIR / "observability-eks" / "outputs.tf").read_text(encoding="utf-8")

    assert eks_values["secrets"]["existingSecret"] in eso_vars
    assert eks_values["grafanaDashboards"]["enabled"] is True
    assert eks_values["serviceMonitor"]["enabled"] is True
    assert eks_values["slo"]["enabled"] is True
    assert "otel-collector.observability.svc.cluster.local:4317" == (
        eks_values["config"]["otelExporterOtlpEndpoint"].replace("http://", "")
    )
    assert "otel-collector.${var.observability_namespace}.svc.cluster.local:4317" in obs_outputs
    assert 'output "helm_override_values_yaml"' in outputs_tf
    assert 'output "otel_collector_grpc_endpoint"' in outputs_tf
    assert 'output "grafana_admin_secret_arn"' in outputs_tf
    assert "modelProvider: bedrock" in outputs_tf
    assert 'allowDevLogin: "false"' in outputs_tf
    assert "grafanaDashboards:" in outputs_tf

    ci_cfg = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    assert "terraform-validate" in ci_cfg["jobs"]
    tf_job_text = json.dumps(ci_cfg["jobs"]["terraform-validate"])
    assert "terraform fmt -check" in tf_job_text
    assert "terraform validate" in tf_job_text
    assert "github-oidc-bootstrap" in tf_job_text


@pytest.mark.unit
def test_terraform_eks_cd_workflow_enforces_oidc_manual_approval_and_sha_pinning() -> None:
    """Terraform CD uses OIDC, SHA-pinned actions, plan SHA-256 verification & manual approval."""
    assert TF_CD_WORKFLOW.is_file(), "Missing .github/workflows/terraform-eks-cd.yml"
    raw = TF_CD_WORKFLOW.read_text(encoding="utf-8")
    wf = yaml.safe_load(raw)

    # Zero static AWS credentials in workflow
    assert "AWS_ACCESS_KEY_ID" not in raw
    assert "AWS_SECRET_ACCESS_KEY" not in raw

    # Strict serialized concurrency (never cancel an active terraform apply)
    assert wf["concurrency"]["cancel-in-progress"] is False
    assert wf["permissions"] == {"contents": "read"}

    jobs = wf["jobs"]
    expected_jobs = (
        "terraform-validate",
        "terraform-plan",
        "terraform-apply",
        "verify-observability",
    )
    for job_name in expected_jobs:
        assert job_name in jobs, f"Missing job {job_name!r} in terraform-eks-cd.yml"

    # OIDC id-token: write only on jobs authenticating to AWS
    assert "id-token" not in (jobs["terraform-validate"].get("permissions") or {})
    assert jobs["terraform-plan"]["permissions"]["id-token"] == "write"
    assert jobs["terraform-apply"]["permissions"]["id-token"] == "write"

    # Separation of duties: Plan role != Apply role, Apply gated by protected GitHub Environment
    plan_text = json.dumps(jobs["terraform-plan"])
    apply_text = json.dumps(jobs["terraform-apply"])
    assert "AWS_TERRAFORM_PLAN_ROLE_ARN" in plan_text
    assert "AWS_TERRAFORM_APPLY_ROLE_ARN" not in plan_text
    assert "AWS_TERRAFORM_APPLY_ROLE_ARN" in apply_text
    assert jobs["terraform-apply"]["environment"]["name"] == "eks-production"
    assert jobs["terraform-apply"]["needs"] == ["terraform-plan"]
    assert "pull_request" not in str(jobs["terraform-apply"]["if"])

    # Tamper-proof SHA-256 plan verification & freeze calendar enforcement
    assert "sha256sum tfplan.binary" in plan_text
    assert "sha256sum tfplan.binary" in apply_text
    assert "scripts/deployment/check-freeze.sh" in apply_text

    # Every `uses:` action must be pinned to an immutable 40-char commit SHA
    uses_lines = re.findall(r"uses:\s*([^\s#]+)", raw)
    assert len(uses_lines) >= 10
    sha_pin_re = re.compile(r"^[^@]+@[0-9a-f]{40}$")
    for action_ref in uses_lines:
        assert sha_pin_re.match(action_ref), f"Unpinned GitHub Action: {action_ref}"
