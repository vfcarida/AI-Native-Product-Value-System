"""End-to-end offline checkpoint/restore fidelity tests for EnhancedAgentLoop (W4-03 / AR-1)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    EventBasedStrategy,
    KeepRecentPolicy,
    StepBasedStrategy,
)
from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.memory_manager import MemoryBudget, MemoryManager
from product_value_system.harness.quality_tracker import QualityTracker
from product_value_system.harness.serialization import StateSerializer
from product_value_system.harness.storage.memory_storage import InMemoryStorage
from product_value_system.harness.storage.sqlite_storage import SQLiteStorage

pytestmark = pytest.mark.integration

SAMPLE_CP_FIXTURE = Path("tests/fixtures/harness/sample_checkpoints/discovery_step5_v1.json")


def _complex_executor(
    captured_step5: dict[str, Any] | None = None,
) -> Any:
    async def _run(
        task: str, step: int, state: dict[str, Any], _ctx: dict[str, Any]
    ) -> StepOutcome:
        log = list(state.get("records", []))
        running_sum = Decimal(state.get("running_sum", Decimal("0.00"))) + Decimal(f"{step}.25")
        tags = set(state.get("tags", set())) | {f"phase_{(step - 1) // 3}"}
        log.append({"step": step, "task": task, "val": step * 10})
        patch = {"records": log, "running_sum": running_sum, "tags": tags}
        if captured_step5 is not None and step == 5:
            snap = copy.deepcopy(state)
            snap.update(copy.deepcopy(patch))
            captured_step5.clear()
            captured_step5.update(snap)
        return StepOutcome(
            thought=f"Step {step}: analyze record and verify cumulative decimal sum.",
            action=f"accumulate_{step}",
            result={"final_sum": str(running_sum), "count": len(log), "tags": sorted(tags)},
            success=True,
            done=(step >= 10),
            event="tool_call_complete" if step in {3, 7} else None,
            state_patch=patch,
        )

    return _run


async def test_sqlite_checkpoint_restore_deep_equality_and_identical_output(tmp_path: Path) -> None:
    db = tmp_path / "fidelity.db"
    storage = SQLiteStorage(db)
    cp_mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(5))
    captured_step5: dict[str, Any] = {}
    seed = {
        "run_uid": uuid4(),
        "started_at": datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
        "coords": (1, 2, 3),
        "artifact_path": Path("reports/out.json"),
    }

    loop1 = EnhancedAgentLoop(
        agent_type="discovery",
        checkpoint_manager=cp_mgr,
        memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=4000)),
        quality_tracker=QualityTracker(),
        step_executor=_complex_executor(captured_step5),
        max_steps=10,
    )
    full_result = await loop1.run("Complex discovery workflow", context=seed)
    checkpoints = await cp_mgr.list_checkpoints(agent_type="discovery")
    step5_cp = next(cp for cp in checkpoints if cp.step_number == 5)
    raw_envelope = await cp_mgr.load_checkpoint(step5_cp.checkpoint_id)
    assert raw_envelope["user_state"] == captured_step5

    # Reopen SQLite from scratch to verify true disk durability.
    await storage.close()
    reopened = SQLiteStorage(db)
    cp_mgr2 = CheckpointManager(storage=reopened, strategy=StepBasedStrategy(5))
    loop2 = EnhancedAgentLoop(
        agent_type="discovery",
        checkpoint_manager=cp_mgr2,
        memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=4000)),
        quality_tracker=QualityTracker(),
        step_executor=_complex_executor(),
        max_steps=10,
    )
    resumed = await loop2.resume(step5_cp.checkpoint_id)
    assert resumed.success is True
    assert resumed.total_steps == 5
    assert resumed.output == full_result.output
    await reopened.close()


async def test_checkpoint_restore_across_100_scenarios_ar16() -> None:
    storage = InMemoryStorage()
    failures: list[tuple[int, str]] = []
    for i in range(100):
        mgr = CheckpointManager(
            storage=storage,
            strategy=StepBasedStrategy(5),
            cleanup_policy=KeepRecentPolicy(keep=200),
        )
        loop_a = EnhancedAgentLoop(
            agent_type=f"agent_{i}",
            checkpoint_manager=mgr,
            memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=1500)),
            quality_tracker=QualityTracker(),
            step_executor=_complex_executor(),
            max_steps=10,
        )
        try:
            baseline = await loop_a.run(f"Scenario task {i}")
            step5 = next(
                cp
                for cp in await mgr.list_checkpoints(agent_type=f"agent_{i}")
                if cp.step_number == 5
            )
            loop_b = EnhancedAgentLoop(
                agent_type=f"agent_{i}",
                checkpoint_manager=mgr,
                memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=1500)),
                quality_tracker=QualityTracker(),
                step_executor=_complex_executor(),
                max_steps=10,
            )
            resumed = await loop_b.resume(step5.checkpoint_id)
            assert resumed.output == baseline.output
            assert resumed.total_steps == 5
        except Exception as exc:
            failures.append((i, str(exc)))

    success_rate = (100 - len(failures)) / 100.0
    assert success_rate >= 0.999, f"Restore success rate {success_rate:.2%}: {failures[:3]}"


@pytest.mark.parametrize("agent_type", ["discovery", "validation", "planning"])
async def test_checkpoint_restore_for_core_agent_roles(agent_type: str, tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / f"{agent_type}.db")
    mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(3))
    loop = EnhancedAgentLoop(agent_type=agent_type, checkpoint_manager=mgr, max_steps=6)
    res1 = await loop.run(f"Run {agent_type} stage")
    step3 = next(c for c in await mgr.list_checkpoints(agent_type=agent_type) if c.step_number == 3)
    res2 = await loop.resume(step3.checkpoint_id)
    assert res2.success is True
    assert res2.total_steps == 3
    assert res2.output == res1.output
    await storage.close()


@pytest.mark.parametrize("fmt", ["messagepack", "json"])
@pytest.mark.parametrize("compression", ["never", "always"])
async def test_checkpoint_restore_serializer_matrix(
    fmt: Any, compression: Any, tmp_path: Path
) -> None:
    storage = SQLiteStorage(tmp_path / f"{fmt}_{compression}.db")
    mgr = CheckpointManager(
        storage=storage,
        strategy=StepBasedStrategy(5),
        serializer=StateSerializer(fmt=fmt, compression=compression),
    )
    loop = EnhancedAgentLoop(
        agent_type="matrix", checkpoint_manager=mgr, step_executor=_complex_executor(), max_steps=10
    )
    r1 = await loop.run("Matrix task")
    r2 = await loop.resume(r1.checkpoint_ids[0])
    assert r2.output == r1.output
    await storage.close()


async def test_incremental_checkpoint_restore_on_sqlite(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "inc.db")
    mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(2), enable_incremental=True)
    loop = EnhancedAgentLoop(
        agent_type="inc", checkpoint_manager=mgr, step_executor=_complex_executor(), max_steps=10
    )
    r1 = await loop.run("Incremental run")
    assert len(r1.checkpoint_ids) == 5
    r2 = await loop.resume(r1.checkpoint_ids[2])  # step 6
    assert r2.total_steps == 4
    assert r2.output == r1.output
    await storage.close()


async def test_event_based_checkpoint_resume() -> None:
    mgr = CheckpointManager(
        storage=InMemoryStorage(),
        strategy=EventBasedStrategy(events=["tool_call_complete"]),
    )
    loop = EnhancedAgentLoop(
        agent_type="evt", checkpoint_manager=mgr, step_executor=_complex_executor(), max_steps=10
    )
    r1 = await loop.run("Event checkpoint run")
    steps = sorted(
        [(await mgr.load_checkpoint_with_metadata(cid))[1].step_number for cid in r1.checkpoint_ids]
    )
    assert steps == [3, 7]
    r2 = await loop.resume(r1.checkpoint_ids[1])
    assert r2.total_steps == 3
    assert r2.output == r1.output


async def test_sample_checkpoint_fixture_roundtrip_and_resume() -> None:
    fixture_data = json.loads(SAMPLE_CP_FIXTURE.read_text(encoding="utf-8"))
    mgr = CheckpointManager(storage=InMemoryStorage())
    cp_id = await mgr.save_checkpoint(
        fixture_data,
        {"agent_type": fixture_data["agent_type"], "step_number": fixture_data["step_number"]},
    )
    loop = EnhancedAgentLoop(agent_type="discovery", checkpoint_manager=mgr, max_steps=10)
    resumed = await loop.resume(cp_id)
    assert resumed.success is True
    assert resumed.total_steps == 5
    assert resumed.final_state["phase"] == "evidence_synthesis"


async def test_crash_mid_workflow_recovers_cleanly_from_latest_checkpoint() -> None:
    mgr = CheckpointManager(storage=InMemoryStorage(), strategy=StepBasedStrategy(4))
    crash_flag = {"boom": True}

    def crashing_executor(
        _t: str, step: int, state: dict[str, Any], _c: dict[str, Any]
    ) -> StepOutcome:
        if step == 7 and crash_flag["boom"]:
            raise RuntimeError("simulated worker crash")
        total = int(state.get("total", 0)) + step
        return StepOutcome(
            thought="Working",
            action="sum",
            result=total,
            done=(step == 10),
            state_patch={"total": total},
        )

    loop = EnhancedAgentLoop(
        agent_type="worker", checkpoint_manager=mgr, step_executor=crashing_executor, max_steps=10
    )
    with pytest.raises(RuntimeError, match="simulated worker crash"):
        await loop.run("Sum 1..10")

    latest = (await mgr.list_checkpoints(agent_type="worker"))[0]
    assert latest.step_number == 4
    crash_flag["boom"] = False
    recovered = await loop.resume(latest.checkpoint_id)
    assert recovered.success is True
    assert recovered.output == 55
    assert recovered.total_steps == 6


@pytest.mark.parametrize("resume_step", [2, 6, 8])
async def test_resume_from_multiple_intermediate_steps(resume_step: int) -> None:
    mgr = CheckpointManager(storage=InMemoryStorage(), strategy=StepBasedStrategy(2))
    loop = EnhancedAgentLoop(
        agent_type="multi", checkpoint_manager=mgr, step_executor=_complex_executor(), max_steps=10
    )
    full = await loop.run("Multi resume")
    target = next(
        c for c in await mgr.list_checkpoints(agent_type="multi") if c.step_number == resume_step
    )
    resumed = await loop.resume(target.checkpoint_id)
    assert resumed.total_steps == 10 - resume_step
    assert resumed.output == full.output
