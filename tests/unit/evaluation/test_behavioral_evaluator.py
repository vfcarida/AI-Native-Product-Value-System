"""Unit tests for BehavioralEvaluator aggregator and CLI eval gate (W4-04)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from product_value_system import evaluation as eval_pkg
from product_value_system.evaluation.behavioral_evaluator import (
    BEHAVIORAL_EVAL_ENV_VAR,
    BehavioralEvaluator,
    _as_dict,
    is_behavioral_evaluation_enabled,
    load_trajectories_from_jsonl,
)
from product_value_system.evaluation.behavioral_metrics import (
    BehavioralProfile,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    ToolUsageMetrics,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep
from scripts.behavioral_eval_gate import main as gate_main

pytestmark = pytest.mark.unit
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _sample_trajs(count: int = 10, *, redundant: bool = False) -> list[Trajectory]:
    items: list[Trajectory] = []
    for i in range(count):
        steps = [
            TrajectoryStep(
                timestamp=T0,
                step_number=1,
                observation="User wants checkout latency report",
                thought="First gather baseline checkout latency metrics.",
                action="query_metrics",
                action_input={"domain": "checkout"},
                duration_ms=120.0,
            ),
            TrajectoryStep(
                timestamp=T0 + timedelta(seconds=1),
                step_number=2,
                observation="Metrics returned",
                thought="Check again" if redundant else "Now verify against SLA target.",
                action="query_metrics" if redundant else "verify_sla",
                action_input={"domain": "checkout"} if redundant else {"target_ms": 500},
                duration_ms=110.0,
            ),
            TrajectoryStep(
                timestamp=T0 + timedelta(seconds=2),
                step_number=3,
                observation="Done",
                thought="Therefore summarizing verified checkout latency.",
                action="final_answer",
                result={"ok": True, "idx": i},
                duration_ms=20.0,
            ),
        ]
        items.append(Trajectory(steps=steps, metadata={"agent_type": "discovery", "success": True}))
    return items


def test_public_exports_exposed_on_evaluation_package() -> None:
    for sym in (
        "BEHAVIORAL_EVAL_ENV_VAR",
        "BehavioralComparison",
        "BehavioralEvaluator",
        "BehavioralProfile",
        "BehavioralRegression",
        "BehavioralRegressionDetector",
        "ConsistencyMetrics",
        "DecisionConsistencyChecker",
        "ErrorRecoveryEvaluator",
        "ErrorRecoveryMetrics",
        "OptimizationRecommendation",
        "ReasoningPatternDetector",
        "ReasoningPatternMetrics",
        "ToolUsageAnalyzer",
        "ToolUsageMetrics",
        "is_behavioral_evaluation_enabled",
        "load_trajectories_from_jsonl",
    ):
        assert hasattr(eval_pkg, sym), f"Missing export: {sym}"


def test_feature_flag_defaults_false_and_respects_env_and_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(BEHAVIORAL_EVAL_ENV_VAR, raising=False)
    assert is_behavioral_evaluation_enabled() is False
    monkeypatch.setenv(BEHAVIORAL_EVAL_ENV_VAR, "true")
    assert is_behavioral_evaluation_enabled() is True
    assert is_behavioral_evaluation_enabled(explicit=False) is False
    assert is_behavioral_evaluation_enabled(explicit=True) is True


def test_as_dict_rejects_unsupported_type() -> None:
    assert _as_dict(None) == {}
    with pytest.raises(TypeError):
        _as_dict(42)


def test_from_config_loads_repository_yaml() -> None:
    ev = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    assert ev.min_trajectories == 10
    assert ev.weights["tool_usage"] == pytest.approx(0.30)
    assert ev.weights["consistency"] == pytest.approx(0.20)
    det = ev.build_regression_detector(None)
    assert det.statistical_test == "mann_whitney"
    assert det.blocking_enabled is True


async def test_analyze_produces_complete_profile() -> None:
    ev = BehavioralEvaluator(config={"min_trajectories": 5})
    profile = await ev.analyze(_sample_trajs(10), agent_type="discovery")
    assert profile.agent_type == "discovery"
    assert profile.trajectory_count == 10
    assert profile.insufficient_data is False
    assert profile.overall_score > 75.0
    assert profile.failed_analyzers == {}


async def test_analyze_flags_insufficient_data_below_minimum() -> None:
    ev = BehavioralEvaluator(config={"min_trajectories": 10})
    profile = await ev.analyze(_sample_trajs(3), agent_type="discovery")
    assert profile.insufficient_data is True
    assert any("Insufficient data" in w for w in profile.warnings)


async def test_analyze_allows_disabling_individual_analyzer() -> None:
    ev = BehavioralEvaluator(config={"consistency_enabled": False, "min_trajectories": 5})
    profile = await ev.analyze(_sample_trajs(5), agent_type="discovery")
    assert profile.consistency.similar_state_groups == 0
    assert profile.overall_score > 0.0


async def test_analyze_survives_single_analyzer_failure_quorum_75pct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ev = BehavioralEvaluator(config={"min_trajectories": 5})

    async def boom(_t: list[Trajectory]) -> Any:
        raise RuntimeError("consistency crashed")

    monkeypatch.setattr(ev.consistency_checker, "analyze", boom)
    profile = await ev.analyze(_sample_trajs(5), agent_type="discovery")
    assert "consistency" in profile.failed_analyzers
    assert profile.overall_score > 0.0


async def test_analyze_raises_when_fewer_than_60pct_analyzers_succeed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ev = BehavioralEvaluator()

    async def boom(_t: list[Trajectory]) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(ev.tool_analyzer, "analyze", boom)
    monkeypatch.setattr(ev.consistency_checker, "analyze", boom)
    with pytest.raises(RuntimeError, match="2/4"):
        await ev.analyze(_sample_trajs(5), agent_type="discovery")


async def test_analyze_supports_sync_async_and_failing_extra_analyzers() -> None:
    async def async_ext(trajs: list[Trajectory]) -> int:
        return len(trajs)

    def sync_ext(_trajs: list[Trajectory]) -> str:
        return "ok"

    def bad_ext(_trajs: list[Trajectory]) -> None:
        raise ValueError("custom fail")

    ev = BehavioralEvaluator(extra_analyzers={"cnt": async_ext, "tag": sync_ext, "bad": bad_ext})
    profile = await ev.analyze(_sample_trajs(5), agent_type="discovery")
    assert profile.metadata["extra_analyzers"] == {"cnt": 5, "tag": "ok"}
    assert "bad" in profile.failed_analyzers


async def test_analyze_all_weights_zero_yields_zero_overall_score() -> None:
    ev = BehavioralEvaluator(
        config={
            "weights": {
                "tool_usage": 0,
                "reasoning_patterns": 0,
                "error_recovery": 0,
                "consistency": 0,
            }
        }
    )
    profile = await ev.analyze(_sample_trajs(5), agent_type="discovery")
    assert profile.overall_score == 0.0


async def test_ranked_optimizations_capped_at_five_and_sorted() -> None:
    bad_trajs = []
    for _ in range(6):
        steps = [
            TrajectoryStep(
                T0,
                1,
                "Scenario X",
                "Found one example, drawing conclusion.",
                "slow_tool",
                {"q": 1},
                duration_ms=1200.0,
            ),
            TrajectoryStep(
                T0 + timedelta(seconds=1),
                2,
                "Scenario X",
                "Check again",
                "slow_tool",
                {"q": 1},
                error="err",
                duration_ms=1200.0,
            ),
            TrajectoryStep(
                T0 + timedelta(seconds=2), 3, "Scenario Y", "Decide", "approve", duration_ms=10.0
            ),
            TrajectoryStep(
                T0 + timedelta(seconds=3), 4, "Scenario Y", "Flip", "reject", duration_ms=10.0
            ),
            TrajectoryStep(T0 + timedelta(seconds=4), 5, "End", "Abort", "abort", duration_ms=5.0),
        ]
        bad_trajs.append(Trajectory(steps=steps, metadata={"success": False}))
    profile = await BehavioralEvaluator(config={"min_trajectories": 5}).analyze(bad_trajs, "noisy")
    assert 1 <= len(profile.ranked_optimizations) <= 5
    scores = [r.priority_score for r in profile.ranked_optimizations]
    assert scores == sorted(scores, reverse=True)
    report = BehavioralEvaluator.format_report(profile)
    assert "Top Optimization Opportunities" in report


async def test_compare_profiles_stable_and_regressed() -> None:
    ev = BehavioralEvaluator(config={"min_trajectories": 5})
    base = await ev.analyze(_sample_trajs(10, redundant=False), "discovery")
    same = await ev.analyze(_sample_trajs(10, redundant=False), "discovery")
    regressed = await ev.analyze(_sample_trajs(10, redundant=True), "discovery")

    comp_ok = await ev.compare_profiles(base, same)
    assert comp_ok.regression.detected is False
    assert "[STABLE]" in comp_ok.summary

    comp_bad = await ev.compare_profiles(base, regressed)
    assert comp_bad.regression.detected is True
    assert "[REGRESSION]" in comp_bad.summary


def test_format_report_includes_warnings_and_plain_metrics() -> None:
    prof = BehavioralProfile(
        agent_type="planning",
        trajectory_count=2,
        overall_score=80.0,
        insufficient_data=True,
        warnings=["Need more samples"],
        tool_usage=ToolUsageMetrics(total_calls=4, overall_success_rate=0.75, redundancy_rate=0.25),
        error_recovery=ErrorRecoveryMetrics(
            total_errors=1, recovery_rate=1.0, resilience_score=0.9
        ),
        consistency=ConsistencyMetrics(decision_consistency_score=0.9, contradictions_count=0),
    )
    txt = BehavioralEvaluator.format_report(prof)
    assert "planning" in txt
    assert "insufficient data warning" in txt
    assert "Need more samples" in txt


def test_load_trajectories_from_jsonl_raw_and_wrapped(tmp_path: Path) -> None:
    traj = _sample_trajs(1)[0]
    p = tmp_path / "mix.jsonl"
    lines = [
        json.dumps(traj.to_dict()),
        "",
        json.dumps({"id": "w1", "trajectory": traj.to_dict()}),
    ]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    loaded = load_trajectories_from_jsonl(p)
    assert len(loaded) == 2


def test_behavioral_eval_gate_cli_bootstrap_pass_update_and_block(tmp_path: Path) -> None:
    good_jsonl = tmp_path / "good.jsonl"
    bad_jsonl = tmp_path / "bad.jsonl"
    good_jsonl.write_text(
        "\n".join(json.dumps(t.to_dict()) for t in _sample_trajs(12, redundant=False)) + "\n",
        encoding="utf-8",
    )
    bad_jsonl.write_text(
        "\n".join(json.dumps(t.to_dict()) for t in _sample_trajs(12, redundant=True)) + "\n",
        encoding="utf-8",
    )
    baseline = tmp_path / "baseline.json"
    out_json = tmp_path / "out.json"

    # Bootstrap when baseline missing -> exit 0
    assert (
        gate_main(
            [
                "--trajectories",
                str(good_jsonl),
                "--baseline",
                str(baseline),
                "--output",
                str(out_json),
            ]
        )
        == 0
    )
    assert baseline.is_file()
    assert json.loads(out_json.read_text(encoding="utf-8"))["regression"]["bootstrapped"] is True

    # Matching trajectories + update-baseline -> exit 0
    assert (
        gate_main(
            ["--trajectories", str(good_jsonl), "--baseline", str(baseline), "--update-baseline"]
        )
        == 0
    )

    # Redundant regression -> exit 1 (blocked)
    assert (
        gate_main(
            [
                "--trajectories",
                str(bad_jsonl),
                "--baseline",
                str(baseline),
                "--output",
                str(out_json),
            ]
        )
        == 1
    )
    assert json.loads(out_json.read_text(encoding="utf-8"))["gate_passed"] is False
