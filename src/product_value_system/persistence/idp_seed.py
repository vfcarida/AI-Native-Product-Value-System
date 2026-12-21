"""Rich out-of-the-box AI Software Factory seed fixtures for the Agentic IDP (Wave 12).

Idempotently populates a tenant workspace on first visit with Blueprints, connected
Software Catalog Entities, Maturity Scorecards, Engineering Campaigns, Self-Service Actions,
Visual DAG Automations, Persona Dashboards, and Ocean-style Exporters.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from product_value_system.persistence.idp_models import (
    AutomationRecord,
    BlueprintRecord,
    CampaignRecord,
    CatalogEntityRecord,
    DashboardRecord,
    IntegrationRecord,
    ScorecardRecord,
    SelfServiceActionRecord,
)


def _seed_blueprints(tenant_id: str) -> list[BlueprintRecord]:
    return [
        BlueprintRecord(
            blueprint_id="service",
            tenant_id=tenant_id,
            title="Microservice",
            icon="server",
            description="Production or staging service tracked with ownership, SLOs, and posture.",
            schema={
                "properties": {
                    "lifecycle": {
                        "type": "string",
                        "enum": ["production", "staging", "beta", "deprecated"],
                    },
                    "tier": {"type": "string", "enum": ["tier-1", "tier-2", "tier-3"]},
                    "language": {"type": "string", "enum": ["python", "typescript", "go", "rust"]},
                    "replicas": {"type": "number"},
                    "memory_mb": {"type": "number"},
                    "has_readme": {"type": "boolean"},
                    "has_oncall": {"type": "boolean"},
                    "has_slo": {"type": "boolean"},
                    "critical_vulns": {"type": "number"},
                    "test_coverage_pct": {"type": "number"},
                    "repo_url": {"type": "string", "format": "url"},
                    "db_password": {"type": "string", "sensitive": True},
                },
                "required": ["lifecycle", "tier", "language"],
            },
            relations={
                "environment": {"target": "environment", "title": "Deployed In", "many": False},
                "depends_on": {
                    "target": "cloud_resource",
                    "title": "Cloud Resources",
                    "many": True,
                },
                "repository": {"target": "repository", "title": "Source Repo", "many": False},
            },
            mirror_properties={
                "env_region": {
                    "title": "Environment Region",
                    "relation": "environment",
                    "property": "region",
                },
                "env_cluster": {
                    "title": "Target Environment",
                    "relation": "environment",
                    "property": "stage",
                },
            },
            calculation_properties={
                "memory_gb": {
                    "title": "Memory (GB)",
                    "expression": "memory_mb / 1024",
                    "unit": "GB",
                },
                "is_tier1_prod": {
                    "title": "Mission Critical",
                    "expression": "tier == 'tier-1' and lifecycle == 'production'",
                },
            },
            aggregation_properties={
                "cloud_dependencies_count": {
                    "title": "Cloud Dependencies",
                    "relation": "depends_on",
                    "operation": "count",
                }
            },
            permissions={
                "read": ["viewer", "developer", "approver", "appsec", "admin", "platform_admin"],
                "write": ["developer", "approver", "admin", "platform_admin"],
                "delete": ["admin", "platform_admin"],
                "hidden_properties_by_role": {
                    "viewer": ["db_password"],
                    "developer": ["db_password"],
                },
            },
        ),
        BlueprintRecord(
            blueprint_id="environment",
            tenant_id=tenant_id,
            title="Environment",
            icon="cloud",
            description=(
                "Production, staging, or ephemeral PR preview environment with optional TTL."
            ),
            schema={
                "properties": {
                    "stage": {"type": "string", "enum": ["production", "staging", "ephemeral"]},
                    "region": {"type": "string"},
                    "monthly_cost_usd": {"type": "number"},
                    "is_ephemeral": {"type": "boolean"},
                },
                "required": ["stage", "region"],
            },
            relations={
                "cluster": {"target": "k8s_cluster", "title": "Kubernetes Cluster", "many": False}
            },
        ),
        BlueprintRecord(
            blueprint_id="ai_agent",
            tenant_id=tenant_id,
            title="AI Agent",
            icon="bot",
            description=(
                "Governed autonomous engineering or product AI agent & skill registry entry."
            ),
            schema={
                "properties": {
                    "model_tier": {
                        "type": "string",
                        "enum": ["claude-sonnet-4-5", "claude-opus-4-5", "gpt-4o", "gemini-2.5"],
                    },
                    "sandbox_mode": {"type": "string", "enum": ["gvisor", "readonly", "standard"]},
                    "has_cedar_policy": {"type": "boolean"},
                    "has_budget_cap": {"type": "boolean"},
                    "monthly_budget_usd": {"type": "number"},
                    "api_key": {"type": "string", "sensitive": True},
                },
                "required": ["model_tier", "sandbox_mode"],
            },
            relations={
                "repository": {"target": "repository", "title": "Operates On Repo", "many": True}
            },
            permissions={
                "read": ["viewer", "developer", "approver", "appsec", "admin", "platform_admin"],
                "write": ["approver", "appsec", "admin", "platform_admin"],
                "delete": ["platform_admin"],
                "hidden_properties_by_role": {
                    "viewer": ["api_key"],
                    "developer": ["api_key"],
                },
            },
        ),
        BlueprintRecord(
            blueprint_id="cloud_resource",
            tenant_id=tenant_id,
            title="Cloud Resource",
            icon="database",
            description="Managed database, Redis cache, S3 bucket, or event queue.",
            schema={
                "properties": {
                    "kind": {"type": "string", "enum": ["postgres", "redis", "s3", "sqs", "kafka"]},
                    "encrypted_at_rest": {"type": "boolean"},
                    "backup_enabled": {"type": "boolean"},
                    "monthly_cost_usd": {"type": "number"},
                },
                "required": ["kind"],
            },
            relations={
                "environment": {"target": "environment", "title": "Environment", "many": False}
            },
        ),
        BlueprintRecord(
            blueprint_id="k8s_cluster",
            tenant_id=tenant_id,
            title="Kubernetes Cluster",
            icon="cpu",
            description="EKS/GKE cluster running production services and gVisor agent sandboxes.",
            schema={
                "properties": {
                    "version": {"type": "string"},
                    "gvisor_enabled": {"type": "boolean"},
                    "node_count": {"type": "number"},
                    "region": {"type": "string"},
                },
                "required": ["version", "region"],
            },
        ),
        BlueprintRecord(
            blueprint_id="repository",
            tenant_id=tenant_id,
            title="Git Repository",
            icon="git-branch",
            description="Source repository with AGENTS.md, CI pipelines, and branch protection.",
            schema={
                "properties": {
                    "default_branch": {"type": "string"},
                    "has_agents_md": {"type": "boolean"},
                    "has_factory_yaml": {"type": "boolean"},
                    "branch_protection": {"type": "boolean"},
                    "agent_readiness_score": {"type": "number"},
                    "agent_readiness_level": {"type": "string"},
                    "open_prs": {"type": "number"},
                },
                "required": ["default_branch"],
            },
        ),
    ]


def _seed_entities(tenant_id: str) -> list[CatalogEntityRecord]:
    ttl_soon = (datetime.now(UTC) + timedelta(hours=18)).isoformat()
    ttl_expired = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    return [
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:k8s_cluster:prod-eks-us-east",
            tenant_id=tenant_id,
            blueprint_id="k8s_cluster",
            identifier="prod-eks-us-east",
            title="Production EKS (us-east-1)",
            team="platform-infra",
            properties={
                "version": "1.31",
                "gvisor_enabled": True,
                "node_count": 18,
                "region": "us-east-1",
            },
            docs_markdown=(
                "# Production EKS Cluster\n\nRuns gVisor (`runsc`) RuntimeClass for AI sandboxes."
            ),
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:environment:prod-us-east",
            tenant_id=tenant_id,
            blueprint_id="environment",
            identifier="prod-us-east",
            title="Production US-East",
            team="platform-infra",
            properties={
                "stage": "production",
                "region": "us-east-1",
                "monthly_cost_usd": 4820.0,
                "is_ephemeral": False,
            },
            relations={"cluster": "prod-eks-us-east"},
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:environment:ephemeral-pr-412",
            tenant_id=tenant_id,
            blueprint_id="environment",
            identifier="ephemeral-pr-412",
            title="Preview Env PR #412 (Pix Retry)",
            team="payments-core",
            properties={
                "stage": "ephemeral",
                "region": "us-east-1",
                "monthly_cost_usd": 42.0,
                "is_ephemeral": True,
            },
            relations={"cluster": "prod-eks-us-east"},
            ttl_expires_at=ttl_soon,
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:environment:ephemeral-pr-389-stale",
            tenant_id=tenant_id,
            blueprint_id="environment",
            identifier="ephemeral-pr-389-stale",
            title="Stale Preview Env PR #389",
            team="growth-checkout",
            properties={
                "stage": "ephemeral",
                "region": "us-east-1",
                "monthly_cost_usd": 38.0,
                "is_ephemeral": True,
            },
            relations={"cluster": "prod-eks-us-east"},
            ttl_expires_at=ttl_expired,
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:cloud_resource:payments-postgres",
            tenant_id=tenant_id,
            blueprint_id="cloud_resource",
            identifier="payments-postgres",
            title="Payments Aurora PostgreSQL",
            team="payments-core",
            properties={
                "kind": "postgres",
                "encrypted_at_rest": True,
                "backup_enabled": True,
                "monthly_cost_usd": 920.0,
            },
            relations={"environment": "prod-us-east"},
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:cloud_resource:fraud-redis",
            tenant_id=tenant_id,
            blueprint_id="cloud_resource",
            identifier="fraud-redis",
            title="Fraud Feature Cache (Redis)",
            team="risk-fraud",
            properties={
                "kind": "redis",
                "encrypted_at_rest": True,
                "backup_enabled": False,
                "monthly_cost_usd": 310.0,
            },
            relations={"environment": "prod-us-east"},
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:repository:pvs-core-repo",
            tenant_id=tenant_id,
            blueprint_id="repository",
            identifier="pvs-core-repo",
            title="AI-Native Product Value System (Core Repo)",
            team="platform-infra",
            properties={
                "default_branch": "main",
                "has_agents_md": True,
                "has_factory_yaml": True,
                "branch_protection": True,
                "agent_readiness_score": 96,
                "agent_readiness_level": "L4_AUTONOMOUS",
                "open_prs": 3,
            },
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:service:payments-api",
            tenant_id=tenant_id,
            blueprint_id="service",
            identifier="payments-api",
            title="Payments & Pix Core API",
            team="payments-core",
            properties={
                "lifecycle": "production",
                "tier": "tier-1",
                "language": "python",
                "replicas": 6,
                "memory_mb": 4096,
                "has_readme": True,
                "has_oncall": True,
                "has_slo": True,
                "critical_vulns": 0,
                "test_coverage_pct": 91,
                "repo_url": "https://github.com/vfcarida/AI-Native-Product-Value-System",
                "db_password": "vault://payments/prod/db_password",
            },
            relations={
                "environment": "prod-us-east",
                "depends_on": ["payments-postgres", "fraud-redis"],
                "repository": "pvs-core-repo",
            },
            docs_markdown=(
                "# Payments & Pix Core API\n\n"
                "## Architecture & Runbook\n"
                "- **Tier**: Tier-1 (Dual HITL Quorum: Tech Lead + AppSec)\n"
                "- **SLO**: 99.95% availability, p95 < 250ms\n"
                "- **Rollback**: Use Day-2 Action `Trigger Incident Rollback` from this page.\n"
            ),
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:service:fraud-scoring-service",
            tenant_id=tenant_id,
            blueprint_id="service",
            identifier="fraud-scoring-service",
            title="Real-Time Fraud Scoring Service",
            team="risk-fraud",
            properties={
                "lifecycle": "production",
                "tier": "tier-1",
                "language": "python",
                "replicas": 4,
                "memory_mb": 2048,
                "has_readme": True,
                "has_oncall": True,
                "has_slo": False,
                "critical_vulns": 1,
                "test_coverage_pct": 74,
                "repo_url": "https://github.com/vfcarida/AI-Native-Product-Value-System",
            },
            relations={
                "environment": "prod-us-east",
                "depends_on": ["fraud-redis"],
                "repository": "pvs-core-repo",
            },
            docs_markdown=(
                "# Real-Time Fraud Scoring\n\n"
                "Missing formal SLO definition and has 1 critical CVE open."
            ),
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:service:checkout-web",
            tenant_id=tenant_id,
            blueprint_id="service",
            identifier="checkout-web",
            title="Checkout Web Experience",
            team="growth-checkout",
            properties={
                "lifecycle": "beta",
                "tier": "tier-2",
                "language": "typescript",
                "replicas": 3,
                "memory_mb": 1024,
                "has_readme": True,
                "has_oncall": False,
                "has_slo": False,
                "critical_vulns": 0,
                "test_coverage_pct": 68,
            },
            relations={
                "environment": "ephemeral-pr-412",
                "depends_on": [],
                "repository": "pvs-core-repo",
            },
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:ai_agent:blueprint-build-agent",
            tenant_id=tenant_id,
            blueprint_id="ai_agent",
            identifier="blueprint-build-agent",
            title="Autonomous Build Blueprint Agent",
            team="platform-infra",
            properties={
                "model_tier": "claude-sonnet-4-5",
                "sandbox_mode": "gvisor",
                "has_cedar_policy": True,
                "has_budget_cap": True,
                "monthly_budget_usd": 450.0,
                "api_key": "vault://agents/anthropic/key",
            },
            relations={"repository": ["pvs-core-repo"]},
        ),
        CatalogEntityRecord(
            entity_id=f"{tenant_id}:ai_agent:review-harness-agent",
            tenant_id=tenant_id,
            blueprint_id="ai_agent",
            identifier="review-harness-agent",
            title="Read-Only 5-Tool Review Agent",
            team="platform-infra",
            properties={
                "model_tier": "claude-opus-4-5",
                "sandbox_mode": "readonly",
                "has_cedar_policy": True,
                "has_budget_cap": True,
                "monthly_budget_usd": 300.0,
            },
            relations={"repository": ["pvs-core-repo"]},
        ),
    ]


def _seed_scorecards_and_campaigns(
    tenant_id: str,
) -> tuple[list[ScorecardRecord], list[CampaignRecord]]:
    due_30d = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
    due_14d = (datetime.now(UTC) + timedelta(days=14)).date().isoformat()
    scorecards = [
        ScorecardRecord(
            scorecard_id="prod-readiness",
            tenant_id=tenant_id,
            blueprint_id="service",
            title="Production Readiness",
            description=(
                "Ensures every service has documentation, on-call, SLOs, and >=80% coverage."
            ),
            levels=[
                {"name": "Basic", "color": "slate"},
                {"name": "Bronze", "color": "amber"},
                {"name": "Silver", "color": "sky"},
                {"name": "Gold", "color": "emerald"},
            ],
            rules=[
                {
                    "id": "has_readme",
                    "title": "Has README & Runbook",
                    "level": "Bronze",
                    "property": "has_readme",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "has_oncall",
                    "title": "On-Call Rotation Configured",
                    "level": "Silver",
                    "property": "has_oncall",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "zero_critical_vulns",
                    "title": "Zero Critical Vulnerabilities",
                    "level": "Silver",
                    "property": "critical_vulns",
                    "operator": "equals",
                    "value": 0,
                },
                {
                    "id": "has_slo",
                    "title": "SLO & Error Budget Defined",
                    "level": "Gold",
                    "property": "has_slo",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "coverage_80",
                    "title": "Test Coverage >= 80%",
                    "level": "Gold",
                    "property": "test_coverage_pct",
                    "operator": "gte",
                    "value": 80,
                },
            ],
        ),
        ScorecardRecord(
            scorecard_id="ai-agent-governance",
            tenant_id=tenant_id,
            blueprint_id="ai_agent",
            title="AI Agent Governance",
            description=(
                "Validates Cedar Policy enforcement, FinOps budget cap, and hardened sandboxes."
            ),
            levels=[
                {"name": "Basic", "color": "slate"},
                {"name": "Bronze", "color": "amber"},
                {"name": "Silver", "color": "sky"},
                {"name": "Gold", "color": "emerald"},
            ],
            rules=[
                {
                    "id": "cedar_policy",
                    "title": "Cedar Policy Attached",
                    "level": "Bronze",
                    "property": "has_cedar_policy",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "budget_cap",
                    "title": "FinOps Hard Budget Cap Active",
                    "level": "Silver",
                    "property": "has_budget_cap",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "hardened_sandbox",
                    "title": "Hardened Isolation (gVisor or ReadOnly)",
                    "level": "Gold",
                    "property": "sandbox_mode",
                    "operator": "in",
                    "value": ["gvisor", "readonly"],
                },
            ],
        ),
        ScorecardRecord(
            scorecard_id="agent-readiness",
            tenant_id=tenant_id,
            blueprint_id="repository",
            title="Repository Agent Readiness (7 Pillars)",
            description=(
                "Grades repositories on AGENTS.md, factory.yaml, branch protection, and "
                "deterministic Agent Readiness score (>= 85 for Level 4 Autonomous)."
            ),
            levels=[
                {"name": "Basic", "color": "slate"},
                {"name": "Bronze", "color": "amber"},
                {"name": "Silver", "color": "sky"},
                {"name": "Gold", "color": "emerald"},
            ],
            rules=[
                {
                    "id": "has_agents_md",
                    "title": "Root AGENTS.md Contract Present",
                    "level": "Bronze",
                    "property": "has_agents_md",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "branch_protection",
                    "title": "Protected Main Branch & CI Gates",
                    "level": "Silver",
                    "property": "branch_protection",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "has_factory_yaml",
                    "title": "Open Factory Spec (factory.yaml)",
                    "level": "Silver",
                    "property": "has_factory_yaml",
                    "operator": "equals",
                    "value": True,
                },
                {
                    "id": "readiness_85",
                    "title": "Agent Readiness Score >= 85 (L4 Autonomous)",
                    "level": "Gold",
                    "property": "agent_readiness_score",
                    "operator": "gte",
                    "value": 85,
                },
            ],
        ),
    ]
    campaigns = [
        CampaignRecord(
            campaign_id="camp-q4-gold-readiness",
            tenant_id=tenant_id,
            title="Q4 Production Readiness — Reach Gold Tier",
            description=(
                "Eliminate critical CVEs, attach SLOs, and reach >= 80% coverage across services."
            ),
            blueprint_id="service",
            scorecard_id="prod-readiness",
            target_level="Gold",
            due_date=due_30d,
            owner_team="platform-infra",
            status="active",
        ),
        CampaignRecord(
            campaign_id="camp-agent-zero-trust",
            tenant_id=tenant_id,
            title="Zero-Trust AI Agent Compliance",
            description=(
                "Ensure 100% of registered AI agents run with Cedar policies and gVisor isolation."
            ),
            blueprint_id="ai_agent",
            scorecard_id="ai-agent-governance",
            target_level="Gold",
            due_date=due_14d,
            owner_team="appsec",
            status="active",
        ),
    ]
    return scorecards, campaigns


def _seed_actions(tenant_id: str) -> list[SelfServiceActionRecord]:
    return [
        SelfServiceActionRecord(
            action_id="act-scaffold-service",
            tenant_id=tenant_id,
            identifier="scaffold_microservice",
            title="Scaffold New Microservice",
            description=(
                "Bootstrap a Golden Path service in the Catalog and launch a governed PVS Run."
            ),
            icon="rocket",
            category="1. Feature Release Line",
            operation="create",
            blueprint_id="service",
            cta_label="Scaffold",
            input_schema={
                "properties": {
                    "identifier": {
                        "type": "string",
                        "title": "Service Slug (kebab-case)",
                        "required": True,
                    },
                    "title": {"type": "string", "title": "Display Name", "required": True},
                    "team": {
                        "type": "string",
                        "title": "Owning Squad",
                        "default": "payments-core",
                        "required": True,
                    },
                    "language": {
                        "type": "string",
                        "title": "Language",
                        "enum": ["python", "typescript", "go", "rust"],
                        "default": "python",
                        "required": True,
                    },
                    "tier": {
                        "type": "string",
                        "title": "Criticality Tier",
                        "enum": ["tier-1", "tier-2", "tier-3"],
                        "default": "tier-2",
                        "required": True,
                    },
                    "environment": {
                        "type": "entity",
                        "blueprint": "environment",
                        "title": "Target Environment",
                    },
                }
            },
            execution_backend="catalog_upsert",
            execution_config={"target_blueprint": "service", "launch_pvs_run": True},
            require_approval=False,
            allowed_roles=["developer", "approver", "admin", "platform_admin"],
        ),
        SelfServiceActionRecord(
            action_id="act-ephemeral-env",
            tenant_id=tenant_id,
            identifier="provision_ephemeral_env",
            title="Provision Ephemeral Preview Environment",
            description=(
                "Spin up an isolated preview environment with automatic TTL cleanup."
            ),
            icon="cloud",
            category="2. Cloud Provisioning Line",
            operation="create",
            blueprint_id="environment",
            cta_label="Provision",
            input_schema={
                "properties": {
                    "identifier": {"type": "string", "title": "Environment Slug", "required": True},
                    "title": {"type": "string", "title": "PR / Preview Name", "required": True},
                    "region": {
                        "type": "string",
                        "title": "AWS Region",
                        "enum": ["us-east-1", "eu-west-1", "sa-east-1"],
                        "default": "us-east-1",
                        "required": True,
                    },
                    "ttl_hours": {
                        "type": "number",
                        "title": "TTL (Hours — >72h requires approval)",
                        "default": 24,
                        "required": True,
                    },
                    "cluster": {
                        "type": "entity",
                        "blueprint": "k8s_cluster",
                        "title": "Kubernetes Cluster",
                    },
                }
            },
            execution_backend="catalog_upsert",
            execution_config={
                "target_blueprint": "environment",
                "approval_ttl_threshold_hours": 72,
            },
            require_approval=False,
            approver_roles=["approver", "platform_admin"],
            allowed_roles=["developer", "approver", "admin", "platform_admin"],
            ttl_hours=24,
        ),
        SelfServiceActionRecord(
            action_id="act-scale-replicas",
            tenant_id=tenant_id,
            identifier="scale_service_replicas",
            title="Scale Service Replicas (Day-2)",
            description=(
                "Safely adjust Kubernetes replica count on a Catalog Microservice with audit log."
            ),
            icon="sliders",
            category="2. Cloud Provisioning Line",
            operation="day-2",
            blueprint_id="service",
            cta_label="Scale",
            input_schema={
                "properties": {
                    "entity_identifier": {
                        "type": "entity",
                        "blueprint": "service",
                        "title": "Target Service",
                        "required": True,
                    },
                    "replicas": {
                        "type": "number",
                        "title": "Desired Replicas (1–20)",
                        "default": 4,
                        "required": True,
                    },
                    "reason": {"type": "string", "title": "Change Rationale", "required": True},
                }
            },
            execution_backend="catalog_patch",
            execution_config={"target_blueprint": "service", "patch_fields": ["replicas"]},
            require_approval=False,
            allowed_roles=["developer", "approver", "admin", "platform_admin"],
        ),
        SelfServiceActionRecord(
            action_id="act-incident-rollback",
            tenant_id=tenant_id,
            identifier="trigger_incident_rollback",
            title="Trigger Production Rollback (HITL Gated)",
            description=(
                "Roll back a degraded production service to the previous release with approval."
            ),
            icon="rotate-ccw",
            category="3. Incident Response Line",
            operation="day-2",
            blueprint_id="service",
            cta_label="Request Rollback",
            input_schema={
                "properties": {
                    "entity_identifier": {
                        "type": "entity",
                        "blueprint": "service",
                        "title": "Service to Roll Back",
                        "required": True,
                    },
                    "incident_id": {
                        "type": "string",
                        "title": "Incident / PagerDuty ID",
                        "required": True,
                    },
                    "justification": {
                        "type": "string",
                        "title": "Impact Summary",
                        "required": True,
                    },
                }
            },
            execution_backend="pvs_run",
            execution_config={"workflow": "incident_rollback"},
            require_approval=True,
            approver_roles=["approver", "appsec", "platform_admin"],
            allowed_roles=["developer", "approver", "appsec", "admin", "platform_admin"],
        ),
        SelfServiceActionRecord(
            action_id="act-register-agent",
            tenant_id=tenant_id,
            identifier="register_governed_ai_agent",
            title="Register Governed AI Agent",
            description=(
                "Onboard a new autonomous agent with mandatory Cedar Policy and FinOps cap."
            ),
            icon="bot",
            category="4. AgentOps Line",
            operation="create",
            blueprint_id="ai_agent",
            cta_label="Register Agent",
            input_schema={
                "properties": {
                    "identifier": {"type": "string", "title": "Agent Identifier", "required": True},
                    "title": {"type": "string", "title": "Agent Display Name", "required": True},
                    "model_tier": {
                        "type": "string",
                        "title": "Model Tier",
                        "enum": ["claude-sonnet-4-5", "claude-opus-4-5", "gpt-4o", "gemini-2.5"],
                        "default": "claude-sonnet-4-5",
                        "required": True,
                    },
                    "sandbox_mode": {
                        "type": "string",
                        "title": "Isolation Mode",
                        "enum": ["gvisor", "readonly", "standard"],
                        "default": "gvisor",
                        "required": True,
                    },
                    "monthly_budget_usd": {
                        "type": "number",
                        "title": "Monthly Budget Cap (USD)",
                        "default": 250,
                        "required": True,
                    },
                }
            },
            execution_backend="catalog_upsert",
            execution_config={"target_blueprint": "ai_agent"},
            require_approval=True,
            approver_roles=["appsec", "platform_admin"],
            allowed_roles=["developer", "approver", "appsec", "admin", "platform_admin"],
        ),
        SelfServiceActionRecord(
            action_id="act-delete-ephemeral",
            tenant_id=tenant_id,
            identifier="decommission_ephemeral_env",
            title="Decommission Ephemeral Environment",
            description=(
                "Destroy a temporary preview environment and remove it from the Catalog."
            ),
            icon="trash",
            category="2. Cloud Provisioning Line",
            operation="delete",
            blueprint_id="environment",
            cta_label="Destroy",
            input_schema={
                "properties": {
                    "entity_identifier": {
                        "type": "entity",
                        "blueprint": "environment",
                        "title": "Environment to Destroy",
                        "required": True,
                    },
                }
            },
            execution_backend="catalog_delete",
            execution_config={"target_blueprint": "environment"},
            require_approval=False,
            allowed_roles=["developer", "approver", "admin", "platform_admin"],
        ),
    ]


def _seed_automations_dashboards_integrations(
    tenant_id: str,
) -> tuple[list[AutomationRecord], list[DashboardRecord], list[IntegrationRecord]]:
    automations = [
        AutomationRecord(
            automation_id="auto-ttl-cleanup",
            tenant_id=tenant_id,
            title="Auto-Cleanup Expired Ephemeral Environments (TTL)",
            description=(
                "Detects ephemeral environments past ttl_expires_at and cleans up stale resources."
            ),
            enabled=True,
            trigger_type="ttl_expired",
            trigger_blueprint_id="environment",
            condition={"property": "is_ephemeral", "equals": True},
            dag_nodes=[
                {
                    "id": "n1",
                    "type": "trigger",
                    "label": "Trigger: TTL Expired (Environment)",
                    "x": 40,
                    "y": 110,
                },
                {
                    "id": "n2",
                    "type": "policy",
                    "label": "Check: is_ephemeral == true",
                    "x": 310,
                    "y": 110,
                },
                {
                    "id": "n3",
                    "type": "hitl",
                    "label": "HITL Grace Window (4h Timeout)",
                    "x": 580,
                    "y": 110,
                },
                {"id": "n4", "type": "action", "label": "Extend TTL (+24h)", "x": 870, "y": 30},
                {
                    "id": "n5",
                    "type": "action",
                    "label": "Auto-Destroy Environment",
                    "x": 870,
                    "y": 190,
                },
            ],
            dag_edges=[
                {"id": "e1", "source": "n1", "target": "n2", "label": "match"},
                {"id": "e2", "source": "n2", "target": "n3", "label": "ephemeral"},
                {"id": "e3", "source": "n3", "target": "n4", "label": "Approved Extend"},
                {"id": "e4", "source": "n3", "target": "n5", "label": "On Timeout / Destroy"},
            ],
            action_config={"operation": "cleanup_expired_ttl"},
        ),
        AutomationRecord(
            automation_id="auto-scorecard-guard",
            tenant_id=tenant_id,
            title="Scorecard Degradation Alert & Remediation Proposal",
            description=(
                "When a Tier-1 service drops below Silver, drafts an AI remediation Board card."
            ),
            enabled=True,
            trigger_type="scorecard_degraded",
            trigger_blueprint_id="service",
            condition={"scorecard_id": "prod-readiness", "below_level": "Silver"},
            dag_nodes=[
                {
                    "id": "n1",
                    "type": "trigger",
                    "label": "Trigger: Scorecard Degraded",
                    "x": 40,
                    "y": 110,
                },
                {
                    "id": "n2",
                    "type": "ai",
                    "label": "AI Triage: Analyze Failing Rules",
                    "x": 320,
                    "y": 110,
                },
                {
                    "id": "n3",
                    "type": "hitl",
                    "label": "Squad Lead Approval Gate",
                    "x": 600,
                    "y": 110,
                },
                {
                    "id": "n4",
                    "type": "action",
                    "label": "Create Delivery Board Card",
                    "x": 880,
                    "y": 40,
                },
                {
                    "id": "n5",
                    "type": "action",
                    "label": "Notify Slack #platform-alerts",
                    "x": 880,
                    "y": 180,
                },
            ],
            dag_edges=[
                {"id": "e1", "source": "n1", "target": "n2", "label": "evaluate"},
                {"id": "e2", "source": "n2", "target": "n3", "label": "remediation plan"},
                {"id": "e3", "source": "n3", "target": "n4", "label": "Approved"},
                {"id": "e4", "source": "n3", "target": "n5", "label": "Changes Requested"},
            ],
            action_config={"operation": "audit_alert", "channel": "#platform-alerts"},
        ),
        AutomationRecord(
            automation_id="auto-tier1-onboarding",
            tenant_id=tenant_id,
            title="New Tier-1 Service Onboarding Gate",
            description=(
                "Runs automatically on Tier-1 service creation to verify SLO and on-call setup."
            ),
            enabled=True,
            trigger_type="entity_created",
            trigger_blueprint_id="service",
            condition={"property": "tier", "equals": "tier-1"},
            dag_nodes=[
                {
                    "id": "n1",
                    "type": "trigger",
                    "label": "Trigger: Service Created",
                    "x": 40,
                    "y": 110,
                },
                {
                    "id": "n2",
                    "type": "policy",
                    "label": "Cedar Check: Tier-1 Policy",
                    "x": 320,
                    "y": 110,
                },
                {
                    "id": "n3",
                    "type": "action",
                    "label": "Evaluate Production Readiness",
                    "x": 620,
                    "y": 110,
                },
            ],
            dag_edges=[
                {"id": "e1", "source": "n1", "target": "n2", "label": "tier-1"},
                {"id": "e2", "source": "n2", "target": "n3", "label": "enforced"},
            ],
            action_config={"operation": "evaluate_scorecard", "scorecard_id": "prod-readiness"},
        ),
    ]

    dashboards = [
        DashboardRecord(
            dashboard_id="dash-my-work",
            tenant_id=tenant_id,
            slug="my-work",
            title="My Work & Engineering Home",
            persona="engineer",
            description=(
                "Human-in-the-loop inbox, stuck items, Catalog health, and Self-Service actions."
            ),
            widgets=[
                {
                    "id": "w1",
                    "type": "number_alert",
                    "title": "Services Tracked",
                    "metric": "catalog_services",
                    "tone": "indigo",
                },
                {
                    "id": "w2",
                    "type": "number_alert",
                    "title": "Pending Approvals",
                    "metric": "pending_approvals",
                    "tone": "amber",
                },
                {
                    "id": "w3",
                    "type": "number_alert",
                    "title": "Expired Ephemeral Envs",
                    "metric": "expired_ttls",
                    "tone": "rose",
                },
                {
                    "id": "w4",
                    "type": "scorecard_donut",
                    "title": "Production Readiness",
                    "scorecard_id": "prod-readiness",
                },
                {
                    "id": "w5",
                    "type": "entity_table",
                    "title": "Microservices Catalog",
                    "blueprint_id": "service",
                },
                {"id": "w6", "type": "action_shortcuts", "title": "Quick Self-Service Actions"},
            ],
        ),
        DashboardRecord(
            dashboard_id="dash-platform-gov",
            tenant_id=tenant_id,
            slug="platform-governance",
            title="Platform Governance & Scorecards",
            persona="platform",
            description=(
                "Maturity tier breakdown, AI Agent zero-trust compliance, and exporter health."
            ),
            widgets=[
                {
                    "id": "w1",
                    "type": "scorecard_donut",
                    "title": "Production Readiness",
                    "scorecard_id": "prod-readiness",
                },
                {
                    "id": "w2",
                    "type": "scorecard_donut",
                    "title": "AI Agent Governance",
                    "scorecard_id": "ai-agent-governance",
                },
                {
                    "id": "w3",
                    "type": "entity_table",
                    "title": "AI Agents Registry",
                    "blueprint_id": "ai_agent",
                },
                {
                    "id": "w4",
                    "type": "markdown",
                    "title": "Platform Engineering Standards",
                    "content": (
                        "All **Tier-1** microservices require `Gold` readiness, `gVisor` "
                        "agent sandboxes, and Dual HITL Quorum."
                    ),
                },
            ],
        ),
        DashboardRecord(
            dashboard_id="dash-leadership-roi",
            tenant_id=tenant_id,
            slug="leadership-roi",
            title="Factory ROI & Executive Pulse",
            persona="leadership",
            description=(
                "Portfolio adoption, active standards campaigns, and autonomous velocity."
            ),
            widgets=[
                {
                    "id": "w1",
                    "type": "number_alert",
                    "title": "Active Campaigns",
                    "metric": "active_campaigns",
                    "tone": "emerald",
                },
                {
                    "id": "w2",
                    "type": "number_alert",
                    "title": "Connected Exporters",
                    "metric": "connected_integrations",
                    "tone": "indigo",
                },
                {
                    "id": "w3",
                    "type": "scorecard_bar",
                    "title": "Team Readiness Matrix",
                    "scorecard_id": "prod-readiness",
                },
                {
                    "id": "w4",
                    "type": "markdown",
                    "title": "Executive Brief",
                    "content": (
                        "Review full causal attribution and Digital Twin calibration on "
                        "`/outcomes`."
                    ),
                },
            ],
        ),
    ]

    integrations = [
        IntegrationRecord(
            integration_id="int-github-ocean",
            tenant_id=tenant_id,
            kind="github",
            title="GitHub Ocean Exporter",
            status="connected",
            target_blueprint_id="repository",
            mapping_yaml=(
                "identifier: .name\n"
                "title: .full_name\n"
                "team: .owner.team\n"
                "properties:\n"
                "  default_branch: .default_branch\n"
                "  has_agents_md: .has_agents_md\n"
                "  branch_protection: .branch_protection\n"
                "  open_prs: .open_pull_requests\n"
            ),
            sample_payload={
                "items": [
                    {
                        "name": "billing-ledger-service",
                        "full_name": "finflow/billing-ledger-service",
                        "owner": {"team": "payments-core"},
                        "default_branch": "main",
                        "has_agents_md": True,
                        "branch_protection": True,
                        "open_pull_requests": 2,
                    }
                ]
            },
            entities_synced=1,
            event_log=[
                {"level": "info", "message": "Ocean GitHub exporter connected and healthy."}
            ],
        ),
        IntegrationRecord(
            integration_id="int-k8s-ocean",
            tenant_id=tenant_id,
            kind="kubernetes",
            title="Kubernetes Live Exporter",
            status="connected",
            target_blueprint_id="service",
            mapping_yaml=(
                "identifier: .metadata.name\n"
                "title: .metadata.annotations.title\n"
                "team: .metadata.labels.team\n"
                "properties:\n"
                "  lifecycle: .metadata.labels.env\n"
                "  tier: .metadata.labels.tier\n"
                "  language: .metadata.labels.lang\n"
                "  replicas: .spec.replicas\n"
                "  memory_mb: .spec.memory_mb\n"
            ),
            sample_payload={
                "items": [
                    {
                        "metadata": {
                            "name": "notification-dispatcher",
                            "annotations": {"title": "Notification Dispatcher"},
                            "labels": {
                                "team": "growth-checkout",
                                "env": "production",
                                "tier": "tier-2",
                                "lang": "go",
                            },
                        },
                        "spec": {"replicas": 3, "memory_mb": 1024},
                    }
                ]
            },
            entities_synced=3,
            event_log=[
                {"level": "info", "message": "Watching EKS deployments in namespace production."}
            ],
        ),
        IntegrationRecord(
            integration_id="int-datadog",
            tenant_id=tenant_id,
            kind="datadog",
            title="Datadog APM & SLOs",
            status="connected",
            target_blueprint_id="service",
            mapping_yaml=(
                "identifier: .service_key\n"
                "title: .display_name\n"
                "team: .team\n"
                "properties:\n"
                "  lifecycle: .env\n"
                "  tier: .tier\n"
                "  language: .language\n"
                "  has_slo: .slo_configured\n"
            ),
            sample_payload={
                "items": [
                    {
                        "service_key": "payments-api",
                        "display_name": "Payments & Pix Core API",
                        "team": "payments-core",
                        "env": "production",
                        "tier": "tier-1",
                        "language": "python",
                        "slo_configured": True,
                    }
                ]
            },
            entities_synced=2,
            event_log=[{"level": "info", "message": "Synced 2 Datadog SLO definitions."}],
        ),
        IntegrationRecord(
            integration_id="int-sonarqube",
            tenant_id=tenant_id,
            kind="sonarqube",
            title="SonarQube Code Quality",
            status="connected",
            target_blueprint_id="service",
            mapping_yaml=(
                "identifier: .projectKey\n"
                "title: .name\n"
                "team: .team\n"
                "properties:\n"
                "  test_coverage_pct: .measures.coverage\n"
                "  critical_vulns: .measures.critical_vulns\n"
            ),
            sample_payload={
                "items": [
                    {
                        "projectKey": "fraud-scoring-service",
                        "name": "Real-Time Fraud Scoring Service",
                        "team": "risk-fraud",
                        "measures": {"coverage": 84, "critical_vulns": 0},
                    }
                ]
            },
            entities_synced=2,
            event_log=[{"level": "info", "message": "Quality gate webhook listener active."}],
        ),
        IntegrationRecord(
            integration_id="int-pagerduty",
            tenant_id=tenant_id,
            kind="pagerduty",
            title="PagerDuty On-Call",
            status="connected",
            target_blueprint_id="service",
            mapping_yaml=(
                "identifier: .service_slug\n"
                "title: .service_name\n"
                "team: .escalation_team\n"
                "properties:\n"
                "  has_oncall: .oncall_active\n"
            ),
            sample_payload={
                "items": [
                    {
                        "service_slug": "checkout-web",
                        "service_name": "Checkout Web Experience",
                        "escalation_team": "growth-checkout",
                        "oncall_active": True,
                    }
                ]
            },
            entities_synced=2,
            event_log=[{"level": "info", "message": "Escalation policies synchronized."}],
        ),
    ]
    return automations, dashboards, integrations


def build_default_seed_data(tenant_id: str) -> dict[str, list[Any]]:
    """Build all initial default Agentic IDP entities for a fresh tenant workspace."""
    scorecards, campaigns = _seed_scorecards_and_campaigns(tenant_id)
    automations, dashboards, integrations = _seed_automations_dashboards_integrations(tenant_id)
    return {
        "blueprints": _seed_blueprints(tenant_id),
        "entities": _seed_entities(tenant_id),
        "scorecards": scorecards,
        "campaigns": campaigns,
        "actions": _seed_actions(tenant_id),
        "automations": automations,
        "dashboards": dashboards,
        "integrations": integrations,
    }


__all__ = ["build_default_seed_data"]
