"""Offline structural integrity tests for W2-04 deployment IaC, workflows, scripts, and docs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TF_DIR = REPO_ROOT / "infrastructure" / "terraform"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
RUNBOOKS_DIR = REPO_ROOT / "docs" / "runbooks" / "deployment"
DEPLOYMENT_GUIDE = REPO_ROOT / "docs" / "DEPLOYMENT.md"

EXPECTED_TF_FILES = (
    "backend.tf",
    "variables.tf",
    "main.tf",
    "vpc.tf",
    "ecs.tf",
    "rds.tf",
    "elasticache.tf",
    "s3.tf",
    "iam.tf",
    "cloudwatch.tf",
    "outputs.tf",
)

EXPECTED_IC1_OUTPUTS = (
    "vpc_id",
    "public_subnet_ids",
    "private_subnet_ids",
    "isolated_subnet_ids",
    "ecs_cluster_name",
    "ecs_service_name",
    "task_definition_arn",
    "migration_task_definition_arn",
    "ecr_repository_url",
    "load_balancer_dns",
    "rds_endpoint",
    "rds_port",
    "rds_database_name",
    "redis_endpoint",
    "redis_port",
    "s3_bucket_logs",
    "s3_bucket_datasets",
    "s3_bucket_audit",
    "sns_alerts_topic_arn",
    "cloudwatch_dashboard_name",
)

EXPECTED_RUNBOOKS = (
    "01-initial-deployment.md",
    "02-upgrade-deployment.md",
    "03-rollback-deployment.md",
    "04-disaster-recovery.md",
    "05-scaling.md",
    "06-security-hardening.md",
    "monitoring-setup.md",
    "troubleshooting.md",
)

EXPECTED_WORKFLOWS = (
    "infrastructure.yml",
    "deploy.yml",
    "rollback.yml",
    "backup.yml",
)

pytestmark = [pytest.mark.unit]


def _strip_hcl_comments_and_strings(source: str) -> str:
    """Remove HCL single-line comments and quoted string literals for delimiter balance checks."""
    out: list[str] = []
    i = 0
    n = len(source)
    in_str = False
    while i < n:
        ch = source[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == "#" or (ch == "/" and i + 1 < n and source[i + 1] == "/"):
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        out.append(ch)
        i += 1
    assert not in_str, "Unterminated double-quoted string literal in HCL file"
    return "".join(out)


def test_terraform_files_exist_with_balanced_delimiters_and_loc_budget() -> None:
    """All 11 ECS Terraform files exist, stay syntactically balanced, and exceed 1,500 LOC."""
    total_lines = 0
    for name in EXPECTED_TF_FILES:
        path = TF_DIR / name
        assert path.is_file(), f"Missing Terraform file: {path}"
        content = path.read_text(encoding="utf-8")
        total_lines += len(content.splitlines())
        stripped = _strip_hcl_comments_and_strings(content)
        for opener, closer in (("{", "}"), ("[", "]"), ("(", ")")):
            assert stripped.count(opener) == stripped.count(closer), (
                f"{name}: unbalanced {opener}/{closer} count "
                f"({stripped.count(opener)} vs {stripped.count(closer)})"
            )
    assert total_lines >= 1500, f"Expected >=1500 Terraform LOC, got {total_lines}"
    assert (TF_DIR / "terraform.tfvars.example").is_file()
    assert (TF_DIR / "backend.hcl.example").is_file()
    assert (TF_DIR / "tests" / "terraform_test.go").is_file()


def test_terraform_hardening_and_dockerfile_alignment() -> None:
    """Terraform ECS/RDS/Redis/S3/CloudWatch definitions match Dockerfile and security baselines."""
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "EXPOSE 8000" in dockerfile

    variables = (TF_DIR / "variables.tf").read_text(encoding="utf-8")
    ecs = (TF_DIR / "ecs.tf").read_text(encoding="utf-8")
    rds = (TF_DIR / "rds.tf").read_text(encoding="utf-8")
    redis = (TF_DIR / "elasticache.tf").read_text(encoding="utf-8")
    s3 = (TF_DIR / "s3.tf").read_text(encoding="utf-8")
    vpc = (TF_DIR / "vpc.tf").read_text(encoding="utf-8")
    cw = (TF_DIR / "cloudwatch.tf").read_text(encoding="utf-8")
    outputs = (TF_DIR / "outputs.tf").read_text(encoding="utf-8")

    # Container alignment (port 8000, UID 10001, read-only rootfs, Python healthcheck without curl)
    assert re.search(r'variable "container_port"[\s\S]*?default\s*=\s*8000', variables)
    assert 'user                   = "10001:10001"' in ecs
    assert "readonlyRootFilesystem = true" in ecs
    assert "urllib.request.urlopen" in ecs
    assert "curl -f" not in ecs
    assert "deployment_circuit_breaker" in ecs
    assert "deployment_configuration {" not in ecs  # invalid attribute in hashicorp/aws
    assert "ELBSecurityPolicy-TLS13-1-2-2021-06" in ecs

    # Network & data encryption hardening
    assert 'resource "aws_default_security_group" "lockdown"' in vpc
    assert 'resource "aws_flow_log" "vpc"' in vpc
    assert "manage_master_user_password   = true" in rds
    assert 'name  = "rds.force_ssl"' in rds
    assert "publicly_accessible    = false" in rds
    assert "transit_encryption_enabled = true" in redis
    assert "at_rest_encryption_enabled = true" in redis
    assert "force_delete" not in s3
    assert s3.count("DenyInsecureTransport") == 3

    # Monitoring baseline: >= 10 CloudWatch metric alarms (12 provisioned) + dashboard + budget
    alarm_count = len(re.findall(r'^resource "aws_cloudwatch_metric_alarm" ', cw, flags=re.M))
    assert alarm_count >= 12, f"Expected >=12 CloudWatch alarms, found {alarm_count}"
    assert 'resource "aws_cloudwatch_dashboard" "main"' in cw
    assert 'resource "aws_budgets_budget" "monthly"' in cw

    # IC1 outputs completeness
    declared_outputs = set(re.findall(r'^output "([^"]+)"', outputs, flags=re.M))
    missing = set(EXPECTED_IC1_OUTPUTS) - declared_outputs
    assert not missing, f"Missing IC1 Terraform outputs: {sorted(missing)}"


def test_deployment_workflows_use_oidc_and_valid_yaml() -> None:
    """All 4 ECS CI/CD workflows parse as valid YAML, use GitHub OIDC, and avoid static AWS keys."""
    for name in EXPECTED_WORKFLOWS:
        path = WORKFLOWS_DIR / name
        assert path.is_file(), f"Missing workflow: {path}"
        raw = path.read_text(encoding="utf-8")
        doc = yaml.safe_load(raw)
        assert isinstance(doc, dict) and "jobs" in doc and doc["jobs"]
        assert "permissions" in doc, f"{name}: missing top-level least-privilege permissions"
        assert "id-token: write" in raw, f"{name}: must authenticate to AWS via GitHub OIDC"
        assert "aws-actions/configure-aws-credentials@" in raw
        assert "AWS_SECRET_ACCESS_KEY" not in raw, f"{name}: do not rely on static AWS keys"
        assert "@master" not in raw, f"{name}: do not pin GitHub Actions to mutable @master"


def test_helper_bash_scripts_strict_mode() -> None:
    """Operational bash helper scripts enforce strict mode (set -euo pipefail)."""
    for script_name in ("setup-terraform-backend.sh", "validate-cis-benchmark.sh"):
        path = REPO_ROOT / "scripts" / script_name
        assert path.is_file(), f"Missing script: {path}"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("#!/usr/bin/env bash\n")
        assert "set -euo pipefail" in text


def test_deployment_docs_completeness_and_accuracy() -> None:
    """Deployment guide + 8 runbooks exceed 7,000 words with 20+ troubleshooting items."""
    assert DEPLOYMENT_GUIDE.is_file()
    docs = [DEPLOYMENT_GUIDE, *(RUNBOOKS_DIR / name for name in EXPECTED_RUNBOOKS)]

    total_words = 0
    for path in docs:
        assert path.is_file(), f"Missing runbook: {path}"
        text = path.read_text(encoding="utf-8")
        total_words += len(text.split())
        assert "/api/v1/calculate" not in text, (
            f"{path.name}: references fictional /api/v1/calculate route instead of real endpoints"
        )

    assert total_words >= 7000, f"Expected >=7000 documentation words, got {total_words}"

    guide_text = DEPLOYMENT_GUIDE.read_text(encoding="utf-8")
    for route in ("/health/live", "/health/ready", "8000"):
        assert route in guide_text

    ts_text = (RUNBOOKS_DIR / "troubleshooting.md").read_text(encoding="utf-8")
    issues = re.findall(r"^### Issue \d+ ", ts_text, flags=re.M)
    assert len(issues) >= 20, f"Expected >=20 troubleshooting issues, found {len(issues)}"
