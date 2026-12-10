"""Unit tests for EnhancedAgentLoop orchestration, config loading, and degradation (W4-03)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from product_value_system.harness import CheckpointManager as LegacyCheckpointManager
from product_value_system.harness import EnhancedAgentLoop, EnhancedCheckpointManager
from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    HybridStrategy,
    StepBasedStrategy,
)
from product_value_system.harness.enhanced_harness import (
    EnhancedExecutionResult,
    StepOutcome,
    _as_mapping,
    _build_cleanup,
    _build_storage,
    _build_strategy,
)
from product_value_system.harness.memory_manager import (
    MemoryBudget,
    MemoryManager,
    RecencyStrategy,
    simple_tokenizer,
)
from product_value_system.harness.quality_tracker import (
    PVSMetricsTelemetryAdapter,
    QualityThresholds,
    QualityTracker,
)
from product_value_system.harness.storage.base import StorageUnavailableError
from product_value_system.harness.storage.memory_storage import InMemoryStorage

pytestmark = pytest.mark.unit


class _FailingAfterNStorage(InMemoryStorage):
    def __init__(self, fail_after: int = 1) -> None:
        super().__init__()
        self.fail_after = fail_after
        self.saves = 0

    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        self.saves += 1
        if self.saves > self.fail_after:
            raise PermissionError("permission denied (simulated disk failure)")
        await super().save(key, data, metadata)


class _UnhealthyStorage(InMemoryStorage):
    async def health_check(self) -> bool:
        return False


def test_harness_init_preserves_legacy_checkpoint_manager() -> None:
    assert LegacyCheckpointManager is not EnhancedCheckpointManager
    assert EnhancedCheckpointManager is CheckpointManager


def test_enhanced_loop_validates_init_args() -> None:
    with pytest.raises(ValueError, match="max_steps"):
        EnhancedAgentLoop(max_steps=0)
    with pytest.raises(ValueError, match="check_interval_steps"):
        EnhancedAgentLoop(check_interval_steps=0)


def test_step_outcome_coerce_from_mapping_and_instance() -> None:
    inst = StepOutcome(thought="t", action="a", result=1)
    assert StepOutcome.coerce(inst) is inst
    coerced = StepOutcome.coerce(
        {
            "thought": "t2",
            "action": "a2",
            "result": {"k": "v"},
            "message": "hello",
            "event": "tool_call_complete",
            "useful_tokens": 12,
            "state_patch": {"x": 1},
        }
    )
    assert coerced.action == "a2"
    assert coerced.event == "tool_call_complete"
    assert coerced.useful_tokens == 12


@pytest.mark.parametrize("kind", ["memory", "sqlite", "redis"])
def test_build_storage_variants(kind: str, tmp_path: Path) -> None:
    cfg: dict[str, Any] = {
        "type": kind,
        "path": str(tmp_path / "s.db"),
        "redis_url": "redis://localhost:6379/0",
    }
    store = _build_storage(cfg, redis_client=object() if kind == "redis" else None)
    assert store.storage_type == kind


def test_build_helpers_reject_unknown_types() -> None:
    with pytest.raises(TypeError):
        _as_mapping(123)
    with pytest.raises(ValueError, match="storage type"):
        _build_storage({"type": "s3"}, None)
    with pytest.raises(ValueError, match="strategy type"):
        _build_strategy({"type": "random"})
    with pytest.raises(ValueError, match="cleanup policy"):
        _build_cleanup({"policy": "random"})


@pytest.mark.parametrize("kind", ["time", "step", "event", "hybrid"])
def test_build_strategy_variants(kind: str) -> None:
    assert _build_strategy({"type": kind}) is not None


@pytest.mark.parametrize("policy", ["keep_recent", "ttl", "quota", "keep_recent_and_quota", "all"])
def test_build_cleanup_variants(policy: str) -> None:
    assert _build_cleanup({"policy": policy}) is not None


async def test_basic_execution_without_enhanced_components() -> None:
    loop = EnhancedAgentLoop(agent_type="discovery", max_steps=4)
    result = await loop.run("Simple discovery task")
    assert isinstance(result, EnhancedExecutionResult)
    assert result.success is True
    assert result.total_steps == 4
    assert result.checkpoints_created == 0
    assert result.degradation_events == []
    assert result.to_dict()["total_steps"] == 4


async def test_default_executor_honors_steps_hint_in_task() -> None:
    loop = EnhancedAgentLoop(agent_type="test")
    result = await loop.run("Run workflow with 6 steps")
    assert result.total_steps == 6


async def test_context_max_steps_overrides_task_hint() -> None:
    loop = EnhancedAgentLoop(agent_type="test", max_steps=10)
    result = await loop.run("Run workflow with 20 steps", context={"max_steps": 3})
    assert result.total_steps == 3


async def test_custom_async_step_executor_and_early_done() -> None:
    async def executor(
        task: str, step: int, state: dict[str, Any], _ctx: dict[str, Any]
    ) -> dict[str, Any]:
        acc = list(state.get("seen", [])) + [f"{task}:{step}"]
        return {
            "thought": "Proceeding",
            "action": "act",
            "result": acc,
            "done": step == 2,
            "state_patch": {"seen": acc},
        }

    loop = EnhancedAgentLoop(agent_type="planning", step_executor=executor, max_steps=10)
    res = await loop.run("go")
    assert res.success is True
    assert res.total_steps == 2
    assert res.output == ["go:1", "go:2"]


async def test_harness_creates_checkpoints_on_step_schedule() -> None:
    storage = InMemoryStorage()
    cp_mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(5))
    loop = EnhancedAgentLoop(agent_type="discovery", checkpoint_manager=cp_mgr)
    res = await loop.run("test task with 15 steps")
    assert res.checkpoints_created == 3
    assert len(res.checkpoint_ids) == 3
    listed = await cp_mgr.list_checkpoints(agent_type="discovery")
    assert sorted(c.step_number for c in listed) == [5, 10, 15]


async def test_harness_manual_checkpoint_and_error_when_disabled() -> None:
    disabled = EnhancedAgentLoop()
    with pytest.raises(RuntimeError, match="not enabled"):
        await disabled.save_manual_checkpoint({"a": 1})

    cp_mgr = CheckpointManager(storage=InMemoryStorage())
    enabled = EnhancedAgentLoop(agent_type="validation", checkpoint_manager=cp_mgr)
    cp_id = await enabled.save_manual_checkpoint({"a": 42}, step_number=3)
    assert await cp_mgr.load_checkpoint(cp_id) == {"a": 42}


async def test_harness_resume_continues_from_saved_step() -> None:
    storage = InMemoryStorage()
    cp_mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(4))
    mem = MemoryManager(budget=MemoryBudget(total_max_tokens=2000))
    qt = QualityTracker()
    loop1 = EnhancedAgentLoop(
        agent_type="discovery", checkpoint_manager=cp_mgr, memory_manager=mem, quality_tracker=qt
    )
    r1 = await loop1.run("workflow with 10 steps")
    step4_id = r1.checkpoint_ids[0]

    loop2 = EnhancedAgentLoop(
        agent_type="discovery",
        checkpoint_manager=cp_mgr,
        memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=2000)),
        quality_tracker=QualityTracker(),
    )
    r2 = await loop2.resume(step4_id)
    assert r2.success is True
    assert r2.resumed_from == step4_id
    assert r2.total_steps == 6
    assert r2.output == r1.output


async def test_harness_resume_with_context_override() -> None:
    cp_mgr = CheckpointManager(storage=InMemoryStorage(), strategy=StepBasedStrategy(2))
    loop = EnhancedAgentLoop(checkpoint_manager=cp_mgr, max_steps=4)
    r1 = await loop.run("task", context={"track_unmanaged_messages": True})
    r2 = await loop.resume(r1.checkpoint_ids[0], context={"max_steps": 5})
    assert r2.total_steps == 3


async def test_harness_resume_without_checkpoint_manager_raises() -> None:
    loop = EnhancedAgentLoop()
    with pytest.raises(RuntimeError, match="CheckpointManager"):
        await loop.resume("any_id")


async def test_harness_initialize_health_check() -> None:
    assert await EnhancedAgentLoop().initialize() is True
    healthy = EnhancedAgentLoop(checkpoint_manager=CheckpointManager(storage=InMemoryStorage()))
    assert await healthy.initialize() is True
    unhealthy = EnhancedAgentLoop(checkpoint_manager=CheckpointManager(storage=_UnhealthyStorage()))
    with pytest.raises(StorageUnavailableError):
        await unhealthy.initialize()


async def test_harness_memory_management_enforces_budget() -> None:
    mem = MemoryManager(
        budget=MemoryBudget(max_working_tokens=150, total_max_tokens=150, max_working_messages=10),
        pruning_strategy=RecencyStrategy(),
        tokenizer=simple_tokenizer,
    )
    loop = EnhancedAgentLoop(agent_type="test", memory_manager=mem, max_steps=20)
    res = await loop.run("Long task emitting many context messages")
    assert res.memory_prunes > 0
    assert mem.get_stats().utilization <= 1.0
    assert res.context_tokens <= 150


async def test_harness_quality_tracking_and_early_stop() -> None:
    def failing_step(_t: str, step: int, _s: dict[str, Any], _c: dict[str, Any]) -> StepOutcome:
        return StepOutcome(
            thought="Poor guess", action="retry", result={"score": 10}, success=False
        )

    qt = QualityTracker(
        thresholds=QualityThresholds(early_stop_quality=30, early_stop_consecutive_steps=4)
    )
    loop = EnhancedAgentLoop(
        agent_type="test",
        quality_tracker=qt,
        step_executor=failing_step,
        max_steps=12,
        stop_on_early_stop=True,
    )
    res = await loop.run("Bad run")
    assert res.stopped_early is True
    assert res.success is False
    assert res.total_steps == 4
    assert res.error_message is not None


async def test_graceful_degradation_on_checkpoint_failure() -> None:
    telemetry = PVSMetricsTelemetryAdapter()
    cp_mgr = CheckpointManager(
        storage=_FailingAfterNStorage(fail_after=1),
        strategy=StepBasedStrategy(2),
        max_retries=1,
        retry_base_delay_seconds=0.001,
    )
    loop = EnhancedAgentLoop(
        checkpoint_manager=cp_mgr,
        enable_graceful_degradation=True,
        telemetry_client=telemetry,
        max_steps=6,
    )
    res = await loop.run("task")
    assert res.success is True
    assert res.checkpoints_created == 1
    assert len(res.degradation_events) == 2
    assert any("checkpoint" in e.lower() for e in res.degradation_events)
    assert any(name == "harness.degradation" for name, _ in telemetry.events)


async def test_strict_mode_raises_on_checkpoint_failure() -> None:
    cp_mgr = CheckpointManager(
        storage=_FailingAfterNStorage(fail_after=0),
        strategy=StepBasedStrategy(1),
        max_retries=1,
    )
    loop = EnhancedAgentLoop(
        checkpoint_manager=cp_mgr, enable_graceful_degradation=False, max_steps=2
    )
    with pytest.raises(Exception, match="Failed to persist"):
        await loop.run("task")


async def test_graceful_degradation_on_memory_add_and_get_context_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mem = MemoryManager()
    called = {"truncate": 0}

    async def bad_add(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("prune failure")

    async def bad_get(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("context read failure")

    def count_trunc() -> int:
        called["truncate"] += 1
        return 0

    monkeypatch.setattr(mem, "add_message", bad_add)
    monkeypatch.setattr(mem, "get_context", bad_get)
    monkeypatch.setattr(mem, "truncate_fallback", count_trunc)
    loop = EnhancedAgentLoop(memory_manager=mem, enable_graceful_degradation=True, max_steps=2)
    res = await loop.run("task")
    assert res.success is True
    assert called["truncate"] >= 1
    assert any("memory" in e for e in res.degradation_events)


async def test_strict_mode_raises_on_memory_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    mem = MemoryManager()

    async def bad_add(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("mem boom")

    monkeypatch.setattr(mem, "add_message", bad_add)
    loop = EnhancedAgentLoop(memory_manager=mem, enable_graceful_degradation=False, max_steps=1)
    with pytest.raises(RuntimeError, match="mem boom"):
        await loop.run("task")


async def test_graceful_degradation_disables_crashing_quality_tracker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    qt = QualityTracker(max_consecutive_failures=3)

    async def bad_track(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("tracker crash")

    monkeypatch.setattr(qt, "track_step", bad_track)
    loop = EnhancedAgentLoop(quality_tracker=qt, enable_graceful_degradation=True, max_steps=5)
    res = await loop.run("task")
    assert res.success is True
    assert qt.disabled is True
    assert sum("quality_tracker" in e for e in res.degradation_events) == 3


async def test_strict_mode_raises_on_quality_tracker_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    qt = QualityTracker()

    async def bad_track(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("qt boom")

    monkeypatch.setattr(qt, "track_step", bad_track)
    loop = EnhancedAgentLoop(quality_tracker=qt, enable_graceful_degradation=False, max_steps=1)
    with pytest.raises(RuntimeError, match="qt boom"):
        await loop.run("task")


async def test_from_config_loads_repo_yaml_and_disabled_yaml(tmp_path: Path) -> None:
    # Point sqlite path to tmp_path copy so tests never dirty data/checkpoints/
    raw_yaml = Path("config/enhanced_harness.yaml").read_text(encoding="utf-8")
    db_file = (tmp_path / "cfg_cp.db").as_posix()
    cfg_file = tmp_path / "enhanced_harness.yaml"
    cfg_file.write_text(
        raw_yaml.replace("data/checkpoints/agent_checkpoints.db", db_file), encoding="utf-8"
    )

    loop = EnhancedAgentLoop.from_config(cfg_file, agent_type="discovery", max_steps=3)
    assert loop.checkpoint_manager is not None
    assert isinstance(loop.checkpoint_manager.strategy, HybridStrategy)
    assert loop.memory_manager is not None
    assert loop.quality_tracker is not None
    res = await loop.run("Run config check")
    assert res.success is True
    await loop.checkpoint_manager.storage.close()

    disabled_yaml = tmp_path / "disabled.yaml"
    disabled_yaml.write_text("enhanced_harness:\n  enabled: false\n", encoding="utf-8")
    off_loop = EnhancedAgentLoop.from_config(disabled_yaml, max_steps=2)
    assert off_loop.checkpoint_manager is None
    assert off_loop.memory_manager is None
    assert off_loop.quality_tracker is None
