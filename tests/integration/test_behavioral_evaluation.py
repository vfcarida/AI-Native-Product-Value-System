"""End-to-end deterministic behavioral evaluation integration tests using W4-01 fixtures (W4-04)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from product_value_system.evaluation.behavioral_evaluator import (
    BehavioralEvaluator,
    load_trajectories_from_jsonl,
)
from product_value_system.evaluation.behavioral_metrics import (
    MAX_PROFILE_BYTES_TARGET,
    BehavioralProfile,
)
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
)
from product_value_system.evaluation.trajectory import Trajectory
from scripts.behavioral_eval_gate import run_gate

pytestmark = pytest.mark.integration

W401_JSONL = Path("tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl")
W401_SAMPLES_DIR = Path("tests/fixtures/sample_trajectories")
DISC_BASELINE = Path("tests/fixtures/behavioral_baselines/discovery_agent_baseline.json")
VAL_BASELINE = Path("tests/fixtures/behavioral_baselines/validation_agent_baseline.json")
TOOL_REGRESSION = Path("tests/fixtures/synthetic_regressions/tool_usage_regression.json")
CONS_REGRESSION = Path("tests/fixtures/synthetic_regressions/consistency_regression.json")


async def test_full_behavioral_evaluation_on_50_w401_reference_trajectories() -> None:
    trajectories = load_trajectories_from_jsonl(W401_JSONL)
    assert len(trajectories) == 50
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    profile = await evaluator.analyze(trajectories, agent_type="discovery")
    assert profile.trajectory_count == 50
    assert profile.insufficient_data is False
    assert profile.overall_score > 0.0
    assert profile.tool_usage.total_calls > 100
    assert len(profile.recommendations) > 0
    assert len(profile.to_json().encode("utf-8")) < MAX_PROFILE_BYTES_TARGET


async def test_full_behavioral_evaluation_on_20_w401_sample_trajectories() -> None:
    files = sorted(W401_SAMPLES_DIR.glob("*.json"))
    assert len(files) == 20
    trajs = [Trajectory.from_dict(json.loads(p.read_text(encoding="utf-8"))) for p in files]
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    profile = await evaluator.analyze(trajs, agent_type="sample_mix")
    assert profile.trajectory_count == 20
    assert profile.tool_usage.total_calls > 0
    assert profile.error_recovery.total_errors >= 1
    assert profile.reasoning_patterns.primary_pattern in {"exploratory", "exploitative", "hybrid"}


async def test_committed_discovery_baseline_matches_w401_dataset_with_no_regression() -> None:
    trajs = load_trajectories_from_jsonl(W401_JSONL)
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    current = await evaluator.analyze(trajs, agent_type="discovery")
    baseline = BehavioralProfile.load(DISC_BASELINE)
    comp = await evaluator.compare_profiles(baseline, current)
    assert comp.regression.detected is False
    assert "[STABLE]" in comp.summary


async def test_committed_tool_usage_regression_fixture_triggers_critical_block() -> None:
    baseline = BehavioralProfile.load(DISC_BASELINE)
    regressed = BehavioralProfile.load(TOOL_REGRESSION)
    detector = BehavioralRegressionDetector(baseline)
    result = await detector.detect(regressed)
    assert result.detected is True
    assert result.severity == "critical"
    assert "tool_usage_redundancy" in result.changed_metrics
    assert detector.should_block_deployment(result) is True


async def test_committed_consistency_regression_fixture_triggers_critical_block() -> None:
    baseline = BehavioralProfile.load(VAL_BASELINE)
    regressed = BehavioralProfile.load(CONS_REGRESSION)
    detector = BehavioralRegressionDetector(baseline)
    result = await detector.detect(regressed)
    assert result.detected is True
    assert result.severity == "critical"
    assert "consistency_score" in result.changed_metrics
    assert detector.should_block_deployment(result) is True


async def test_concurrent_analysis_across_six_agent_types_ac19() -> None:
    trajs = load_trajectories_from_jsonl(W401_JSONL)
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    agent_types = ["discovery", "validation", "planning", "delivery", "experiment", "learning"]
    profiles = await asyncio.gather(*(evaluator.analyze(trajs, at) for at in agent_types))
    assert [p.agent_type for p in profiles] == agent_types
    scores = {p.overall_score for p in profiles}
    assert len(scores) == 1  # stateless: zero cross-talk


async def test_ks_test_matches_baseline_and_flags_synthetic_regression() -> None:
    baseline = BehavioralProfile.load(DISC_BASELINE)
    regressed = BehavioralProfile.load(TOOL_REGRESSION)
    det = BehavioralRegressionDetector(baseline, statistical_test="kolmogorov_smirnov")
    assert (await det.detect(baseline)).detected is False
    assert (await det.detect(regressed)).detected is True


def test_committed_baselines_are_compact_under_50kb() -> None:
    for path in (DISC_BASELINE, VAL_BASELINE):
        assert path.stat().st_size < MAX_PROFILE_BYTES_TARGET
        loaded = BehavioralProfile.load(path)
        assert loaded.metadata.get("label_source") == "synthetic_rubric_reference"


def test_cli_gate_passes_on_committed_discovery_baseline(tmp_path: Path) -> None:
    out_file = tmp_path / "behavioral_report.json"
    code = run_gate(
        trajectories_path=W401_JSONL,
        baseline_path=DISC_BASELINE,
        agent_type="discovery",
        config_path=Path("config/behavioral_evaluation.yaml"),
        output_path=out_file,
    )
    assert code == 0
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["gate_passed"] is True
    assert report["profile"]["trajectory_count"] == 50


async def test_pm_report_and_json_export_contain_key_sections() -> None:
    trajs = load_trajectories_from_jsonl(W401_JSONL)
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
    profile = await evaluator.analyze(trajs, agent_type="discovery")
    rendered = evaluator.format_report(profile)
    for heading in (
        "Behavioral Evaluation Report",
        "Composite behavioral score",
        "Tool calls",
        "Decision consistency",
    ):
        assert heading in rendered
    parsed = json.loads(profile.to_json())
    assert set(parsed) >= {
        "agent_type",
        "tool_usage",
        "reasoning_patterns",
        "error_recovery",
        "consistency",
        "ranked_optimizations",
    }
