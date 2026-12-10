"""Unit tests for TrajectoryEvaluator, anti-patterns, and TrajectoryRecorder (W4-01)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from product_value_system.evaluation.judges import BaseJudge, JudgeResult
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep
from product_value_system.evaluation.trajectory_evaluator import (
    AntiPatternConfig,
    TrajectoryEvaluator,
    compute_agreement_metrics,
    detect_anti_patterns,
)
from product_value_system.orchestrator.trajectory_recorder import (
    TrajectoryRecorder,
    get_active_recorder,
    is_trajectory_capture_enabled,
)

pytestmark = [pytest.mark.unit]

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "config" / "trajectory_evaluation.yaml"
SAMPLES_DIR = REPO_ROOT / "tests" / "fixtures" / "sample_trajectories"
BASE = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


class _MockJudge(BaseJudge):
    def __init__(self, judge_name: str, score: float, max_score: float = 100.0) -> None:
        self._name = judge_name
        self._score = score
        self._max = max_score

    @property
    def scale_max(self) -> float:
        return self._max

    def name(self) -> str:
        return self._name

    async def judge(self, trajectory: Trajectory) -> JudgeResult:  # noqa: ARG002
        return JudgeResult(
            score=self._score, confidence=0.9, explanation="mock", max_score=self._max
        )


class _BoomJudge(BaseJudge):
    def __init__(self, judge_name: str = "broken") -> None:
        self._name = judge_name

    def name(self) -> str:
        return self._name

    async def judge(self, trajectory: Trajectory) -> JudgeResult:  # noqa: ARG002
        raise RuntimeError("judge crashed")


def _step(num: int, **kwargs: object) -> TrajectoryStep:
    defaults: dict[str, object] = {
        "timestamp": BASE + timedelta(seconds=num),
        "step_number": num,
        "observation": "Analyze checkout conversion drop.",
        "thought": f"Based on checkout conversion step {num}, analyze metric signal.",
        "action": f"checkout_tool_{num}",
        "action_input": {"step": num},
        "result": "ok",
    }
    defaults.update(kwargs)
    return TrajectoryStep(**defaults)  # type: ignore[arg-type]


def _traj(
    steps: list[TrajectoryStep], task: str = "Analyze checkout conversion drop"
) -> Trajectory:
    return Trajectory(
        steps=steps, metadata={"trajectory_id": "t-eval", "task": task, "agent_type": "discovery"}
    )


@pytest.mark.asyncio
async def test_evaluator_aggregates_100_scale_weighted_scores() -> None:
    evaluator = TrajectoryEvaluator(
        judges=[_MockJudge("j1", 80), _MockJudge("j2", 90), _MockJudge("j3", 70)],
        weights={"j1": 0.5, "j2": 0.3, "j3": 0.2},
    )
    res = await evaluator.evaluate(_traj([_step(1)]))
    assert res.overall_score == pytest.approx(81.0, abs=0.1)
    assert res.passed is True


@pytest.mark.asyncio
async def test_evaluator_aggregates_5_scale_weighted_scores() -> None:
    evaluator = TrajectoryEvaluator(
        judges=[_MockJudge("j1", 4.0, max_score=5.0), _MockJudge("j2", 5.0, max_score=5.0)],
        weights={"j1": 0.5, "j2": 0.5},
    )
    res = await evaluator.evaluate(_traj([_step(1)]))
    assert res.overall_score == pytest.approx(90.0, abs=0.1)


@pytest.mark.asyncio
async def test_evaluator_default_judges_and_from_config() -> None:
    ev_default = TrajectoryEvaluator()
    assert len(ev_default.judges) == 4
    ev_cfg = TrajectoryEvaluator.from_config(CONFIG_PATH)
    assert len(ev_cfg.judges) == 4
    assert ev_cfg.weights["reasoning_quality"] == 0.35
    assert ev_cfg.acceptable_quality_score == 70.0


@pytest.mark.asyncio
async def test_evaluator_from_config_can_disable_a_judge(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text("judges:\n  coherence:\n    enabled: false\n", encoding="utf-8")
    ev = TrajectoryEvaluator.from_config(cfg)
    assert [j.name() for j in ev.judges] == ["reasoning_quality", "efficiency", "error_recovery"]


@pytest.mark.asyncio
async def test_evaluator_tolerates_minority_judge_failure() -> None:
    ev = TrajectoryEvaluator(
        judges=[_MockJudge("a", 80), _MockJudge("b", 100), _BoomJudge("c")],
        weights={"a": 0.5, "b": 0.5, "c": 0.5},
    )
    res = await ev.evaluate(_traj([_step(1)]))
    assert "c" in res.failed_judges
    assert res.judge_results["c"].error == "judge crashed"
    assert res.overall_score == pytest.approx(90.0, abs=0.1)


@pytest.mark.asyncio
async def test_evaluator_raises_when_over_half_judges_fail() -> None:
    ev = TrajectoryEvaluator(judges=[_MockJudge("a", 80), _BoomJudge("b"), _BoomJudge("c")])
    with pytest.raises(RuntimeError, match="50%"):
        await ev.evaluate(_traj([_step(1)]))


@pytest.mark.asyncio
async def test_detect_anti_pattern_infinite_loop() -> None:
    steps = [_step(i, action="poll_status", action_input={"id": 1}) for i in range(1, 13)]
    ev = TrajectoryEvaluator(judges=[])
    res = await ev.evaluate(_traj(steps))
    assert "infinite loop" in [ap.lower() for ap in res.anti_patterns]
    assert res.passed is False


def test_infinite_loop_does_not_fire_at_exact_threshold() -> None:
    steps = [
        _step(
            i,
            action="poll_status",
            action_input={"id": i},
            thought=f"Unique checkout step {i} check.",
        )
        for i in range(1, 11)
    ]
    assert "Infinite loop" not in detect_anti_patterns(
        _traj(steps), AntiPatternConfig(infinite_loop_threshold=10)
    )


@pytest.mark.asyncio
async def test_detect_anti_pattern_excessive_retries() -> None:
    steps = [
        _step(i, action="fetch_api", action_input={"id": 1}, error="503 error") for i in range(1, 8)
    ]
    res = await TrajectoryEvaluator(judges=[]).evaluate(_traj(steps))
    assert "Excessive retries" in res.anti_patterns


def test_detect_anti_pattern_circular_reasoning() -> None:
    same = "We must check checkout metrics again because it is true for the same reason as before."
    steps = [_step(1, thought=same), _step(2, thought=same)]
    assert "Circular reasoning" in detect_anti_patterns(_traj(steps))


def test_detect_anti_pattern_context_loss_amnesia_and_repeat_read() -> None:
    s_amnesia = [_step(1), _step(2, thought="Wait, I forgot what we retrieved earlier.")]
    assert "Context loss" in detect_anti_patterns(_traj(s_amnesia))
    s_dup_read = [
        _step(1, action="search_checkout", action_input={"q": "drop"}),
        _step(2, action="analyze_drop", action_input={"x": 1}),
        _step(3, action="search_checkout", action_input={"q": "drop"}),
    ]
    assert "Context loss" in detect_anti_patterns(_traj(s_dup_read))


def test_detect_anti_pattern_irrelevant_actions() -> None:
    steps = [
        _step(1, action="bake_sourdough", action_input={"flour": "rye"}),
        _step(2, action="tune_violin", action_input={"string": "g"}),
    ]
    assert "Irrelevant actions" in detect_anti_patterns(
        _traj(steps, task="Optimize payment gateway latency")
    )


def test_anti_pattern_false_positive_rate_under_5_percent_on_benign_samples() -> None:
    benign_files = sorted(SAMPLES_DIR.glob("good_trajectory_*.json")) + sorted(
        SAMPLES_DIR.glob("error_recovery_*.json")
    )
    assert len(benign_files) == 11
    flagged = [
        f.name
        for f in benign_files
        if detect_anti_patterns(Trajectory.from_json(f.read_text("utf-8")))
    ]
    assert len(flagged) / len(benign_files) < 0.05


def test_empty_trajectory_anti_patterns_empty() -> None:
    assert detect_anti_patterns(_traj([])) == []


@pytest.mark.asyncio
async def test_evaluator_markdown_report_and_to_dict() -> None:
    ev = TrajectoryEvaluator.from_config(CONFIG_PATH)
    sample = Trajectory.from_json((SAMPLES_DIR / "good_trajectory_01.json").read_text("utf-8"))
    result = await ev.evaluate(sample)
    md = result.to_markdown()
    assert "# Trajectory Evaluation Report" in md
    assert "PASS" in md
    assert result.to_dict()["overall_score"] == result.overall_score


@pytest.mark.asyncio
async def test_evaluator_recommendations_cover_all_anti_patterns() -> None:
    ev = TrajectoryEvaluator(
        judges=[_MockJudge("reasoning_quality", 2.0, 5.0), _BoomJudge("efficiency")]
    )
    steps = [
        _step(
            i,
            thought="I forgot because it is the same.",
            action="search_penguins",
            action_input={"x": 1},
            error="err",
        )
        for i in range(1, 12)
    ]
    res = await ev.evaluate(_traj(steps, task="Audit quarterly subscription billing accuracy"))
    assert len(res.recommendations) >= 4


@pytest.mark.asyncio
async def test_evaluator_batch_preserves_order() -> None:
    ev = TrajectoryEvaluator(judges=[_MockJudge("j", 85)])
    trajs = [Trajectory(steps=[_step(1)], metadata={"trajectory_id": f"id-{i}"}) for i in range(5)]
    results = await ev.evaluate_batch(trajs)
    assert [r.trajectory.trajectory_id for r in results] == [f"id-{i}" for i in range(5)]


def test_compute_agreement_metrics_and_validation() -> None:
    metrics = compute_agreement_metrics([True, True, False, False], [True, False, False, False])
    assert metrics["agreement_rate"] == 0.75
    assert metrics["disagreement_indices"] == [1]
    assert "cohens_kappa" in metrics
    with pytest.raises(ValueError):
        compute_agreement_metrics([], [])


def test_recorder_feature_flag_defaults_off_and_honors_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENABLE_TRAJECTORY_CAPTURE", raising=False)
    assert is_trajectory_capture_enabled() is False
    assert TrajectoryRecorder().enabled is False
    monkeypatch.setenv("ENABLE_TRAJECTORY_CAPTURE", "true")
    assert is_trajectory_capture_enabled() is True
    assert TrajectoryRecorder().enabled is True
    assert TrajectoryRecorder(enabled=False).enabled is False


@pytest.mark.asyncio
async def test_recorder_disabled_is_noop() -> None:
    rec = TrajectoryRecorder(enabled=False)
    async with rec.capture_trajectory("task", "discovery"):
        assert get_active_recorder() is None
        step = await rec.record_step("obs", "tht", "act", {}, "res")
        assert step is None
    assert rec.last_trajectory is None


@pytest.mark.asyncio
async def test_recorder_concurrent_contextvar_isolation() -> None:
    shared = TrajectoryRecorder(enabled=True, storage_type="memory")

    async def agent_run(idx: int) -> Trajectory:
        async with shared.capture_trajectory(f"Task {idx}", f"agent_{idx}"):
            await shared.record_step(
                f"obs-{idx}-1", f"thought-{idx}-1", "step_one", {"i": idx}, "r1"
            )
            await asyncio.sleep(0.005)
            await shared.record_step(
                f"obs-{idx}-2", f"thought-{idx}-2", "final_answer", {}, f"done-{idx}"
            )
            return await shared.finalize(success=True)

    results = await asyncio.gather(*(agent_run(i) for i in range(12)))
    assert len(results) == 12
    for idx, traj in enumerate(results):
        assert traj.task == f"Task {idx}"
        assert traj.total_steps == 2
        assert traj.steps[0].action_input == {"i": idx}
        assert traj.steps[1].result == f"done-{idx}"
    assert get_active_recorder() is None


@pytest.mark.asyncio
async def test_recorder_captures_partial_trajectory_on_exception() -> None:
    rec = TrajectoryRecorder(enabled=True)
    with pytest.raises(ValueError, match="agent boom"):
        async with rec.capture_trajectory("Risky task", "build"):
            await rec.record_step("obs", "starting", "run_step", {}, "partial")
            raise ValueError("agent boom")
    assert rec.last_trajectory is not None
    assert rec.last_trajectory.success is False
    assert rec.last_trajectory.total_steps == 1
    assert any("agent boom" in e for e in rec.last_trajectory.capture_errors)


def test_recorder_sync_context_and_auto_finalize() -> None:
    rec = TrajectoryRecorder(enabled=True)
    with rec.capture_trajectory_sync("Sync task", "review"):
        rec.record_step_sync("obs", "checking", "final_answer", {}, "ok")
    assert rec.last_trajectory is not None
    assert rec.last_trajectory.success is True
    assert rec.last_trajectory.total_steps == 1


@pytest.mark.asyncio
async def test_recorder_redacts_sensitive_credentials() -> None:
    rec = TrajectoryRecorder(enabled=True, redact_secrets=True)
    fake_bearer = "Bearer " + "x" * 24
    async with rec.capture_trajectory(f"Call API using {fake_bearer}", "discovery"):
        await rec.record_step(
            observation=fake_bearer,
            thought="Running safe call",
            action="http_get",
            action_input={"auth": fake_bearer},
            result={"echo": fake_bearer},
        )
        traj = await rec.finalize(success=True)
    dumped = traj.to_json()
    assert "x" * 24 not in dumped
    assert "[REDACTED]" in dumped


@pytest.mark.asyncio
async def test_recorder_file_persistence_and_size_cap_degradation(tmp_path: Path) -> None:
    rec = TrajectoryRecorder(enabled=True, storage_type="file", storage_path=tmp_path)
    async with rec.capture_trajectory("Persist me", "discovery"):
        await rec.record_step("obs", "thought", "final_answer", {}, "ok")
        traj = await rec.finalize(success=True)
    saved_files = list(tmp_path.glob("*.jsonl"))
    assert len(saved_files) == 1
    assert (
        json.loads(saved_files[0].read_text("utf-8"))["metadata"]["trajectory_id"]
        == traj.trajectory_id
    )

    # Tiny byte cap logs capture error without raising
    tiny = TrajectoryRecorder(
        enabled=True, storage_type="file", storage_path=tmp_path, max_size_mb=1e-9
    )
    async with tiny.capture_trajectory("Overflow", "discovery"):
        await tiny.record_step("obs", "thought", "final_answer", {}, "ok")
        overflow = await tiny.finalize(success=True)
    assert any("storage cap" in e.lower() for e in overflow.capture_errors)


@pytest.mark.asyncio
async def test_recorder_handles_unwritable_storage_gracefully(tmp_path: Path) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    rec = TrajectoryRecorder(enabled=True, storage_type="file", storage_path=blocker)
    async with rec.capture_trajectory("Disk failure", "discovery"):
        await rec.record_step("obs", "thought", "final_answer", {}, "ok")
        traj = await rec.finalize(success=True)
    assert traj.total_steps == 1
    assert any("persistence failed" in e.lower() for e in traj.capture_errors)
