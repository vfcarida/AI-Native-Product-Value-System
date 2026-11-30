"""Deep-audit security, RBAC, OIDC, Alembic RLS, and workflow state-machine hardening tests."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import (
    DEFAULT_ROLE_PERMISSIONS,
    TenantContext,
    create_hs256_jwt,
)
from product_value_system.integrations.github_app import GitHubAppClient

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.integration
def test_oidc_standard_scopes_preserve_role_permissions_and_unlock_audit_and_gdpr(
    tmp_path: Path,
) -> None:
    """Corporate OIDC tokens with `scope: 'openid profile email'` work on runs, audit, and GDPR."""
    jwt_secret = "test-oidc-hs256-signing-key"
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'oidc_audit.db'}",
        jwt_secret=jwt_secret,
        jwt_issuer="https://idp.internal.example",
        jwt_audience="api://pvs",
        oidc_group_map={
            "grp-payments-admin": {"squad_id": "payments", "role": "platform_admin"},
            "grp-checkout-dev": {"squad_id": "checkout", "role": "developer"},
        },
        enable_tracing=False,
        enable_worker=False,
    )
    app = create_production_app(settings)

    admin_jwt = create_hs256_jwt(
        {
            "sub": "alice-admin",
            "groups": ["grp-payments-admin"],
            "scope": "openid profile email User.Read",
            "iss": "https://idp.internal.example",
            "aud": "api://pvs",
        },
        jwt_secret,
    )
    dev_jwt = create_hs256_jwt(
        {
            "sub": "bob-dev",
            "groups": ["grp-checkout-dev"],
            "scp": "openid profile email",
            "iss": "https://idp.internal.example",
            "aud": "api://pvs",
        },
        jwt_secret,
    )

    with TestClient(app) as client:
        # Platform admin with standard OIDC scopes can create squad, run, and query HMAC audit
        sq = client.post(
            "/api/v1/squads",
            headers={"Authorization": f"Bearer {admin_jwt}"},
            json={"squad_id": "payments", "name": "Payments Core"},
        )
        assert sq.status_code == 201

        run = client.post(
            "/api/v1/runs",
            headers={"Authorization": f"Bearer {admin_jwt}"},
            json={
                "problem_id": "PAY-1",
                "title": "Settlement idempotency",
                "require_human_approval": False,
            },
        )
        assert run.status_code == 201

        # Audit search authenticates via OIDC Bearer JWT (previously failed with 401!)
        audit_res = client.get(
            "/api/v1/audit/search",
            headers={"Authorization": f"Bearer {admin_jwt}"},
        )
        assert audit_res.status_code == 200
        audit_body = audit_res.json()
        assert audit_body["integrity_verified"] is True
        assert audit_body["count"] >= 2

        # Platform admin with `gdpr:manage` can trigger GDPR export for another user
        gdpr = client.post(
            "/api/v1/compliance/gdpr/export",
            headers={"Authorization": f"Bearer {admin_jwt}"},
            json={
                "user_id": "bob-dev",
                "requester_email": "alice@corp.internal",
                "export_format": "json",
            },
        )
        assert gdpr.status_code == 200
        assert gdpr.json()["status"] == "completed"

        # Developer with standard OIDC scopes can create runs in their own squad
        dev_run = client.post(
            "/api/v1/runs",
            headers={"Authorization": f"Bearer {dev_jwt}"},
            json={
                "problem_id": "CHK-1",
                "title": "Checkout tax fix",
                "require_human_approval": False,
            },
        )
        assert dev_run.status_code == 201

        # Platform admin is allowed on MCP for build/measurement agents (not demoted to viewer)
        mcp = client.post(
            "/api/v1/mcp",
            headers={"Authorization": f"Bearer {admin_jwt}", "X-PVS-Agent": "build"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert mcp.status_code == 200


@pytest.mark.integration
def test_anonymous_dev_works_on_audit_search_and_governance_routes(tmp_path: Path) -> None:
    """PVS_ALLOW_ANONYMOUS_DEV=true unblocks /api/v1/audit/search for local portal development."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'anon_dev.db'}",
        allow_anonymous_dev=True,
        enable_tracing=False,
        enable_worker=False,
    )
    app = create_production_app(settings)
    with TestClient(app) as client:
        r = client.get("/api/v1/audit/search", headers={"X-Tenant-ID": "payments-core"})
        assert r.status_code == 200
        assert r.json()["integrity_verified"] is True


@pytest.mark.integration
def test_cross_tenant_isolation_and_tier1_governance_floor(tmp_path: Path) -> None:
    """Blocks cross-squad overwrite, Tier-1 downgrade, non-platform_admin FinOps override."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'isolation.db'}",
        enable_tracing=False,
        enable_worker=False,
        api_keys={
            "key-platform": TenantContext(
                tenant_id="platform",
                user_id="plat-1",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-squad-a": TenantContext(
                tenant_id="squad-a",
                user_id="admin-a",
                role="admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["admin"],
            ),
            "key-squad-b": TenantContext(
                tenant_id="squad-b",
                user_id="admin-b",
                role="admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["admin"],
            ),
        },
    )
    app = create_production_app(settings)
    with TestClient(app) as client:
        # Squad A admin cannot mutate Squad B
        cross_sq = client.post(
            "/api/v1/squads",
            headers={"X-API-Key": "key-squad-a"},
            json={"squad_id": "squad-b", "name": "Hijacked"},
        )
        assert cross_sq.status_code == 403

        # Register Squad A and Tier-1 repo legitimately
        assert (
            client.post(
                "/api/v1/squads",
                headers={"X-API-Key": "key-squad-a"},
                json={"squad_id": "squad-a", "name": "Squad A"},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/v1/squads",
                headers={"X-API-Key": "key-squad-b"},
                json={"squad_id": "squad-b", "name": "Squad B"},
            ).status_code
            == 201
        )

        # Tier-1 downgrade attempt (required_approvals=1) rejected with 422
        downgrade = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-squad-a"},
            json={
                "repo_id": "repo-core",
                "github_full_name": "acme/core-payments",
                "tier": "tier-1",
                "required_approvals": 1,
                "required_roles": ["developer"],
            },
        )
        assert downgrade.status_code == 422

        # Invalid github_full_name path-injection rejected with 422
        bad_repo = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-squad-a"},
            json={
                "repo_id": "repo-bad",
                "github_full_name": "../../evil/path",
                "tier": "tier-2",
            },
        )
        assert bad_repo.status_code == 422

        # Valid Tier-1 registration in Squad A
        ok_repo = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-squad-a"},
            json={
                "repo_id": "repo-core",
                "github_full_name": "acme/core-payments",
                "tier": "tier-1",
            },
        )
        assert ok_repo.status_code == 201

        # Squad B cannot overwrite Squad A's repo_id
        hijack_repo = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-squad-b"},
            json={
                "repo_id": "repo-core",
                "github_full_name": "acme/other-name",
                "tier": "tier-3",
            },
        )
        assert hijack_repo.status_code == 403

        # Duplicate github_full_name returns 409 Conflict (not 500)
        dup_repo = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-squad-b"},
            json={
                "repo_id": "repo-b-copy",
                "github_full_name": "acme/core-payments",
                "tier": "tier-2",
            },
        )
        assert dup_repo.status_code == 409

        # Squad-level admin cannot grant FinOps override (platform_admin required)
        denied_override = client.post(
            "/api/v1/finops/squads/squad-a/overrides",
            headers={"X-API-Key": "key-squad-a"},
            json={"additional_usd": 500.0, "reason": "Unauthorized self-bump"},
        )
        assert denied_override.status_code == 403

        # Platform admin CAN grant FinOps override
        ok_override = client.post(
            "/api/v1/finops/squads/squad-a/overrides",
            headers={"X-API-Key": "key-platform"},
            json={"additional_usd": 100.0, "reason": "Approved incident budget"},
        )
        assert ok_override.status_code == 201


@pytest.mark.integration
def test_finops_override_cannot_bypass_waiting_approval_hitl_gate(tmp_path: Path) -> None:
    """Granting a FinOps override with a waiting_approval run_id must NEVER bypass HITL."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'hitl_guard.db'}",
        enable_tracing=False,
        enable_worker=True,
        api_keys={
            "key-platform": TenantContext(
                tenant_id="payments",
                user_id="plat-1",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
        },
    )
    app = create_production_app(settings)
    with TestClient(app) as client:
        run_res = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-platform"},
            json={
                "problem_id": "PAY-GATE",
                "title": "Sensitive ledger migration",
                "require_human_approval": True,
                "execute_async": False,
            },
        )
        assert run_res.status_code == 201
        run_id = run_res.json()["run_id"]
        assert run_res.json()["status"] == "waiting_approval"

        # Trigger budget override referencing the waiting_approval run_id
        ovr = client.post(
            "/api/v1/finops/squads/payments/overrides",
            headers={"X-API-Key": "key-platform"},
            json={
                "additional_usd": 50.0,
                "reason": "Attempt override while awaiting approval",
                "run_id": run_id,
            },
        )
        assert ovr.status_code == 201

        # Drain local worker synchronously and verify the run is STILL waiting_approval
        worker = app.state.worker
        assert worker is not None
        import asyncio

        asyncio.run(worker.process_once())
        after = client.get(f"/api/v1/runs/{run_id}", headers={"X-API-Key": "key-platform"})
        assert after.status_code == 200
        assert after.json()["status"] == "waiting_approval"


@pytest.mark.unit
def test_alembic_rls_policies_and_github_repo_validation_and_malformed_webhooks(
    tmp_path: Path,
) -> None:
    """Verify Alembic Postgres RLS CREATE POLICY, repo regex guard, and non-500 webhook errors."""
    mig001 = (REPO_ROOT / "alembic" / "versions" / "001_create_audit_tables.py").read_text(
        encoding="utf-8"
    )
    assert "audit_logs_id_seq" in mig001

    mig004 = (REPO_ROOT / "alembic" / "versions" / "004_create_run_jobs_and_events.py").read_text(
        encoding="utf-8"
    )
    assert "CREATE POLICY" in mig004
    assert "app.current_tenant" in mig004

    mig005 = (
        REPO_ROOT
        / "alembic"
        / "versions"
        / "005_platform_squads_budgets_and_tier_approvals.py"
    ).read_text(encoding="utf-8")
    assert "CREATE POLICY" in mig005
    assert "app.current_tenant" in mig005

    with pytest.raises(ValueError, match="Invalid GitHub repository"):
        GitHubAppClient._validate_repo("org/../../admin")

    # Signed GitHub webhook with non-object JSON must return 400 (never 500)
    secret = "wh-test-secret"
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'wh.db'}",
        github_webhook_secret=secret,
        enable_tracing=False,
        enable_worker=False,
    )
    app = create_production_app(settings)
    raw = json.dumps(["not", "an", "object"]).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/webhooks/github/pr-triage",
            content=raw,
            headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"},
        )
        assert resp.status_code == 400
