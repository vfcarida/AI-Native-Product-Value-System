"""Workflow, EnhancedAgentLoop, ReActPattern, OTel, and SQL migration integration tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from product_value_system.agents.patterns.react_pattern import ReActPattern
from product_value_system.harness import EnhancedAgentLoop
from product_value_system.orchestrator import (
    RecoveryStrategy,
    SagaCoordinator,
    SagaFailedError,
    SagaPersistence,
    SagaState,
    SagaStep,
    execute_workflow_with_saga,
)

pytestmark = pytest.mark.integration

MIGRATION_PATH = (
    Path(__file__).resolve().parents[2] / "migrations" / "postgres" / "008_saga_tables.sql"
)


class _StubReActLLM:
    async def generate(self, _prompt: str, **_kwargs: Any) -> dict[str, Any]:
        return {
            "text": "Thought: Evaluate synthetic priority.\nFinal Answer: Feature Alpha ranks #1",
            "tokens_used": 18,
        }


async def test_enhanced_agent_loop_execute_with_saga_success() -> None:
    loop = EnhancedAgentLoop(agent_type="value-analyst")
    store = SagaPersistence("sqlite:///:memory:")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    result = await loop.execute_with_saga(
        "harness-saga-1",
        [
            {"step_id": "score", "action": lambda: {"rice": 84}},
            {"step_id": "persist", "action": lambda prev: {"saved": prev["score"]["rice"]}},
        ],
        coordinator=coord,
        metadata={"release": "4.18.0"},
    )
    assert result.status == SagaState.COMPLETED
    assert result.outputs["persist"] == {"saved": 84}
    hist = await coord.get_history("harness-saga-1")
    assert hist.saga.metadata == {"agent_type": "value-analyst", "release": "4.18.0"}
    await store.close()


async def test_enhanced_agent_loop_execute_with_saga_rollback_default_coordinator() -> None:
    loop = EnhancedAgentLoop(agent_type="release-bot")
    undone: list[str] = []
    with pytest.raises(SagaFailedError) as exc_info:
        await loop.execute_with_saga(
            "harness-saga-fail",
            [
                SagaStep("reserve", lambda: "slot-1", lambda: undone.append("reserve")),
                SagaStep("deploy", lambda: (_ for _ in ()).throw(RuntimeError("gate rejected"))),
            ],
        )
    assert exc_info.value.compensated_steps == ["reserve"]
    assert undone == ["reserve"]


async def test_react_pattern_wrapped_in_saga_with_downstream_rollback() -> None:
    pattern = ReActPattern(llm_adapter=_StubReActLLM())
    board: dict[str, str] = {}
    coord = SagaCoordinator(trace_integration=False)

    async def _reason() -> str:
        outcome = await pattern.execute("Rank Feature Alpha", {})
        return outcome.output

    def _publish(prev: dict[str, Any]) -> dict[str, str]:
        board["top"] = str(prev["reason"])
        return {"record_id": "top"}

    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga(
            "react-saga-1",
            [
                SagaStep("reason", _reason, action_type="llm.call"),
                SagaStep(
                    "publish_board",
                    _publish,
                    action_type="db.insert",
                    metadata={"compensation_context": {"record_id": "top", "store": board}},
                ),
                SagaStep("notify_webhook", lambda: (_ for _ in ()).throw(RuntimeError("503"))),
            ],
        )
    assert exc_info.value.compensated_steps == ["publish_board"]
    assert board == {}
    hist = await coord.get_history("react-saga-1")
    assert "Feature Alpha" in str(hist.steps[0].result)


async def test_execute_workflow_with_saga_rolls_back_dict_specs() -> None:
    coord = SagaCoordinator(trace_integration=False)
    log: list[str] = []
    with pytest.raises(SagaFailedError):
        await execute_workflow_with_saga(
            coord,
            "dict-wf-1",
            [
                {
                    "name": "a",
                    "execute": lambda: log.append("do:a"),
                    "compensation": lambda: log.append("undo:a"),
                },
                {
                    "name": "b",
                    "execute": lambda: log.append("do:b"),
                    "compensation": lambda: log.append("undo:b"),
                },
                {"name": "c", "execute": lambda: (_ for _ in ()).throw(RuntimeError("stop"))},
            ],
        )
    assert log == ["do:a", "do:b", "undo:b", "undo:a"]


async def test_execute_workflow_with_saga_mixed_strategy_forwarding() -> None:
    coord = SagaCoordinator(trace_integration=False, forward_retry_delay_ms=0.0)
    calls = 0

    def _flaky() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("reset")
        return "ok"

    res = await execute_workflow_with_saga(
        coord,
        "wf-mixed",
        [{"step_id": "fetch", "action": _flaky}],
        recovery_strategy=RecoveryStrategy.MIXED,
        retry_attempts=2,
    )
    assert res.outputs == {"fetch": "ok"}
    assert calls == 2


async def test_concurrent_mixed_success_and_failure_sagas_on_sqlite_wal(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'concurrent.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    state: dict[str, bool] = {}

    async def _run_one(idx: int) -> str:
        sid = f"conc-{idx}"
        should_fail = idx % 2 == 1

        async def _s1() -> str:
            await asyncio.sleep(0.001)
            state[sid] = True
            return sid

        async def _u1() -> None:
            state.pop(sid, None)

        async def _s2() -> str:
            if should_fail:
                raise RuntimeError("odd fails")
            return "ok"

        try:
            await coord.execute_saga(sid, [SagaStep("s1", _s1, _u1), SagaStep("s2", _s2)])
            return "COMPLETED"
        except SagaFailedError:
            return "COMPENSATED"

    outcomes = await asyncio.gather(*(_run_one(i) for i in range(20)))
    assert outcomes.count("COMPLETED") == 10
    assert outcomes.count("COMPENSATED") == 10
    assert sorted(state.keys()) == sorted(f"conc-{i}" for i in range(0, 20, 2))
    await store.close()


async def test_opentelemetry_spans_recorded_when_sdk_available() -> None:
    sdk_trace = pytest.importorskip("opentelemetry.sdk.trace")
    export_mod = pytest.importorskip("opentelemetry.sdk.trace.export")
    in_mem = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    from opentelemetry import trace

    exporter = in_mem.InMemorySpanExporter()
    provider = sdk_trace.TracerProvider()
    provider.add_span_processor(export_mod.SimpleSpanProcessor(exporter))
    orig_get_tracer = trace.get_tracer
    trace.get_tracer = provider.get_tracer  # type: ignore[assignment]
    try:
        coord = SagaCoordinator(trace_integration=True, compensation_initial_delay_ms=0.0)
        await coord.execute_saga("traced-1", [SagaStep("alpha", lambda: 1)])
        with pytest.raises(SagaFailedError):
            await coord.execute_saga(
                "traced-2",
                [
                    SagaStep("alpha", lambda: 1, lambda: None),
                    SagaStep("beta", lambda: (_ for _ in ()).throw(RuntimeError("e"))),
                ],
            )
    finally:
        trace.get_tracer = orig_get_tracer  # type: ignore[assignment]

    names = [span.name for span in exporter.get_finished_spans()]
    assert "saga.execute" in names
    assert "saga.step.alpha" in names
    assert "saga.compensate" in names
    assert "saga.compensate.alpha" in names


def test_postgres_migration_008_defines_expected_tables_and_guards() -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS sagas" in sql
    assert "CREATE TABLE IF NOT EXISTS saga_steps" in sql
    assert "CREATE TABLE IF NOT EXISTS saga_idempotency_keys" in sql
    assert "ON DELETE CASCADE" in sql
    assert "version" in sql
    assert "chk_sagas_status" in sql
    assert "chk_saga_steps_status" in sql
    assert "BEGIN;" in sql and "COMMIT;" in sql


async def test_saga_telemetry_forwarding_with_tags() -> None:
    events: list[tuple[str, Any, Any]] = []

    class _TaggedTelemetry:
        def record_metric(self, name: str, value: Any, tags: Any = None) -> None:
            events.append((name, value, tags))

    loop = EnhancedAgentLoop(agent_type="planner", telemetry_client=_TaggedTelemetry())
    await loop.execute_with_saga("tele-1", [SagaStep("step1", lambda: "done")])
    assert any(n == "saga.duration_ms" and t == {"saga_id": "tele-1"} for n, _, t in events)


async def test_existing_orchestrator_exports_remain_accessible() -> None:
    from product_value_system import orchestrator

    for sym in (
        "CheckpointManager",
        "ValueStreamOrchestrator",
        "ValueStreamStateMachine",
        "SagaCoordinator",
        "SagaPersistence",
        "SagaRecovery",
        "CompensationRegistry",
        "IdempotencyStore",
    ):
        assert hasattr(orchestrator, sym)
