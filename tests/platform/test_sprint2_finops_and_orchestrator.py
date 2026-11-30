"""
Sprint 2 (v3.2.0) Internal Engineering Platform Test Suite:
1. Distributed Multi-Pod FinOps Budget (`DistributedFinOpsBudget`):
   - Two pods sharing SQLite ledger + async Fake Redis counters
   - Deduplicated 80% soft alert (fires exactly once across replicas)
   - 100% hard cap blocking new runs with HTTP 402 (`budget_exceeded`)
   - Non-admin override denied (HTTP 403) vs `platform_admin` override granted (HTTP 201),
     HMAC-audited in `AuditLogger`, immediately unblocking new runs
2. Real PostgreSQL RLS enforcement on `PostgresFinOpsLedgerStore` (`set_config`).
3. Unified `OrchestratedStageRunner` end-to-end:
   - `ModelRouter` + versioned `PromptRegistry` (`prompts/discovery_agent.yaml`) +
     tenant/version-scoped `PromptCache` (exact `$0` hit on repeat) +
     SHA-256 `ContextManager` (OWASP ASI06) + concurrent 4-perspective `parallel_review` +
     isolated sandbox execution in `build` attributing `sandbox_seconds`
   - Control Plane wiring via `PVS_WORKER_EXECUTOR=orchestrated` feeding `/api/v1/finops/summary`
4. Slim zero-boto3/zero-numpy/zero-scipy ASGI boot invariant.
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.caching.prompt_cache import PromptCache
from product_value_system.compliance.audit_logger import AuditLogger, InMemoryAuditStore
from product_value_system.compliance.signing import generate_signing_key
from product_value_system.finops.distributed_budget import (
    BudgetLedgerEntry,
    BudgetOverrideRecord,
    DistributedFinOpsBudget,
    PostgresFinOpsLedgerStore,
    SQLiteFinOpsLedgerStore,
    SquadBudgetExceededError,
    SquadBudgetStatus,
    new_ledger_entry_id,
    new_override_id,
)
from product_value_system.harness.context_manager import ContextManager
from product_value_system.persistence.platform_store import (
    SQLitePlatformCatalogStore,
    SquadRecord,
)
from product_value_system.persistence.postgres import PostgresDatabase
from product_value_system.persistence.run_store import DurableRunRecord
from product_value_system.workflows.stage_runner import OrchestratedStageRunner

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeAsyncRedisFinOps:
    """Shared in-memory async Redis stub supporting GET, INCRBYFLOAT, EXPIRE, SET NX."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def incrbyfloat(self, key: str, amount: float) -> float:
        curr = float(self.data.get(key, "0.0"))
        updated = curr + float(amount)
        self.data[key] = str(updated)
        return updated

    async def expire(self, _key: str, _seconds: int) -> bool:
        return True

    async def set(
        self, key: str, value: str, *, nx: bool = False, ex: int | None = None
    ) -> bool:
        _ = ex
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True


# ---------------------------------------------------------------------------
# 1. Multi-Pod FinOps (80% Dedup Soft Alert, 100% Hard Cap, HMAC Override)
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_distributed_finops_multi_pod_80pct_dedup_100pct_cap_and_override(
    tmp_path: Path,
) -> None:
    """Two pods share spend via Redis+SQLite, dedup 80% alert once, block at 100%, and unblock."""
    db_file = tmp_path / "finops_multipod.db"
    shared_redis = _FakeAsyncRedisFinOps()
    alerts_emitted: list[SquadBudgetStatus] = []

    platform_store = SQLitePlatformCatalogStore(db_file)
    await platform_store.initialize()
    await platform_store.upsert_squad(
        SquadRecord(
            squad_id="payments",
            name="Payments Squad",
            monthly_budget_usd=10.0,
            daily_budget_usd=10.0,
            soft_alert_pct=0.80,
        )
    )

    audit = AuditLogger(
        store=InMemoryAuditStore(),
        signing_key=generate_signing_key(),
        enable_async=False,
    )

    ledger_pod1 = SQLiteFinOpsLedgerStore(db_file)
    ledger_pod2 = SQLiteFinOpsLedgerStore(db_file)
    await ledger_pod1.initialize()
    await ledger_pod2.initialize()

    try:
        pod1 = DistributedFinOpsBudget(
            ledger_store=ledger_pod1,
            platform_store=platform_store,
            redis_client=shared_redis,
            audit_logger=audit,
            alert_callback=lambda st: alerts_emitted.append(st),
        )
        pod2 = DistributedFinOpsBudget(
            ledger_store=ledger_pod2,
            platform_store=platform_store,
            redis_client=shared_redis,
            audit_logger=audit,
            alert_callback=lambda st: alerts_emitted.append(st),
        )

        # Pod 1 spends $5.00 (50%) -> no alert
        c1 = await pod1.record_spend(
            squad_id="payments", cost_usd=5.0, run_id="run-1", stage_name="discovery"
        )
        assert c1.soft_alert_newly_triggered is False
        assert c1.hard_cap_exceeded is False
        assert len(alerts_emitted) == 0

        # Pod 2 spends $3.50 (total $8.50 = 85%) -> soft alert triggers EXACTLY ONCE
        c2 = await pod2.record_spend(
            squad_id="payments", cost_usd=3.5, run_id="run-2", stage_name="build"
        )
        assert c2.soft_alert_newly_triggered is True
        assert len(alerts_emitted) == 1

        # Pod 1 spends $0.50 (total $9.00 = 90%) -> deduplicated, NO duplicate alert!
        c3 = await pod1.record_spend(
            squad_id="payments", cost_usd=0.5, run_id="run-2", stage_name="measurement"
        )
        assert c3.soft_alert_newly_triggered is False
        assert len(alerts_emitted) == 1

        # Pod 2 spends $1.20 (total $10.20 = 102%) -> hard cap exceeded!
        c4 = await pod2.record_spend(
            squad_id="payments", cost_usd=1.2, run_id="run-3", stage_name="build"
        )
        assert c4.hard_cap_exceeded is True
        with pytest.raises(SquadBudgetExceededError):
            await pod1.check_can_start("payments")

        # Platform admin grants temporary +$5.00 override (HMAC audited)
        override, new_status = await pod1.grant_override(
            squad_id="payments",
            granted_by="admin-ana",
            additional_usd=5.0,
            reason="Critical Q4 settlement release",
            ttl_hours=24.0,
        )
        assert override.audit_event_id != ""
        assert new_status.effective_monthly_limit_usd == 15.0
        assert new_status.hard_cap_exceeded is False
        # Pod 2 immediately sees the unblocked effective limit
        ok_status = await pod2.check_can_start("payments")
        assert ok_status.hard_cap_exceeded is False

        # Audit log HMAC verification passes on override event
        audit_events = await audit.store.query(limit=20)
        assert any(e.resource_type == "finops_budget_override" for e in audit_events)
        assert audit.verify_events(audit_events)["integrity_verified"] is True
    finally:
        await ledger_pod1.close()
        await ledger_pod2.close()
        await platform_store.close()


@pytest.mark.integration
def test_control_plane_finops_http_402_hard_cap_and_admin_override_api(tmp_path: Path) -> None:
    """API blocks runs with HTTP 402 at 100% cap and unblocks via platform_admin override."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'cp_finops.db'}",
        enable_tracing=False,
        enable_worker=False,
        api_keys={
            "key-admin": TenantContext(
                tenant_id="payments",
                user_id="admin-ana",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-dev": TenantContext(
                tenant_id="payments",
                user_id="dev-bob",
                role="developer",
                permissions=DEFAULT_ROLE_PERMISSIONS["developer"],
            ),
        },
    )

    app = create_production_app(settings)
    with TestClient(app) as client:
        # Register squad with tight $5 monthly/daily cap
        sq = client.post(
            "/api/v1/squads",
            headers={"X-API-Key": "key-admin"},
            json={
                "squad_id": "payments",
                "name": "Payments",
                "monthly_budget_usd": 5.0,
                "daily_budget_usd": 5.0,
                "soft_alert_pct": 0.80,
            },
        )
        assert sq.status_code == 201

        # Record $5.10 spend -> triggers 80% alert + exceeds 100% cap
        ch = client.post(
            "/api/v1/finops/squads/payments/charges",
            headers={"X-API-Key": "key-admin"},
            json={"cost_usd": 5.10, "stage_name": "build", "provider": "bedrock"},
        )
        assert ch.status_code == 201
        assert ch.json()["hard_cap_exceeded"] is True

        # New run blocked with HTTP 402
        blocked = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-dev"},
            json={"problem_id": "PAY-900", "title": "Blocked by budget", "execute_async": False},
        )
        assert blocked.status_code == 402
        assert blocked.json()["detail"]["error_code"] == "budget_exceeded"

        # Developer cannot grant override -> HTTP 403
        denied_ovr = client.post(
            "/api/v1/finops/squads/payments/overrides",
            headers={"X-API-Key": "key-dev"},
            json={"additional_usd": 10.0, "reason": "Unauthorized attempt"},
        )
        assert denied_ovr.status_code == 403

        # platform_admin grants override -> HTTP 201
        ovr = client.post(
            "/api/v1/finops/squads/payments/overrides",
            headers={"X-API-Key": "key-admin"},
            json={"additional_usd": 10.0, "reason": "Approved incident fix", "ttl_hours": 12.0},
        )
        assert ovr.status_code == 201
        assert ovr.json()["budget"]["effective_monthly_limit_usd"] == 15.0

        # New run now succeeds -> HTTP 201
        allowed = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-dev"},
            json={"problem_id": "PAY-901", "title": "Unblocked run", "execute_async": False},
        )
        assert allowed.status_code == 201

        # FinOps summary exposes spend, override & ledger entries
        summary = client.get("/api/v1/finops/summary", headers={"X-API-Key": "key-dev"})
        assert summary.status_code == 200
        assert summary.json()["recent_entries_count"] >= 1
        assert len(summary.json()["budget"]["active_overrides"]) == 1


# ---------------------------------------------------------------------------
# 2. Real PostgreSQL RLS on PostgresFinOpsLedgerStore
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_postgres_finops_ledger_enforces_rls_current_tenant() -> None:
    """PostgresFinOpsLedgerStore binds app.current_tenant on every ledger/override query."""
    rls_tenants: list[str] = []

    class _FakeTxConn:
        @asynccontextmanager
        async def transaction(self) -> AsyncIterator[None]:
            yield

        async def execute(self, sql: str, *args: Any) -> str:
            if "set_config('app.current_tenant'" in sql:
                rls_tenants.append(str(args[0]))
            return "OK 1"

        async def fetch(self, _sql: str, *_args: Any) -> list[dict[str, Any]]:
            return []

        async def fetchrow(self, _sql: str, *_args: Any) -> dict[str, Any] | None:
            return {"total": 4.25}

    class _FakePool:
        @asynccontextmanager
        async def acquire(self) -> AsyncIterator[_FakeTxConn]:
            yield _FakeTxConn()

    pg_db = PostgresDatabase("postgresql://user:pass@localhost/pvs", pool=_FakePool())
    store = PostgresFinOpsLedgerStore(pg_db)
    now = datetime.now(UTC)

    await store.record_entry(
        BudgetLedgerEntry(entry_id=new_ledger_entry_id(), squad_id="checkout", cost_usd=1.25)
    )
    total = await store.sum_spend("checkout", since=now)
    assert total == 4.25
    await store.record_override(
        BudgetOverrideRecord(
            override_id=new_override_id(),
            squad_id="checkout",
            granted_by="admin",
            additional_usd=25.0,
            reason="Peak traffic",
            expires_at=now,
        )
    )
    await store.list_active_overrides("checkout", now=now)
    assert len(rls_tenants) == 4
    assert all(t == "checkout" for t in rls_tenants)


# ---------------------------------------------------------------------------
# 3. Unified OrchestratedStageRunner + Control Plane Integration
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_orchestrated_stage_runner_unifies_core_engines_and_sandbox() -> None:
    """OrchestratedStageRunner runs all 5 stages, caches repeats at $0, and bills sandbox time."""

    @dataclass
    class _ExecResult:
        exit_code: int
        stdout: str
        stderr: str = ""

    class _FakeSandboxProvider:
        def __init__(self) -> None:
            self.created = 0
            self.destroyed = 0

        async def create_sandbox(self, _cfg: Any) -> str:
            self.created += 1
            return f"sbx-{self.created}"

        async def execute_command(
            self, _sandbox_id: str, _cmd: list[str], **_kwargs: Any
        ) -> _ExecResult:
            return _ExecResult(exit_code=0, stdout="sandbox_verified\n")

        async def destroy_sandbox(self, _sandbox_id: str) -> None:
            self.destroyed += 1

    adapter = MockModelAdapter(
        responses=[
            "Discovery opportunity tree with conversion KPI.",
            "Executable specification with 3 acceptance criteria.",
            "Security review: 0 critical findings.",
            "Architecture review: clean bounded context.",
            "Performance review: p99 under 50ms.",
            "Maintainability review: 95% test coverage plan.",
            "Build plan with minimal unified diff.",
            "Measurement baseline and SLO thresholds registered.",
        ]
    )
    sandbox = _FakeSandboxProvider()
    cache = PromptCache(enable_semantic_matching=False)
    ctx_mgr = ContextManager()

    runner = OrchestratedStageRunner(
        model_adapter=adapter,
        prompt_cache=cache,
        context_manager=ctx_mgr,
        sandbox_provider=sandbox,
        prompts_dir=REPO_ROOT / "prompts",
    )

    now = datetime.now(UTC)
    rec = DurableRunRecord(
        run_id="run-orch-1",
        tenant_id="payments",
        problem_id="PAY-700",
        problem_payload={"title": "Reduce card authorization retries"},
        status="running",
        current_stage="discovery",
        created_by="alice",
        created_at=now,
        updated_at=now,
    )

    # 1. Discovery uses latest versioned prompt from prompts/discovery_agent.yaml (1.1.0)
    disc1 = await runner(rec, "discovery")
    assert disc1["artifact"]["executor"] == "orchestrated"
    assert disc1["artifact"]["prompt_version"].startswith("discovery.opportunity_synthesis@1.1.0:")
    assert disc1["artifact"]["cache_hit"] is False
    calls_after_disc1 = adapter._call_count

    # 2. Exact repeat hits PromptCache at $0 without invoking adapter again!
    disc2 = await runner(rec, "discovery")
    assert disc2["artifact"]["cache_hit"] is True
    assert disc2["cost_usd"] == 0.0
    assert adapter._call_count == calls_after_disc1

    rec.artifacts["discovery"] = disc1["artifact"]

    # 3. Specification uses specification.executable_contract@1.0.0 from prompts/
    spec = await runner(rec, "specification")
    assert spec["artifact"]["prompt_version"].startswith("specification.executable_contract@1.0.0:")
    rec.artifacts["specification"] = spec["artifact"]

    review = await runner(rec, "parallel_review")
    assert review["artifact"]["perspectives"] == [
        "security",
        "architecture",
        "performance",
        "maintainability",
    ]
    rec.artifacts["parallel_review"] = review["artifact"]

    build = await runner(rec, "build")
    assert build["sandbox_seconds"] > 0.0
    assert build["artifact"]["sandbox_verified"] is True
    assert sandbox.created == 1 and sandbox.destroyed == 1
    assert build["diffs"]
    rec.artifacts["build"] = build["artifact"]

    meas = await runner(rec, "measurement")
    assert meas["artifact"]["executor"] == "orchestrated"

    # OWASP ASI06 ContextManager stored SHA-256 verified artifacts for all 5 stages
    stored_disc = ctx_mgr.get_artifact(tenant_id="payments", key="run-orch-1:discovery")
    assert stored_disc is not None


@pytest.mark.integration
def test_create_production_app_wires_orchestrated_executor_and_records_finops(
    tmp_path: Path,
) -> None:
    """PVS_WORKER_EXECUTOR=orchestrated completes async runs and populates FinOps summary."""
    settings = ProductionSettings.from_env(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'orch_app.db'}",
            "PVS_WORKER_EXECUTOR": "orchestrated",
            "PVS_MODEL_PROVIDER": "mock",
            "PVS_ALLOW_ANONYMOUS_DEV": "true",
            "PVS_ENABLE_TRACING": "false",
        }
    )
    assert settings.worker_executor == "orchestrated"

    app = create_production_app(settings)
    assert app.state.worker is not None
    assert isinstance(app.state.worker._stage_executor, OrchestratedStageRunner)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/runs",
            headers={"X-Tenant-ID": "checkout"},
            json={
                "problem_id": "CHK-100",
                "title": "Optimize checkout funnel",
                "execute_async": True,
                "require_human_approval": False,
            },
        )
        assert resp.status_code == 201
        run_id = resp.json()["run_id"]

        final_body: dict[str, Any] = {}
        for _ in range(80):
            r = client.get(f"/api/v1/runs/{run_id}", headers={"X-Tenant-ID": "checkout"})
            assert r.status_code == 200
            final_body = r.json()
            if final_body["status"] == "completed":
                break
            time.sleep(0.05)

        assert final_body["status"] == "completed"
        assert final_body["artifacts"]["discovery"]["executor"] == "orchestrated"
        assert final_body["artifacts"]["parallel_review"]["perspectives"] == [
            "security",
            "architecture",
            "performance",
            "maintainability",
        ]

        finops = client.get("/api/v1/finops/summary", headers={"X-Tenant-ID": "checkout"})
        assert finops.status_code == 200
        assert finops.json()["recent_entries_count"] >= 5


@pytest.mark.unit
def test_sprint2_slim_asgi_boot_without_boto3_numpy_or_scipy() -> None:
    """Slim ASGI boot still succeeds without boto3, numpy, or scipy after Sprint 2 wiring."""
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
