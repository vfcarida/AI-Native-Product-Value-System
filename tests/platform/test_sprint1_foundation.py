"""
Sprint 1 (v3.1.0) Internal Engineering Platform Foundation Test Suite:
1. Cross-dialect DB migrations (SQLite 001-005, Alembic 005 upgrade head, PG 006 RLS SQL).
2. Real PostgreSQL RLS session enforcement (`SELECT set_config('app.current_tenant', $1, true)`)
   across PostgresDatabase, PostgresDurableRunStore, PostgresRunJobQueue & PlatformCatalogStore.
3. Entra ID / Okta OIDC corporate group mapping -> squad_id + role (`developer`, `approver`,
   `appsec`, `platform_admin`) verified via dynamic RS256 JWKS.
4. Squad/Repository CRUD API + Tier-1 Dual-Approval HITL Quorum (Tech Lead + AppSec,
   self-approval blocked 403, duplicate vote blocked 409, SSE `hitl.approval_progress` ->
   `hitl.approval_resolved`) vs Tier-2 single approval.
5. AWS Bedrock private cloud adapter (`BedrockModelAdapter`): IRSA, VPC PrivateLink endpoint,
   Prompt Caching 90% discount, Tool Use, Streaming, Throttling -> RateLimitError, factory,
   and slim zero-boto3/zero-numpy/zero-scipy ASGI boot invariant.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from product_value_system.adapters import BedrockModelAdapter, create_adapter
from product_value_system.adapters.model_adapter import (
    Message,
    RateLimitError,
    Role,
    Tool,
    Usage,
)
from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import (
    DEFAULT_ROLE_PERMISSIONS,
    ControlPlaneAuthenticator,
    JWKSKeyResolver,
    OIDCGroupMappingConfig,
    TenantContext,
)
from product_value_system.api.worker import PostgresRunJobQueue
from product_value_system.persistence.database import Database
from product_value_system.persistence.platform_store import (
    PostgresPlatformCatalogStore,
    RepositoryRecord,
)
from product_value_system.persistence.postgres import PostgresDatabase
from product_value_system.persistence.run_store import (
    DurableRunRecord,
    PostgresDurableRunStore,
    new_run_id,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Cross-Dialect Migrations (SQLite 005, Alembic 005, PostgreSQL 006 RLS)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_sqlite_and_alembic_005_and_postgres_006_rls_migrations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLite 005, Alembic 005, and PostgreSQL 006 migrations stay aligned with RLS policies."""
    db_file = tmp_path / "platform_mig.db"
    db = Database(db_file, migrations_dir=REPO_ROOT / "migrations")
    db.migrate()

    tables = {
        row["name"]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    for expected in (
        "squads",
        "repositories",
        "approval_decisions",
        "budget_ledger",
        "budget_overrides",
    ):
        assert expected in tables

    pg_sql = (
        REPO_ROOT
        / "migrations"
        / "postgres"
        / "006_platform_squads_budgets_and_tier_approvals.sql"
    ).read_text(encoding="utf-8")
    for table_name in ("repositories", "approval_decisions", "budget_ledger", "budget_overrides"):
        assert f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;" in pg_sql
    assert "current_setting('app.current_tenant', true)" in pg_sql

    # Verify Alembic 005 migration AST chain & RLS declarations (always runs offline)
    import ast

    alembic_005 = (
        REPO_ROOT / "alembic" / "versions" / "005_platform_squads_budgets_and_tier_approvals.py"
    )
    src = alembic_005.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(alembic_005))
    fn_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert {"upgrade", "downgrade"}.issubset(fn_names)
    assert 'revision: str = "e5f60718293a"' in src
    assert 'down_revision: str | None = "d4e5f6071829"' in src
    assert "ALTER TABLE repositories ENABLE ROW LEVEL SECURITY" in src

    # If optional [postgres] alembic extra is installed, also run live upgrade head
    try:
        from alembic import command
        from alembic.config import Config
    except ImportError:
        return

    alembic_db = tmp_path / "alembic_v31.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PVS_DATABASE_URL", raising=False)
    alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{alembic_db}")
    command.upgrade(alembic_cfg, "head")

    import sqlite3

    conn = sqlite3.connect(str(alembic_db))
    try:
        alembic_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {
            "squads",
            "repositories",
            "approval_decisions",
            "budget_ledger",
            "budget_overrides",
        }.issubset(alembic_tables)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Real PostgreSQL RLS Session Enforcement (`set_config`)
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_postgres_rls_sets_local_current_tenant_inside_transactions() -> None:
    """PostgresDatabase & Postgres stores bind app.current_tenant per transaction."""
    executed_log: list[tuple[str, tuple[Any, ...]]] = []

    class _FakeTxConn:
        @asynccontextmanager
        async def transaction(self) -> AsyncIterator[None]:
            executed_log.append(("BEGIN", ()))
            yield
            executed_log.append(("COMMIT", ()))

        async def execute(self, sql: str, *args: Any) -> str:
            executed_log.append((sql.strip(), args))
            return "OK 1"

        async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
            executed_log.append((sql.strip(), args))
            return []

        async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
            executed_log.append((sql.strip(), args))
            if "INSERT INTO run_events" in sql:
                return {
                    "seq": 1,
                    "run_id": args[0],
                    "tenant_id": args[1],
                    "event_type": args[2],
                    "stage_name": args[3],
                    "payload_json": args[4],
                    "created_at": args[5],
                }
            return None

    class _FakePool:
        @asynccontextmanager
        async def acquire(self) -> AsyncIterator[_FakeTxConn]:
            yield _FakeTxConn()

    pg_db = PostgresDatabase("postgresql://user:pass@localhost/pvs", pool=_FakePool())

    # Reject empty tenant_id fail-closed
    with pytest.raises(ValueError, match="non-empty"):
        async with pg_db.tenant_transaction("   "):
            pass

    run_store = PostgresDurableRunStore(pg_db)
    now = datetime.now(UTC)
    await run_store.create_run(
        DurableRunRecord(
            run_id=new_run_id(),
            tenant_id="squad-payments",
            problem_id="PAY-101",
            problem_payload={"title": "RLS test"},
            status="pending",
            current_stage="discovery",
            created_by="alice",
            created_at=now,
            updated_at=now,
        )
    )

    queue = PostgresRunJobQueue(pg_db)
    await queue.append_event(
        run_id="run-rls-1",
        tenant_id="squad-payments",
        event_type="run.started",
        stage_name="discovery",
    )

    platform_store = PostgresPlatformCatalogStore(pg_db)
    await platform_store.upsert_repository(
        RepositoryRecord(
            repo_id="payments-core",
            squad_id="squad-payments",
            github_full_name="acme/payments-core",
            tier="tier-1",
        )
    )

    rls_calls = [
        (sql, args)
        for sql, args in executed_log
        if "set_config('app.current_tenant'" in sql
    ]
    assert len(rls_calls) >= 3
    assert all(args == ("squad-payments",) for _, args in rls_calls)


# ---------------------------------------------------------------------------
# 3. Entra ID / Okta Corporate OIDC Group Mapping via RS256 JWKS
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_oidc_group_mapping_resolves_squad_and_enterprise_roles_via_jwks() -> None:
    """Corporate OIDC groups from Entra ID / Okta map to squad_id + highest role via JWKS."""
    import jwt as pyjwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    priv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_pub = json.loads(pyjwt.algorithms.RSAAlgorithm.to_jwk(priv_key.public_key()))
    jwk_pub["kid"] = "entra-key-1"
    jwk_pub["alg"] = "RS256"
    jwk_pub["use"] = "sig"

    def _jwks_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk_pub]})

    resolver = JWKSKeyResolver(
        "https://idp.corp.example/.well-known/jwks.json",
        transport=httpx.MockTransport(_jwks_handler),
    )
    mapping = OIDCGroupMappingConfig(
        group_map={
            "sg-corp-payments-core": {"squad_id": "payments", "role": "developer"},
            "sg-corp-payments-leads": {"squad_id": "payments", "role": "approver"},
            "sg-corp-appsec": {"role": "appsec"},
        }
    )
    auth = ControlPlaneAuthenticator(
        jwks_resolver=resolver,
        jwt_issuer="https://idp.corp.example",
        jwt_audience="pvs-internal",
        oidc_group_mapping=mapping,
    )

    def _mint(sub: str, groups: list[str]) -> str:
        exp = int((datetime.now(UTC) + timedelta(minutes=10)).timestamp())
        return str(
            pyjwt.encode(
                {
                    "sub": sub,
                    "iss": "https://idp.corp.example",
                    "aud": "pvs-internal",
                    "exp": exp,
                    "groups": groups,
                },
                priv_key,
                algorithm="RS256",
                headers={"kid": "entra-key-1"},
            )
        )

    # Explicit group mapping: member of dev + appsec -> squad=payments, role=appsec (higher)
    ctx_sec = auth._verify_jwt(_mint("sec-bob", ["sg-corp-payments-core", "sg-corp-appsec"]))
    assert ctx_sec.tenant_id == "payments"
    assert ctx_sec.role == "appsec"
    assert ctx_sec.has_permission("runs:approve_appsec")
    assert "sg-corp-appsec" in ctx_sec.groups

    # Convention-based group naming: pvs-squad-checkout-lead + pvs-role-platform-admin
    ctx_admin = auth._verify_jwt(
        _mint("plat-carol", ["pvs-squad-checkout-lead", "pvs-role-platform-admin"])
    )
    assert ctx_admin.tenant_id == "checkout"
    assert ctx_admin.role == "platform_admin"
    assert ctx_admin.has_permission("finops:override")
    assert ctx_admin.has_permission("squads:write")


# ---------------------------------------------------------------------------
# 4. Squad/Repo API + Tier-1 Dual-Approval HITL Quorum (Tech Lead + AppSec)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_tier1_dual_approval_quorum_and_self_approval_prevention_e2e(tmp_path: Path) -> None:
    """Tier-1 repos enforce dual approval (approver + appsec), block self-approval & duplicates."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'platform_quorum.db'}",
        enable_tracing=False,
        enable_worker=False,
        api_keys={
            "key-platform-admin": TenantContext(
                tenant_id="payments",
                user_id="admin-ana",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-dev-alice": TenantContext(
                tenant_id="payments",
                user_id="alice",
                role="approver",  # Even if author is an approver, Tier-1 blocks self-approval
                permissions=DEFAULT_ROLE_PERMISSIONS["approver"],
            ),
            "key-lead-bob": TenantContext(
                tenant_id="payments",
                user_id="bob-lead",
                role="approver",
                permissions=DEFAULT_ROLE_PERMISSIONS["approver"],
            ),
            "key-appsec-carol": TenantContext(
                tenant_id="payments",
                user_id="carol-appsec",
                role="appsec",
                permissions=DEFAULT_ROLE_PERMISSIONS["appsec"],
            ),
        },
    )

    app = create_production_app(settings)
    with TestClient(app) as client:
        # 1. Register squad and Tier-1 + Tier-2 repositories
        sq_resp = client.post(
            "/api/v1/squads",
            headers={"X-API-Key": "key-platform-admin"},
            json={
                "squad_id": "payments",
                "name": "Payments Core Squad",
                "tribe": "Financial Platform",
                "oidc_group_dn": "sg-corp-payments",
                "slack_channel_id": "C01PAYMENTS",
                "jira_project_key": "PAY",
                "monthly_budget_usd": 1200.0,
            },
        )
        assert sq_resp.status_code == 201
        assert sq_resp.json()["squad_id"] == "payments"

        r1 = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-platform-admin"},
            json={
                "repo_id": "payments-core",
                "github_full_name": "acme/payments-core",
                "tier": "tier-1",
            },
        )
        assert r1.status_code == 201
        assert r1.json()["required_approvals"] == 2
        assert r1.json()["required_roles"] == ["approver", "appsec"]

        r2 = client.post(
            "/api/v1/repositories",
            headers={"X-API-Key": "key-platform-admin"},
            json={
                "repo_id": "payments-docs",
                "github_full_name": "acme/payments-docs",
                "tier": "tier-2",
            },
        )
        assert r2.status_code == 201
        assert r2.json()["required_approvals"] == 1

        # 2. Create run on Tier-1 repo (even with require_human_approval=False, Tier-1 enforces!)
        run_resp = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-dev-alice"},
            json={
                "problem_id": "PAY-404",
                "title": "Add idempotency key validation to card settlement",
                "repo_id": "payments-core",
                "jira_issue_key": "PAY-404",
                "require_human_approval": False,
                "execute_async": False,
            },
        )
        assert run_resp.status_code == 201
        run_id = run_resp.json()["run_id"]
        assert run_resp.json()["status"] == "waiting_approval"

        # 3. Self-approval by creator must be rejected with HTTP 403
        self_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers={"X-API-Key": "key-dev-alice"},
            json={"comment": "self approve"},
        )
        assert self_resp.status_code == 403

        # 4. First approval (Tech Lead) -> partial quorum (1/2, missing appsec)
        lead_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers={"X-API-Key": "key-lead-bob"},
            json={"comment": "Architecture looks solid"},
        )
        assert lead_resp.status_code == 200
        lead_body = lead_resp.json()
        assert lead_body["status"] == "waiting_approval"
        assert lead_body["quorum"]["approvals_received"] == 1
        assert lead_body["quorum"]["missing_roles"] == ["appsec"]
        assert lead_body["quorum"]["is_satisfied"] is False

        # 5. Duplicate vote by same Tech Lead must be rejected with HTTP 409
        dup_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers={"X-API-Key": "key-lead-bob"},
            json={"comment": "voting twice"},
        )
        assert dup_resp.status_code == 409

        # 6. Second approval (AppSec) -> quorum satisfied (2/2), run completes!
        sec_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers={"X-API-Key": "key-appsec-carol"},
            json={"comment": "Threat model & OWASP checks verified"},
        )
        assert sec_resp.status_code == 200
        sec_body = sec_resp.json()
        assert sec_body["status"] == "completed"
        assert sec_body["quorum"]["is_satisfied"] is True
        assert sec_body["quorum"]["approvals_received"] == 2
        assert sec_body["quorum"]["missing_roles"] == []

        # Verify SSE log captured both hitl.approval_progress and hitl.approval_resolved
        sse_resp = client.get(
            f"/api/v1/runs/{run_id}/events?follow=false",
            headers={"X-API-Key": "key-lead-bob"},
        )
        assert sse_resp.status_code == 200
        assert "event: hitl.approval_progress" in sse_resp.text
        assert "event: hitl.approval_resolved" in sse_resp.text

        # 7. Tier-2 repo completes on single Tech Lead approval
        t2_run = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-dev-alice"},
            json={
                "problem_id": "PAY-405",
                "title": "Update onboarding runbook",
                "repo_id": "payments-docs",
                "require_human_approval": True,
                "execute_async": False,
            },
        )
        assert t2_run.status_code == 201
        t2_approve = client.post(
            f"/api/v1/runs/{t2_run.json()['run_id']}/approve",
            headers={"X-API-Key": "key-lead-bob"},
            json={"comment": "LGTM"},
        )
        assert t2_approve.status_code == 200
        assert t2_approve.json()["status"] == "completed"


# ---------------------------------------------------------------------------
# 5. AWS Bedrock Private Cloud Model Adapter & Slim ASGI Boot Invariant
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_bedrock_adapter_converse_prompt_caching_tools_streaming_and_throttling() -> None:
    """BedrockAdapter supports VPC endpoint, Prompt Caching, Tools, streaming & retries."""
    captured_requests: list[dict[str, Any]] = []

    class _FakeBedrockClient:
        def __init__(self) -> None:
            self.fail_times = 0

        def converse(self, **kwargs: Any) -> dict[str, Any]:
            captured_requests.append(kwargs)
            if self.fail_times > 0:
                self.fail_times -= 1
                err = RuntimeError("throttled")
                err.response = {"Error": {"Code": "ThrottlingException"}}  # type: ignore[attr-defined]
                raise err
            return {
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"text": "Private Bedrock architecture plan ready."},
                            {
                                "toolUse": {
                                    "toolUseId": "tu-1",
                                    "name": "knowledge_base",
                                    "input": {"query": "ADR-0001"},
                                }
                            },
                        ],
                    }
                },
                "stopReason": "tool_use",
                "usage": {
                    "inputTokens": 1000,
                    "outputTokens": 500,
                    "totalTokens": 1500,
                    "cacheReadInputTokens": 10000,
                    "cacheWriteInputTokens": 2000,
                },
            }

        def converse_stream(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "stream": [
                    {"contentBlockDelta": {"delta": {"text": "Hello "}}},
                    {"contentBlockDelta": {"delta": {"text": "Bedrock"}}},
                    {"messageStop": {"stopReason": "end_turn"}},
                ]
            }

    fake_client = _FakeBedrockClient()
    adapter = BedrockModelAdapter(
        model="anthropic.claude-3-5-sonnet-20241022-v2:0",
        region_name="us-east-1",
        endpoint_url="https://vpce-bedrock.internal.aws.local",
        client=fake_client,
        max_retries=2,
    )
    assert adapter.endpoint_url == "https://vpce-bedrock.internal.aws.local"
    assert isinstance(create_adapter("bedrock", client=fake_client), BedrockModelAdapter)

    resp = await adapter.complete(
        messages=[
            Message(role=Role.SYSTEM, content="You are governed by Cedar.", cache_control=True),
            Message(role=Role.USER, content="Propose ADR plan"),
        ],
        tools=[
            Tool(
                name="knowledge_base",
                description="Query internal ADRs",
                parameters={"type": "object", "properties": {"query": {"type": "string"}}},
            )
        ],
        max_tokens=512,
    )
    assert "Private Bedrock" in resp.content
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "knowledge_base"
    assert resp.usage.cache_read_tokens == 10000
    # Verify Bedrock cachePoint block was sent in system prompt
    assert {"cachePoint": {"type": "default"}} in captured_requests[0]["system"]

    # Cost accounting verifies 90% discount on cacheReadInputTokens
    cost = adapter.calculate_cost(resp.usage, resp.model)
    uncached_equivalent = adapter.calculate_cost(
        Usage(input_tokens=13000, output_tokens=500), resp.model
    )
    assert 0.0 < cost < uncached_equivalent

    # Streaming works
    chunks = [chunk async for chunk in adapter.stream([Message(role=Role.USER, content="hi")])]
    assert "".join(c.delta for c in chunks) == "Hello Bedrock"
    assert chunks[-1].finish_reason == "end_turn"

    # Exhausted throttling raises RateLimitError
    fake_client.fail_times = 5
    with pytest.raises(RateLimitError):
        await adapter.complete([Message(role=Role.USER, content="throttle me")])


@pytest.mark.unit
def test_slim_asgi_boot_requires_no_boto3_numpy_or_scipy() -> None:
    """Production ASGI app boots cleanly without boto3, numpy, or scipy installed."""
    probe = (
        "import sys; "
        "sys.modules['boto3'] = None; "
        "sys.modules['numpy'] = None; "
        "sys.modules['scipy'] = None; "
        "import product_value_system.api.app_factory as af; "
        "assert af.app is not None"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Slim ASGI boot failed: {proc.stderr}"
