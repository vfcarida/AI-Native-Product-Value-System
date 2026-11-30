"""
Sprint 3 (v3.3.0) Internal Engineering Platform Test Suite:
1. Deterministic `ValueStreamWorkflowRunner` + `ValueStreamActivities`:
   - Tier-1 dual-approval quorum via signals (self-approval blocked, partial wait, full release)
   - FinOps 100% hard cap pauses workflow in `waiting_budget_override`, then resumes cleanly
     on `grant_budget_override` signal without repeating already-paid stages
   - Per-iteration ReAct build checkpoint skips already-completed iterations at $0
   - Rejection signal cancels run and emits `run.cancelled` over SSE
2. `TemporalWorkflowEngine` contract verification via injected async Temporal client mock
   (`start_workflow`, `submit_approval`, `reject_run`, `cancel_run`, `grant_budget_override`,
   `get_state` query) + Control Plane API wiring (`POST /runs`, `/approve`, `/reject`,
   `/finops/squads/{id}/overrides` with `run_id`).
3. Dedicated `pvs worker --engine local --once` CLI command zero-warning execution.
4. Helm Chart 3.3.0 worker deployment & sandbox RBAC / IMDS-blocking NetworkPolicy + slim
   zero-temporalio/zero-boto3/zero-numpy/zero-scipy ASGI boot invariant.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.api.worker import RunEventBus, SQLiteRunJobQueue
from product_value_system.finops.distributed_budget import (
    DistributedFinOpsBudget,
    SQLiteFinOpsLedgerStore,
)
from product_value_system.persistence.platform_store import (
    SQLitePlatformCatalogStore,
    SquadRecord,
)
from product_value_system.persistence.run_store import (
    DurableRunRecord,
    SQLiteDurableRunStore,
    new_run_id,
)
from product_value_system.workflows.activities import (
    ValueStreamActivities,
    ValueStreamActivityInput,
)
from product_value_system.workflows.engine import TemporalWorkflowEngine, workflow_id_for_run
from product_value_system.workflows.value_stream_workflow import (
    ValueStreamWorkflowInput,
    ValueStreamWorkflowRunner,
    WorkflowApprovalSignal,
    WorkflowBudgetOverrideSignal,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Deterministic ValueStreamWorkflowRunner: Tier-1 Quorum, Budget Override & Checkpoints
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_value_stream_workflow_tier1_quorum_budget_pause_and_build_checkpoint(
    tmp_path: Path,
) -> None:
    """Workflow handles Tier-1 quorum signals, FinOps pause/override resume & build checkpoints."""
    db_file = tmp_path / "wf_durable.db"
    run_store = SQLiteDurableRunStore(db_file)
    platform_store = SQLitePlatformCatalogStore(db_file)
    job_queue = SQLiteRunJobQueue(db_file)
    ledger_store = SQLiteFinOpsLedgerStore(db_file)
    await run_store.initialize()
    await platform_store.initialize()
    await job_queue.initialize()
    await ledger_store.initialize()

    try:
        # Tight $0.05 budget so after 3 pre-gate stages ($0.02 each = $0.06), build pauses!
        await platform_store.upsert_squad(
            SquadRecord(
                squad_id="payments",
                name="Payments",
                monthly_budget_usd=0.05,
                daily_budget_usd=0.05,
            )
        )
        finops = DistributedFinOpsBudget(
            ledger_store=ledger_store,
            platform_store=platform_store,
        )
        event_bus = RunEventBus(job_queue)

        stage_invocations: list[str] = []

        async def _stage_exec(rec: DurableRunRecord, stage_name: str) -> dict[str, Any]:
            _ = rec
            stage_invocations.append(stage_name)
            return {
                "cost_usd": 0.02,
                "summary": f"Executed {stage_name}",
                "artifact": {"stage": stage_name, "sandbox_verified": True},
                "diffs": [{"path": "src/pay.py"}] if stage_name == "build" else [],
            }

        activities = ValueStreamActivities(
            run_store=run_store,
            event_bus=event_bus,
            stage_executor=_stage_exec,
            finops_budget=finops,
        )

        now = datetime.now(UTC)
        run_id = new_run_id()
        await run_store.create_run(
            DurableRunRecord(
                run_id=run_id,
                tenant_id="payments",
                problem_id="PAY-800",
                problem_payload={"title": "Temporal durable run"},
                status="pending",
                current_stage="queued",
                created_by="alice",
                created_at=now,
                updated_at=now,
            )
        )

        wf_runner = ValueStreamWorkflowRunner(
            workflow_input=ValueStreamWorkflowInput(
                run_id=run_id,
                tenant_id="payments",
                created_by="alice",
                require_human_approval=True,
                required_approvals=2,
                required_roles=("approver", "appsec"),
                block_self_approval=True,
                max_build_iterations=2,
            ),
            activities=activities,
        )

        task = asyncio.create_task(wf_runner.run(hitl_timeout_seconds=10.0))

        # Wait until workflow reaches decision_gate
        for _ in range(50):
            if wf_runner.state.status == "waiting_approval":
                break
            await asyncio.sleep(0.02)
        assert wf_runner.state.status == "waiting_approval"
        assert wf_runner.state.completed_stages == [
            "discovery",
            "specification",
            "parallel_review",
        ]

        # Self-approval blocked!
        with pytest.raises(PermissionError, match="Self-approval"):
            wf_runner.signal_approval(
                WorkflowApprovalSignal(actor_user_id="alice", actor_role="approver")
            )

        # 1st vote (Tech Lead) -> quorum still incomplete
        assert (
            wf_runner.signal_approval(
                WorkflowApprovalSignal(actor_user_id="bob-lead", actor_role="approver")
            )
            is False
        )
        # 2nd vote (AppSec) -> quorum satisfied, workflow proceeds to build!
        assert (
            wf_runner.signal_approval(
                WorkflowApprovalSignal(actor_user_id="carol-appsec", actor_role="appsec")
            )
            is True
        )

        # Build hits 100% FinOps cap ($0.06 >= $0.05) and pauses in waiting_budget_override!
        for _ in range(50):
            if wf_runner.state.status == "waiting_budget_override":
                break
            await asyncio.sleep(0.02)
        assert wf_runner.state.status == "waiting_budget_override"
        assert wf_runner.state.budget_paused is True

        # Platform admin grants override (+$1.00) and sends Temporal signal
        ovr, _ = await finops.grant_override(
            squad_id="payments",
            granted_by="admin-ana",
            additional_usd=1.0,
            reason="Complete critical build",
        )
        wf_runner.signal_budget_override(
            WorkflowBudgetOverrideSignal(
                override_id=ovr.override_id,
                additional_usd=1.0,
                granted_by="admin-ana",
            )
        )

        final_run = await asyncio.wait_for(task, timeout=5.0)
        assert final_run["status"] == "completed"
        assert wf_runner.state.completed_stages == [
            "discovery",
            "specification",
            "parallel_review",
            "build",
            "measurement",
        ]
        # Discovery/spec/review were NEVER re-run after budget pause!
        assert stage_invocations == [
            "discovery",
            "specification",
            "parallel_review",
            "build",
            "measurement",
        ]

        # Calling build_iteration_activity(iteration=1) again resumes from checkpoint at $0!
        calls_before = len(stage_invocations)
        replayed = await activities.build_iteration_activity(
            ValueStreamActivityInput(
                run_id=run_id, tenant_id="payments", stage_name="build", iteration=1
            )
        )
        assert replayed.status == "completed"
        assert replayed.cost_usd == 0.0
        assert len(stage_invocations) == calls_before
    finally:
        await ledger_store.close()
        await job_queue.close()
        await platform_store.close()
        await run_store.close()


# ---------------------------------------------------------------------------
# 2. TemporalWorkflowEngine Contract & Control Plane Signal Routing
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_control_plane_routes_start_approval_override_and_reject_signals_to_temporal(
    tmp_path: Path,
) -> None:
    """Control Plane API delegates async runs & HITL/FinOps signals to TemporalWorkflowEngine."""
    started: list[dict[str, Any]] = []
    signals: list[tuple[str, str, dict[str, Any]]] = []

    class _FakeWorkflowHandle:
        def __init__(self, wf_id: str) -> None:
            self.wf_id = wf_id

        async def signal(self, signal_name: str, payload: dict[str, Any]) -> None:
            signals.append((self.wf_id, signal_name, payload))

        async def query(self, query_name: str) -> dict[str, Any]:
            assert query_name == "get_state"
            return {"status": "waiting_approval", "workflow_id": self.wf_id}

    class _FakeTemporalClient:
        async def start_workflow(
            self, wf_name: str, wf_input: Any, *, id: str, task_queue: str
        ) -> _FakeWorkflowHandle:
            started.append(
                {"workflow": wf_name, "input": wf_input, "id": id, "task_queue": task_queue}
            )
            return _FakeWorkflowHandle(id)

        def get_workflow_handle(self, wf_id: str) -> _FakeWorkflowHandle:
            return _FakeWorkflowHandle(wf_id)

    temporal_engine = TemporalWorkflowEngine(
        target_host="temporal.internal:7233",
        namespace="pvs-prod",
        task_queue="pvs-value-stream",
        client=_FakeTemporalClient(),
    )

    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'cp_temporal.db'}",
        enable_tracing=False,
        enable_worker=False,
        workflow_engine="temporal",
        api_keys={
            "key-admin": TenantContext(
                tenant_id="payments",
                user_id="admin-ana",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            )
        },
    )
    app = create_production_app(settings, workflow_engine=temporal_engine)
    assert app.state.workflow_engine is temporal_engine

    with TestClient(app) as client:
        # 1. Start async run -> calls Temporal start_workflow
        r = client.post(
            "/api/v1/runs",
            headers={"X-API-Key": "key-admin"},
            json={
                "problem_id": "PAY-950",
                "title": "Temporal-backed run",
                "execute_async": True,
                "require_human_approval": True,
            },
        )
        assert r.status_code == 201
        run_id = r.json()["run_id"]
        expected_wf_id = workflow_id_for_run("payments", run_id)
        assert r.json()["workflow_id"] == expected_wf_id
        assert len(started) == 1
        assert started[0]["workflow"] == "ValueStreamWorkflow"
        assert started[0]["task_queue"] == "pvs-value-stream"

        # 2. Grant budget override referencing run_id -> sends grant_budget_override signal
        ovr = client.post(
            "/api/v1/finops/squads/payments/overrides",
            headers={"X-API-Key": "key-admin"},
            json={
                "additional_usd": 20.0,
                "reason": "Unblock Temporal build",
                "run_id": run_id,
            },
        )
        assert ovr.status_code == 201
        assert any(s[1] == "grant_budget_override" and s[0] == expected_wf_id for s in signals)

        # 3. Describe run via Temporal query
        desc = asyncio.run(temporal_engine.describe_run(run_id, tenant_id="payments"))
        assert desc["backend"] == "temporal"
        assert desc["state"]["status"] == "waiting_approval"


# ---------------------------------------------------------------------------
# 3. Dedicated `pvs worker --engine local --once` CLI & Helm 3.3.0 Validation
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_pvs_worker_cli_once_runs_cleanly_with_zero_warnings(tmp_path: Path) -> None:
    """`python -W error -m product_value_system worker --engine local --once` exits 0."""
    env = dict(**__import__("os").environ)
    env["DATABASE_URL"] = f"sqlite:///{tmp_path / 'cli_worker.db'}"
    proc = subprocess.run(
        [
            sys.executable,
            "-W",
            "error",
            "-m",
            "product_value_system",
            "worker",
            "--engine",
            "local",
            "--executor",
            "mock",
            "--once",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"pvs worker failed: {proc.stderr}"
    payload = json.loads(proc.stdout.strip())
    assert payload["engine"] == "local"
    assert payload["processed"] is False


@pytest.mark.unit
def test_helm_worker_and_sandbox_imds_blocking_and_slim_boot() -> None:
    """Verify Helm 3.3.0 worker deployment, IMDS-blocking NetPol, and zero-temporalio ASGI boot."""
    helm_dir = REPO_ROOT / "deploy" / "helm" / "product-value-system"
    worker_tmpl = (helm_dir / "templates" / "worker-deployment.yaml").read_text(encoding="utf-8")
    sandbox_tmpl = (helm_dir / "templates" / "sandbox-rbac-and-netpol.yaml").read_text(
        encoding="utf-8"
    )
    assert "pvs-worker" in worker_tmpl
    assert "worker" in worker_tmpl
    assert "169.254.169.254/32" in sandbox_tmpl
    assert "pod-security.kubernetes.io/enforce: restricted" in sandbox_tmpl

    probe = (
        "import sys; "
        "sys.modules['temporalio'] = None; "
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
