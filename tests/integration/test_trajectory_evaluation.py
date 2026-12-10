"""Integration tests for W4-01 Harness capture, EVO-012 interop, and fixtures (offline)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from product_value_system.adapters.model_adapter import (
    Message,
    ModelChunk,
    ModelResponse,
    Tool,
    ToolCall,
    Usage,
)
from product_value_system.evaluation import (
    GoldenSample,
    RubricTrajectoryEvaluator,
    load_golden_trajectories,
)
from product_value_system.evaluation import (
    TrajectoryEvaluator as LegacyTrajectoryEvaluator,
)
from product_value_system.evaluation.trajectory import Trajectory
from product_value_system.evaluation.trajectory_evaluator import TrajectoryEvaluator
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.harness import Harness
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = [pytest.mark.integration]

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "config" / "trajectory_evaluation.yaml"
EVO012_TRAJ_DIR = REPO_ROOT / "golden_datasets" / "trajectories"
SAMPLES_DIR = REPO_ROOT / "tests" / "fixtures" / "sample_trajectories"
GOLDEN_REF_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "discovery_agent_trajectories.jsonl"
)
GOLDEN_SCHEMA_PATH = REPO_ROOT / "golden_datasets" / "schema.json"


class _StubModelAdapter:
    """Deterministic ModelAdapter returning scripted tool-call and final responses."""

    def __init__(self, responses: list[ModelResponse]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def invoke(
        self,
        messages: list[Message] | list[dict[str, Any]],  # noqa: ARG002
        tools: list[Tool] | None = None,  # noqa: ARG002
        temperature: float = 0.7,  # noqa: ARG002
        max_tokens: int | None = None,  # noqa: ARG002
        **kwargs: Any,  # noqa: ARG002
    ) -> ModelResponse:
        resp = self._responses[min(self.calls, len(self._responses) - 1)]
        self.calls += 1
        return resp

    async def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ModelChunk]:  # noqa: ARG002
        yield ModelChunk(delta="ok", finish_reason="stop")


def _make_harness(responses: list[ModelResponse]) -> Harness:
    ctx = ExecutionContext(run_id="run-w4-01", stage_name="discovery", agent_name="discovery")
    return Harness(context=ctx, model_adapter=_StubModelAdapter(responses))


@pytest.mark.asyncio
async def test_harness_captures_tool_and_final_steps_into_active_recorder() -> None:
    harness = _make_harness(
        [
            ModelResponse(
                content=(
                    "Thought: Based on the checkout latency task, first I will query checkout "
                    "metrics to collect baseline evidence."
                ),
                tool_calls=[
                    ToolCall(id="tc-1", name="query_checkout_metrics", arguments={"window": "30d"})
                ],
                usage=Usage(input_tokens=20, output_tokens=15, total_tokens=35),
                model="stub-model",
            ),
            ModelResponse(
                content=(
                    "Thought: Therefore, combining checkout metrics evidence (p95=420ms), "
                    "I will summarize the prioritized recommendation."
                ),
                usage=Usage(input_tokens=30, output_tokens=20, total_tokens=50),
                model="stub-model",
            ),
        ]
    )
    recorder = TrajectoryRecorder(enabled=True, storage_type="memory")
    task = "Analyze checkout latency and recommend optimization"
    async with recorder.capture_trajectory(task, "discovery", metadata={"expected_min_steps": 2}):
        await harness.invoke_model([{"role": "user", "content": task}])
        await harness.invoke_model(
            [{"role": "user", "content": "Checkout metrics returned p95=420ms."}]
        )
        trajectory = await recorder.finalize(success=True)

    assert trajectory.total_steps == 2
    assert trajectory.steps[0].action == "query_checkout_metrics"
    assert trajectory.steps[0].action_input == {"window": "30d"}
    assert trajectory.steps[1].action == "final_answer"

    evaluation = await TrajectoryEvaluator.from_config(CONFIG_PATH).evaluate(trajectory)
    assert evaluation.overall_score >= 70.0
    assert evaluation.passed is True
    assert len(evaluation.judge_results) == 4


@pytest.mark.asyncio
async def test_harness_skips_recording_when_recorder_disabled() -> None:
    harness = _make_harness(
        [ModelResponse(content="Done.", usage=Usage(5, 2, 7), model="stub-model")]
    )
    recorder = TrajectoryRecorder(enabled=False)
    async with recorder.capture_trajectory("Noop task", "discovery"):
        resp = await harness.invoke_model([{"role": "user", "content": "Hello"}])
    assert resp.content == "Done."
    assert recorder.last_trajectory is None


@pytest.mark.asyncio
async def test_harness_survives_recorder_hook_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _make_harness(
        [ModelResponse(content="Safe output.", usage=Usage(5, 3, 8), model="stub-model")]
    )
    recorder = TrajectoryRecorder(enabled=True)

    def _explode(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("disk controller reset")

    monkeypatch.setattr(recorder, "record_step_sync", _explode)
    async with recorder.capture_trajectory("Resilience task", "discovery"):
        resp = await harness.invoke_model([{"role": "user", "content": "Proceed safely"}])
    assert resp.content == "Safe output."


@pytest.mark.asyncio
async def test_all_25_evo012_golden_trajectories_bridge_and_evaluate() -> None:
    legacy_trajectories = load_golden_trajectories(EVO012_TRAJ_DIR)
    assert len(legacy_trajectories) >= 25
    evaluator = RubricTrajectoryEvaluator.from_config(CONFIG_PATH)
    results = await evaluator.evaluate_batch(legacy_trajectories)
    assert len(results) == len(legacy_trajectories)
    assert all(0.0 <= r.overall_score <= 100.0 for r in results)


@pytest.mark.asyncio
async def test_all_20_sample_trajectory_fixtures_load_and_score() -> None:
    files = sorted(SAMPLES_DIR.glob("*.json"))
    assert len(files) == 20
    evaluator = TrajectoryEvaluator.from_config(CONFIG_PATH)
    for path in files:
        traj = Trajectory.from_json(path.read_text(encoding="utf-8"))
        ev = await evaluator.evaluate(traj)
        assert ev.summary
        if path.name.startswith(("good_trajectory_", "error_recovery_")):
            assert ev.passed is True, f"Expected {path.name} to pass: {ev.summary}"
            assert not ev.anti_patterns, (
                f"Unexpected anti-patterns in {path.name}: {ev.anti_patterns}"
            )
        else:
            assert ev.passed is False, f"Expected {path.name} to fail: {ev.summary}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "expected_pattern"),
    [
        ("infinite_loop_15.json", "Infinite loop"),
        ("circular_reasoning_16.json", "Circular reasoning"),
        ("context_loss_17.json", "Context loss"),
        ("excessive_retries_18.json", "Excessive retries"),
        ("irrelevant_actions_19.json", "Irrelevant actions"),
    ],
)
async def test_synthetic_sample_fixtures_trigger_all_five_anti_patterns(
    filename: str,
    expected_pattern: str,
) -> None:
    traj = Trajectory.from_json((SAMPLES_DIR / filename).read_text(encoding="utf-8"))
    ev = await TrajectoryEvaluator.from_config(CONFIG_PATH).evaluate(traj)
    assert expected_pattern in ev.anti_patterns


def test_golden_dataset_schema_accepts_optional_expected_trajectory() -> None:
    schema = json.loads(GOLDEN_SCHEMA_PATH.read_text(encoding="utf-8"))
    sample_dict = {
        "id": "discovery-099",
        "version": 1,
        "created": "2026-12-10T10:00:00Z",
        "validated": "2026-12-10T10:00:00Z",
        "category": "happy-path",
        "tags": ["discovery", "trajectory"],
        "input": {"statement": "Analyze onboarding friction"},
        "expected_output": {"summary": "Prioritized actions"},
        "evaluation_rubric": {
            "clarity": {"weight": 1.0, "criteria": "Clear grounded recommendations."}
        },
        "pass_threshold": 0.75,
        "expected_trajectory": {
            "min_steps": 2,
            "max_steps": 6,
            "expected_actions": ["query_onboarding_metrics", "final_answer"],
            "disallowed_anti_patterns": ["Infinite loop", "Context loss"],
            "min_quality_score": 75.0,
            "reference_ratings": {"reasoning_quality": 4.5, "efficiency": 4.8},
        },
    }
    jsonschema.validate(instance=sample_dict, schema=schema)
    sample = GoldenSample.from_dict(sample_dict)
    assert sample.expected_trajectory is not None
    assert sample.expected_trajectory["min_steps"] == 2
    assert sample.to_dict()["expected_trajectory"]["min_quality_score"] == 75.0


@pytest.mark.asyncio
async def test_save_reload_jsonl_and_evo012_legacy_evaluator_interop(tmp_path: Path) -> None:
    raw_lines = [
        json.loads(line)
        for line in GOLDEN_REF_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    subset = [Trajectory.from_dict(row["trajectory"]) for row in raw_lines[:5]]
    archive = tmp_path / "batch.jsonl"
    Trajectory.save_jsonl(subset, archive)
    reloaded = Trajectory.load_jsonl(archive)
    assert len(reloaded) == 5

    legacy_eval = LegacyTrajectoryEvaluator()
    legacy_res = await legacy_eval.evaluate(reloaded[0].to_agent_trajectory())
    assert legacy_res.passed is True
