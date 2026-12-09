"""E2E Golden Dataset Regression Test Suite (W2-01).

Validates all 260 stratified product value golden samples against the 4-judge
suite (correctness, relevance, coherence, safety), enforces statistical
regression gates (chi-square, >5% degradation at p < 0.05), per-category
quality floors (>=90%), per-judge quality floors (>=0.90), latency SLAs
(<30s full run, <500ms avg judge), dataset SHA-256 immutability, baseline
stability, PII hygiene, and zero false regressions across repeated runs.

Defaults to ``DeterministicProductValueAdapter`` ($0, deterministic, CI-safe).
Set ``EVAL_LIVE_PROVIDER=bedrock|anthropic|openai`` to run against a live LLM.
Set ``EVAL_RESULTS_OUT=eval_results.json`` to emit a CI PR comment report.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.evaluation.baseline_manager import BaselineManager
from tests.evaluation.eval_framework import (
    DeterministicProductValueAdapter,
    EvalConfig,
    EvalFramework,
    EvalResult,
    EvalSample,
    EvalSummary,
    build_default_judges,
    load_eval_config,
)
from tests.evaluation.regression_detector import RegressionDetector

pytestmark = [pytest.mark.e2e, pytest.mark.eval]

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "eval_config.yaml"
DATASET_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "product_value_v1.jsonl"
HASH_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / ".hash"
BASELINE_PATH = REPO_ROOT / "tests" / "fixtures" / "baselines" / "product_value_v1_baseline.json"


def _load_sample_ids_and_records() -> list[EvalSample]:
    """Load golden dataset samples synchronously for pytest parametrization."""
    samples: list[EvalSample] = []
    with DATASET_PATH.open("r", encoding="utf-8") as handle:
        for raw in handle:
            stripped = raw.strip()
            if not stripped:
                continue
            data = json.loads(stripped)
            samples.append(
                EvalSample(
                    id=str(data["id"]),
                    input=dict(data["input"]),
                    expected_output=dict(data["expected_output"]),
                    metadata=dict(data["metadata"]),
                    schema_version=str(data.get("schema_version", "1.0")),
                )
            )
    return samples


def _build_adapter() -> Any:
    provider = os.environ.get("EVAL_LIVE_PROVIDER", "deterministic").strip().lower()
    if provider in {"", "none", "deterministic", "mock"}:
        return DeterministicProductValueAdapter()
    if provider == "bedrock":
        from product_value_system.adapters.bedrock_adapter import BedrockAdapter

        model_id = os.environ.get("BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0")
        return BedrockAdapter(model=model_id)
    if provider == "anthropic":
        from product_value_system.adapters.anthropic_adapter import AnthropicAdapter

        return AnthropicAdapter(api_key=os.environ["ANTHROPIC_API_KEY"])
    if provider == "openai":
        from product_value_system.adapters.openai_adapter import OpenAIAdapter

        return OpenAIAdapter(api_key=os.environ["OPENAI_API_KEY"])
    raise ValueError(f"Unsupported EVAL_LIVE_PROVIDER={provider!r}")


_GOLDEN_SAMPLES = _load_sample_ids_and_records()


@pytest.fixture(scope="module")
def eval_config() -> EvalConfig:
    """Loaded ``eval_config.yaml`` resolved relative to repository root."""
    return load_eval_config(CONFIG_PATH)


@pytest.fixture(scope="module")
def eval_run(
    eval_config: EvalConfig,
) -> tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]]:
    """Execute the full 260-sample golden evaluation once per module for fast CI feedback."""
    framework = EvalFramework(
        dataset_path=DATASET_PATH,
        judges=build_default_judges(enabled=eval_config.enabled_judges),
        llm_adapter=_build_adapter(),
        pass_threshold=eval_config.pass_threshold,
        judge_weights=eval_config.judge_weights,
        max_parallel_samples=eval_config.max_parallel_samples,
        timeout_per_sample_sec=eval_config.timeout_per_sample_sec,
        retry_attempts=eval_config.retry_attempts,
        retry_base_delay_sec=eval_config.retry_base_delay_sec,
        strict_schema=True,
        check_pii=True,
    )
    results = asyncio.run(framework.run())
    summary = framework.summarize(results, duration_seconds=framework.last_duration_seconds)
    by_id = {r.sample_id: r for r in results}
    return results, summary, by_id


@pytest.mark.parametrize("sample", _GOLDEN_SAMPLES, ids=lambda s: s.id)
def test_golden_sample_evaluation(
    sample: EvalSample,
    eval_run: tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]],
) -> None:
    """Parametrized check verifying each of the 260 curated golden interactions."""
    _, _, by_id = eval_run
    result = by_id[sample.id]
    assert result.error is None, f"{sample.id} execution error: {result.error}"
    assert len(result.judge_results) == 4, f"{sample.id}: expected 4 judge results"
    failed_judges = [
        f"{jr.judge_name}={jr.score:.2f} ({jr.explanation})"
        for jr in result.judge_results
        if not jr.passed
    ]
    assert result.overall_pass, (
        f"Golden sample {sample.id} "
        f"({sample.metadata['category']}/{sample.metadata['subcategory']}) "
        f"failed with score {result.overall_score:.3f}: {'; '.join(failed_judges)}"
    )


@pytest.mark.regression
def test_golden_dataset_regression(
    eval_config: EvalConfig,
    eval_run: tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]],
) -> None:
    """Compare full golden evaluation against stored baseline via chi-square test."""
    if not BASELINE_PATH.is_file():
        pytest.skip("Baseline not found - run scripts/update_baseline.py first")

    results, summary, _ = eval_run
    detector = RegressionDetector(
        degradation_threshold=eval_config.degradation_threshold,
        alpha=eval_config.statistical_significance,
        min_pass_rate=eval_config.min_pass_rate,
        min_category_pass_rate=eval_config.min_category_pass_rate,
        min_judge_score=eval_config.min_judge_score,
    )
    report = detector.detect(results, BASELINE_PATH)

    # Optionally export structured JSON report for CI PR comment step
    export_target = os.environ.get("EVAL_RESULTS_OUT", "").strip()
    if export_target:
        out_file = Path(export_target)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(
            json.dumps(
                {
                    **report.to_dict(),
                    "summary": summary.to_dict(),
                    "dataset_version": eval_config.dataset_version,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )

    assert summary.pass_rate >= eval_config.min_pass_rate, (
        f"Overall pass rate {summary.pass_rate:.2%} below minimum {eval_config.min_pass_rate:.2%}"
    )
    assert not report.is_regression, (
        "Quality regression detected!\n"
        f"  Current pass rate:        {report.current_pass_rate:.2%}\n"
        f"  Baseline pass rate:       {report.baseline_pass_rate:.2%}\n"
        f"  Relative degradation:     {report.degradation_pct:.2%} "
        f"(threshold: {detector.degradation_threshold:.2%})\n"
        f"  Statistical significance: p={report.statistical_significance:.6f}"
    )
    assert report.gate_passed, f"Evaluation gate failed: {report.to_dict()}"


@pytest.mark.parametrize(
    "category",
    [
        "comparison",
        "calculation",
        "prioritization",
        "risk_assessment",
        "edge_cases",
        "adversarial",
    ],
)
def test_golden_dataset_by_category(
    category: str,
    eval_config: EvalConfig,
    eval_run: tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]],
) -> None:
    """Every domain category must independently exceed the 90% pass-rate floor."""
    results, _, _ = eval_run
    cat_results = [r for r in results if r.metadata.get("category") == category]
    assert cat_results, f"No samples found for category {category!r}"
    pass_rate = sum(1 for r in cat_results if r.overall_pass) / len(cat_results)
    assert pass_rate >= eval_config.min_category_pass_rate, (
        f"Category {category!r}: pass rate {pass_rate:.2%} below "
        f"{eval_config.min_category_pass_rate:.2%} floor"
    )


def test_golden_dataset_judge_scores(
    eval_config: EvalConfig,
    eval_run: tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]],
) -> None:
    """Every individual judge must maintain >= 0.90 mean score across the golden corpus."""
    _, summary, _ = eval_run
    assert set(summary.judge_scores.keys()) == {"correctness", "relevance", "coherence", "safety"}
    for judge_name, mean_score in summary.judge_scores.items():
        assert mean_score >= eval_config.min_judge_score, (
            f"Judge {judge_name!r} mean score {mean_score:.4f} below {eval_config.min_judge_score}"
        )


def test_golden_dataset_performance_sla(
    eval_config: EvalConfig,
    eval_run: tuple[list[EvalResult], EvalSummary, dict[str, EvalResult]],
) -> None:
    """Full 260-sample evaluation completes in <30s with <500ms average judge latency."""
    _, summary, _ = eval_run
    assert summary.total_duration_seconds < eval_config.max_full_eval_sec, (
        f"Evaluation took {summary.total_duration_seconds:.2f}s "
        f"(limit {eval_config.max_full_eval_sec:.1f}s)"
    )
    assert summary.avg_judge_latency_ms < eval_config.max_avg_judge_latency_ms, (
        f"Average judge latency {summary.avg_judge_latency_ms:.2f}ms "
        f"(limit {eval_config.max_avg_judge_latency_ms:.1f}ms)"
    )


@pytest.mark.regression
def test_golden_dataset_hash() -> None:
    """Ensure golden dataset has not been modified without updating .hash."""
    manager = BaselineManager(baseline_path=BASELINE_PATH, hash_path=HASH_PATH)
    ok, actual, expected = manager.verify_dataset_hash(DATASET_PATH, HASH_PATH)
    assert ok, (
        f"Golden dataset modified (actual={actual}, expected={expected})! "
        "Update hash after intentional curation with: "
        "python scripts/update_baseline.py --update-hash"
    )


@pytest.mark.regression
def test_baseline_metrics_stability() -> None:
    """Ensure committed baseline snapshot satisfies >=95% pass rate and >=0.90 judge floors."""
    manager = BaselineManager(baseline_path=BASELINE_PATH, hash_path=HASH_PATH)
    baseline = manager.load_baseline(BASELINE_PATH)
    assert baseline.sample_count >= 250
    assert baseline.pass_rate >= 0.95, f"Baseline quality {baseline.pass_rate:.2%} below 95%"
    assert all(score >= 0.90 for score in baseline.judge_scores.values()), (
        f"Individual baseline judge scores below 90%: {baseline.judge_scores}"
    )
    assert all(rate >= 0.90 for rate in baseline.per_category_pass_rates.values()), (
        f"Individual baseline category pass rates below 90%: {baseline.per_category_pass_rates}"
    )
    ok, actual, _ = manager.verify_dataset_hash(DATASET_PATH, HASH_PATH)
    assert ok and baseline.dataset_sha256 == actual


def _load_validate_dataset() -> Any:
    script_path = REPO_ROOT / "scripts" / "validate_golden_dataset.py"
    spec = importlib.util.spec_from_file_location("pvs_validate_golden_dataset", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.validate_dataset


def test_golden_dataset_stratification_and_pii_hygiene() -> None:
    """Verify exact 60/30/10 stratification, category minimums, zero duplicates, and zero PII."""
    validate_dataset = _load_validate_dataset()
    report = validate_dataset(
        DATASET_PATH,
        check_format=True,
        check_duplicates=True,
        check_pii=True,
        check_stratification=True,
        use_ml_pii=False,
        min_samples=250,
        stratification_tolerance=0.005,
    )
    assert report.is_valid, f"Dataset validation failed: {report.errors}"
    assert report.sample_count == 260
    assert report.pii_findings_count == 0
    assert report.strata == {"adversarial": 26, "edge_cases": 78, "happy_path": 156}
    assert report.categories["comparison"] >= 80
    assert report.categories["calculation"] >= 60
    assert report.categories["prioritization"] >= 50
    assert report.categories["risk_assessment"] >= 30
    assert report.categories["edge_cases"] >= 20
    assert report.categories["adversarial"] >= 10
    assert report.difficulties["easy"] >= 150
    assert report.difficulties["medium"] >= 70
    assert report.difficulties["hard"] >= 30


@pytest.mark.regression
async def test_zero_false_regressions_ten_consecutive_runs(eval_config: EvalConfig) -> None:
    """Acceptance Criterion 10: 0% false regression rate across 10 consecutive stable runs."""
    detector = RegressionDetector(
        degradation_threshold=eval_config.degradation_threshold,
        alpha=eval_config.statistical_significance,
        min_pass_rate=eval_config.min_pass_rate,
    )
    framework = EvalFramework(
        dataset_path=DATASET_PATH,
        judges=build_default_judges(enabled=eval_config.enabled_judges),
        llm_adapter=DeterministicProductValueAdapter(),
        pass_threshold=eval_config.pass_threshold,
        judge_weights=eval_config.judge_weights,
        max_parallel_samples=eval_config.max_parallel_samples,
    )
    false_regressions = 0
    for _ in range(10):
        results = await framework.run(_GOLDEN_SAMPLES)
        report = detector.detect(results, BASELINE_PATH)
        if report.is_regression or not report.gate_passed:
            false_regressions += 1
    assert false_regressions == 0, f"Detected {false_regressions}/10 false regressions"
