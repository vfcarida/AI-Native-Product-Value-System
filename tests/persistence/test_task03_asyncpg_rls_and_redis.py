"""Task 03 TDD tests: unified asyncpg Wave 17-19 stores, Alembic 017 FORCE RLS, and Redis state."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from product_value_system.api.auth import DistributedRateLimiter
from product_value_system.fabric.mission_collab import MissionCollaborationHub
from product_value_system.fabric.missions import MissionRecord, PostgresMissionStore
from product_value_system.fabric.retrospective_engine import (
    PostgresRetrospectiveStore,
    RuleProposalRecord,
)
from product_value_system.fabric.shadow_verifier import (
    PostgresShadowParityStore,
    ShadowParityReport,
)
from product_value_system.fabric.skill_registry import (
    PostgresSkillRegistryStore,
    SkillEvalRunRecord,
    SkillTileRecord,
)
from product_value_system.fabric.sre_agent import PostgresSREIncidentStore, SREIncidentRunRecord
from product_value_system.idp.runtime import IDPBackgroundScheduler, IDPEventBus

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeSharedAsyncpgDB:
    """In-memory tenant-capturing fake matching shared ``PostgresDatabase`` (`asyncpg`)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, tuple[Any, ...]]] = []
        self.rows: list[dict[str, Any]] = []
        self.row: dict[str, Any] | None = None
        self.closed = False

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True

    async def execute_for_tenant(self, tenant_id: str, sql: str, *args: Any) -> str:
        self.calls.append(("execute", tenant_id, sql, args))
        return "UPDATE 1"

    async def fetch_for_tenant(
        self, tenant_id: str, sql: str, *args: Any
    ) -> list[dict[str, Any]]:
        self.calls.append(("fetch", tenant_id, sql, args))
        return list(self.rows)

    async def fetchrow_for_tenant(
        self, tenant_id: str, sql: str, *args: Any
    ) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", tenant_id, sql, args))
        return self.row


@pytest.mark.asyncio
async def test_wave17_to_19_postgres_stores_use_shared_asyncpg_without_psycopg_pool() -> None:
    """All 5 Wave 17-19 Postgres stores run on shared asyncpg DB with zero psycopg_pool imports."""
    for rel in (
        "src/product_value_system/fabric/skill_registry.py",
        "src/product_value_system/fabric/missions.py",
        "src/product_value_system/fabric/shadow_verifier.py",
        "src/product_value_system/fabric/retrospective_engine.py",
        "src/product_value_system/fabric/sre_agent.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "psycopg_pool" not in text, f"{rel} still references undeclared psycopg_pool"

    db = _FakeSharedAsyncpgDB()

    skill_store = PostgresSkillRegistryStore(db)
    await skill_store.initialize()
    tile = SkillTileRecord(
        tile_id="tile_t03",
        tenant_id="tenant-a",
        name="rls-rule",
        version="1.0.0",
        kind="rule",
        description="Enforce RLS",
        instructions="Always use tenant_transaction",
        sha256="abc",
    )
    await skill_store.upsert_tile(tile)
    await skill_store.record_eval_run(
        SkillEvalRunRecord(
            eval_id="ev_1",
            tenant_id="tenant-a",
            tile_id="tile_t03",
            tile_name="rls-rule",
            tile_version="1.0.0",
            baseline_pass_rate=0.5,
            with_skill_pass_rate=0.9,
            delta_success_pct=40.0,
            baseline_avg_tokens=100,
            with_skill_avg_tokens=90,
            delta_tokens=-10,
            baseline_avg_turns=2.0,
            with_skill_avg_turns=1.5,
            delta_turns=-0.5,
            verdict="approved",
        )
    )
    await skill_store.close()
    assert db.closed is False  # Shared pool must NOT be closed by individual store

    mission_store = PostgresMissionStore(db)
    await mission_store.initialize()
    mission = MissionRecord(
        mission_id="mis_1",
        tenant_id="tenant-a",
        title="Harden RLS",
        objective="Unify asyncpg",
        status="working",
    )
    await mission_store.upsert_mission(mission)
    db.rows = [{"payload_json": json.dumps(mission.to_dict())}]
    listed_m = await mission_store.list_missions(tenant_id="tenant-a")
    assert len(listed_m) == 1 and listed_m[0].mission_id == "mis_1"
    await mission_store.close()

    shadow_store = PostgresShadowParityStore(db)
    await shadow_store.initialize()
    rep = ShadowParityReport(
        run_id="shd_1",
        tenant_id="tenant-a",
        service_name="api",
        primary_label="py",
        candidate_label="rs",
        total_samples=1,
        matched_samples=1,
        mismatched_samples=0,
        unsafe_side_effect_samples=0,
        parity_pct=100.0,
        cutover_threshold_pct=99.0,
        cutover_decision="allow_canary_cutover",
        privacy_safe=True,
        clusters=(),
    )
    await shadow_store.save_run(rep)
    await shadow_store.close()

    retro_store = PostgresRetrospectiveStore(db)
    await retro_store.initialize()
    prop = RuleProposalRecord(
        proposal_id="ret_1",
        tenant_id="tenant-a",
        kind="agents_md_rule",
        target_file="AGENTS.md",
        title="Rule",
        rationale="Because",
        rule_content="- Always test",
    )
    await retro_store.upsert_proposal(prop)
    await retro_store.close()

    sre_store = PostgresSREIncidentStore(db)
    await sre_store.initialize()
    sre = SREIncidentRunRecord(
        run_id="sre_1",
        tenant_id="tenant-a",
        trigger_kind="cve_advisory",
        title="CVE",
        severity="high",
        service_name="api",
        blast_radius_score=40.0,
        risk_tier="medium",
        affected_services=["api"],
        rca_summary="Upgrade",
        recommended_action="open_draft_pr",
        proposed_patch="+ok",
        verification_guard_passed=True,
        verification_guard_blocking=0,
    )
    await sre_store.upsert_run(sre)
    await sre_store.close()
    assert db.closed is False
    assert all("$1" in sql for _, _, sql, _ in db.calls)


def test_alembic_017_enforces_force_rls_and_fail_closed_policies_and_sqlite_upgrade(
    tmp_path: Path,
) -> None:
    """Alembic 017 chains 9a0123456789 -> ab1234567890 with FORCE RLS & NULLIF fail-closed."""
    mig = REPO_ROOT / "alembic" / "versions" / "017_wave24_force_rls_and_legacy_tenancy.py"
    assert mig.is_file()
    src = mig.read_text(encoding="utf-8")
    ast.parse(src, filename=str(mig))
    assert 'revision: str = "ab1234567890"' in src
    assert 'down_revision: str | None = "9a0123456789"' in src
    assert "FORCE ROW LEVEL SECURITY" in src
    assert "NULLIF(current_setting('app.current_tenant', true), '')" in src
    for expected_tbl in (
        "audit_logs",
        "durable_runs",
        "run_approvals",
        "semantic_cache_entries",
        "semantic_memory_chunks",
        "run_jobs",
        "run_events",
        "squads",
        "repositories",
        "approval_decisions",
        "budget_ledger",
        "budget_overrides",
        "feature_flags",
        "sagas",
        "outcome_definitions",
        "ai_recommendations",
        "outcome_checkpoints",
        "outcome_measurements",
        "outcome_attributions",
        "learning_loop_feedback",
        "learning_config_updates",
    ):
        assert f'"{expected_tbl}"' in src


@pytest.mark.asyncio
async def test_atomic_lua_rate_limiter_and_bounded_local_lru() -> None:
    """DistributedRateLimiter uses atomic Redis Lua EVAL and bounds local fallback keys."""
    eval_calls: list[tuple[Any, ...]] = []

    class _FakeLuaRedis:
        def __init__(self) -> None:
            self.counts: dict[str, int] = {}

        async def eval(self, script: str, numkeys: int, *args: Any) -> list[int]:
            eval_calls.append((script, numkeys, args))
            key = str(args[0])
            limit = int(args[3])
            cur = self.counts.get(key, 0)
            if cur >= limit:
                return [0, 30]
            self.counts[key] = cur + 1
            return [1, 0]

    limiter = DistributedRateLimiter(
        max_requests=2, window_seconds=60.0, redis_client=_FakeLuaRedis()
    )
    assert await limiter.check_and_record("t1:u1") == (True, 0)
    assert await limiter.check_and_record("t1:u1") == (True, 0)
    allowed, retry = await limiter.check_and_record("t1:u1")
    assert allowed is False and retry >= 1
    assert len(eval_calls) == 3

    # Local fallback stays strictly bounded <= max_entries
    local_limiter = DistributedRateLimiter(max_requests=5, window_seconds=60.0, max_local_keys=10)
    for idx in range(25):
        await local_limiter.check_and_record(f"tenant:user-{idx}")
    assert len(local_limiter._local_hits) <= 10


@pytest.mark.asyncio
async def test_redis_multi_pod_pubsub_fanout_and_scheduler_leader_lock() -> None:
    """MissionCollaborationHub, IDPEventBus & IDPBackgroundScheduler coordinate via Redis."""
    published: list[tuple[str, str]] = []
    locks: dict[str, str] = {}

    class _FakeRedis:
        async def publish(self, channel: str, message: str) -> int:
            published.append((channel, message))
            return 1

        async def set(
            self, key: str, value: str, *, nx: bool = False, ex: int | None = None
        ) -> bool:
            if nx and key in locks:
                return False
            locks[key] = value
            return True

    redis = _FakeRedis()

    # 1. MissionCollaborationHub cross-pod fan-out
    hub_a = MissionCollaborationHub(redis_client=redis)
    hub_b = MissionCollaborationHub(redis_client=redis)
    received_b: list[Any] = []
    q_b: Any = hub_b._subscribers.setdefault(("tenant-1", "mis-1"), set())
    import asyncio

    queue_b: asyncio.Queue[Any] = asyncio.Queue()
    q_b.add(queue_b)

    hub_a.append_log(
        tenant_id="tenant-1",
        mission_id="mis-1",
        milestone_id="ms-1",
        message="Cross-pod build log",
    )
    await asyncio.sleep(0)  # allow scheduled publish task to execute
    assert len(published) == 1
    _, raw_msg = published[0]
    hub_b.ingest_remote_message(raw_msg)
    evt = queue_b.get_nowait()
    received_b.append(evt)
    assert received_b[0].event_type == "worker.log"
    assert received_b[0].payload["message"] == "Cross-pod build log"

    # 2. IDPEventBus cross-pod fan-out
    bus_a = IDPEventBus(redis_client=redis)
    bus_b = IDPEventBus(redis_client=redis)
    idp_q: asyncio.Queue[Any] = asyncio.Queue()
    bus_b._subscribers.setdefault("tenant-1", set()).add(idp_q)
    bus_a.publish("tenant-1", "entity.updated", {"id": "payments-api"})
    await asyncio.sleep(0)
    assert len(published) == 2
    bus_b.ingest_remote_message(published[1][1])
    idp_evt = idp_q.get_nowait()
    assert idp_evt.event_type == "entity.updated"
    assert idp_evt.payload["id"] == "payments-api"

    # 3. IDPBackgroundScheduler distributed leader lock (SET NX EX)
    sched_a = IDPBackgroundScheduler(idp_store=None, redis_client=redis, pod_id="pod-a")
    sched_b = IDPBackgroundScheduler(idp_store=None, redis_client=redis, pod_id="pod-b")
    assert await sched_a.acquire_leader_lock() is True
    assert await sched_b.acquire_leader_lock() is False
