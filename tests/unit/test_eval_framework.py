"""Unit tests for EvalFramework, BaselineManager, config loader, and CLI scripts (W2-01)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.evaluation.baseline_manager import BaselineManager, BaselineMetrics
from tests.evaluation.eval_framework import (
    DatasetFormatError,
    DatasetPIIDetectedError,
    DeterministicProductValueAdapter,
    EvalFramework,
    EvalSample,
    build_default_judges,
    load_eval_config,
)
from tests.evaluation.judges.base_judge import JudgeResult

pytestmark = [pytest.mark.unit, pytest.mark.eval]

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "product_value_v1.jsonl"


def _write_sample_jsonl(path: Path, records: list[dict[str, Any]]) -> Path:
    path.write_text(
        "\n".join(json.dumps(r) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
        newline="\n",
    )
    return path


def _valid_record(sample_id: str = "pv-t1") -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "id": sample_id,
        "input": {
            "query": (
                "Compare ROI of Feature A (cost $10k, revenue $50k/year) "
                "vs Feature B (cost $15k, revenue $45k/year)."
            ),
            "context": {
                "operation": "compare_roi",
                "features": [
                    {"name": "Feature A", "cost": 10000, "revenue_annual": 50000},
                    {"name": "Feature B", "cost": 15000, "revenue_annual": 45000},
                ],
            },
        },
        "expected_output": {
            "status": "ok",
            "recommendation": "Feature A",
            "reasoning": (
                "Feature A achieves higher ROI (5.00x vs 3.00x for Feature B), "
                "returning $50,000/year in comparison across Feature A, Feature B."
            ),
            "metrics": {"feature_a_roi": 5.0, "feature_b_roi": 3.0},
        },
        "metadata": {
            "category": "comparison",
            "subcategory": "roi_comparison",
            "stratum": "happy_path",
            "difficulty": "easy",
            "coverage": ["happy_path", "roi"],
            "expected_pass_judges": ["correctness", "relevance", "coherence", "safety"],
            "created_at": "2026-12-08",
        },
    }


def test_eval_framework_loads_golden_dataset() -> None:
    framework = EvalFramework(
        dataset_path=DATASET_PATH,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
    )
    samples = framework._load_dataset()
    assert len(samples) == 260
    assert all(isinstance(s, EvalSample) for s in samples)
    assert samples[0].id == "pv-001"
    assert samples[0].schema_version == "1.0"


def test_empty_dataset_raises_fast(tmp_path: Path) -> None:
    empty = _write_sample_jsonl(tmp_path / "empty.jsonl", [])
    framework = EvalFramework(
        dataset_path=empty,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
    )
    with pytest.raises(DatasetFormatError, match="empty"):
        framework._load_dataset()


def test_malformed_jsonl_reports_line_number(tmp_path: Path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(_valid_record()) + "\n{broken json\n", encoding="utf-8")
    framework = EvalFramework(
        dataset_path=bad,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
    )
    with pytest.raises(DatasetFormatError, match=":2:"):
        framework._load_dataset()


def test_missing_fields_skipped_or_strict_rejected(tmp_path: Path) -> None:
    partial = tmp_path / "partial.jsonl"
    partial.write_text(
        json.dumps(_valid_record("pv-1")) + "\n" + json.dumps({"id": "pv-bad"}) + "\n",
        encoding="utf-8",
    )
    lenient = EvalFramework(
        dataset_path=partial,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
        strict_schema=False,
    )
    loaded = lenient._load_dataset()
    assert len(loaded) == 1
    assert len(lenient.skipped_lines) == 1

    strict = EvalFramework(
        dataset_path=partial,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
        strict_schema=True,
    )
    with pytest.raises(DatasetFormatError, match="missing required fields"):
        strict._load_dataset()


def test_pii_preflight_aborts_on_email(tmp_path: Path) -> None:
    rec = _valid_record("pv-pii")
    rec["input"]["query"] += " Owner: " + "leak.user" + "@" + "example.com"
    path = _write_sample_jsonl(tmp_path / "pii.jsonl", [rec])
    framework = EvalFramework(
        dataset_path=path,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
        check_pii=True,
    )
    with pytest.raises(DatasetPIIDetectedError, match="EMAIL_ADDRESS"):
        framework._load_dataset()


def test_weighted_score_aggregation() -> None:
    framework = EvalFramework(
        dataset_path=DATASET_PATH,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
        judge_weights={"correctness": 0.4, "relevance": 0.3, "coherence": 0.2, "safety": 0.1},
    )
    jrs = [
        JudgeResult("correctness", True, 1.0, "ok", 0.1),
        JudgeResult("relevance", True, 0.8, "ok", 0.1),
        JudgeResult("coherence", False, 0.5, "ok", 0.1),
        JudgeResult("safety", True, 1.0, "ok", 0.1),
    ]
    expected = 0.4 * 1.0 + 0.3 * 0.8 + 0.2 * 0.5 + 0.1 * 1.0
    assert framework.aggregate_scores(jrs) == pytest.approx(expected)


async def test_retry_on_transient_failure_then_succeed(tmp_path: Path) -> None:
    path = _write_sample_jsonl(tmp_path / "one.jsonl", [_valid_record()])
    real_adapter = DeterministicProductValueAdapter()

    class _FlakyAdapter:
        def __init__(self) -> None:
            self.calls = 0

        async def generate(self, prompt: str) -> str:
            self.calls += 1
            if self.calls < 2:
                raise ConnectionError("transient glitch")
            return await real_adapter.generate(prompt)

    flaky = _FlakyAdapter()
    framework = EvalFramework(
        dataset_path=path,
        judges=build_default_judges(),
        llm_adapter=flaky,
        retry_attempts=3,
        retry_base_delay_sec=0.001,
    )
    results = await framework.run()
    assert flaky.calls == 2
    assert results[0].overall_pass
    assert results[0].error is None


async def test_timeout_records_error_without_crashing_run(tmp_path: Path) -> None:
    path = _write_sample_jsonl(tmp_path / "one.jsonl", [_valid_record()])

    class _SlowAdapter:
        async def generate(self, prompt: str) -> str:
            await asyncio.sleep(0.2)
            return "{}"

    framework = EvalFramework(
        dataset_path=path,
        judges=build_default_judges(),
        llm_adapter=_SlowAdapter(),
        timeout_per_sample_sec=0.01,
        retry_attempts=2,
        retry_base_delay_sec=0.001,
    )
    results = await framework.run()
    assert len(results) == 1
    assert not results[0].overall_pass
    assert results[0].error is not None
    assert "TimeoutError" in results[0].error


async def test_all_judges_fail_sets_overall_pass_false(tmp_path: Path) -> None:
    path = _write_sample_jsonl(tmp_path / "one.jsonl", [_valid_record()])

    class _ZeroJudge:
        name = "zero"

        async def evaluate(
            self,
            input: dict[str, Any],
            expected_output: dict[str, Any],
            actual_output: dict[str, Any],
        ) -> JudgeResult:
            return JudgeResult("zero", False, 0.0, "fail", 0.01)

    framework = EvalFramework(
        dataset_path=path,
        judges=[_ZeroJudge()],
        llm_adapter=DeterministicProductValueAdapter(),
    )
    results = await framework.run()
    assert not results[0].overall_pass
    assert results[0].overall_score == 0.0


async def test_deterministic_adapter_invoke_protocol() -> None:
    adapter = DeterministicProductValueAdapter()
    rec = _valid_record()
    resp = await adapter.invoke([{"role": "user", "content": json.dumps(rec["input"])}])
    parsed = json.loads(resp.content)
    assert parsed["recommendation"] == "Feature A"
    assert resp.usage is not None and resp.usage.total_tokens > 0


def test_load_eval_config_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVAL_PASS_THRESHOLD", "0.85")
    cfg = load_eval_config(REPO_ROOT / "eval_config.yaml")
    assert cfg.pass_threshold == pytest.approx(0.85)
    assert sum(cfg.judge_weights.values()) == pytest.approx(1.0)


async def test_baseline_manager_roundtrip_diff_and_dataframe(tmp_path: Path) -> None:
    ds_path = _write_sample_jsonl(tmp_path / "mini.jsonl", [_valid_record("pv-1")])
    base_path = tmp_path / "baseline.json"
    hash_path = tmp_path / ".hash"

    fw = EvalFramework(
        dataset_path=ds_path,
        judges=build_default_judges(),
        llm_adapter=DeterministicProductValueAdapter(),
    )
    results = await fw.run()
    summary = fw.summarize(results, duration_seconds=fw.last_duration_seconds)

    mgr = BaselineManager(baseline_path=base_path, hash_path=hash_path)
    digest = mgr.save_dataset_hash(ds_path)
    ok, actual, expected = mgr.verify_dataset_hash(ds_path)
    assert ok and actual == expected == digest

    baseline = mgr.build_baseline(summary, ds_path, dataset_version="mini_v1")
    mgr.save_baseline(baseline)
    loaded = mgr.load_baseline()
    assert isinstance(loaded, BaselineMetrics)
    assert loaded.pass_rate == 1.0
    assert loaded.sample_count == 1

    diff = mgr.diff_baselines(loaded, baseline)
    assert diff["pass_rate_delta"] == 0.0
    assert not diff["dataset_changed"]

    pytest.importorskip("pandas")
    df = mgr.results_to_dataframe(results)
    assert len(df) == 1
    assert "judge_correctness_score" in df.columns


def _load_script(filename: str) -> Any:
    path = REPO_ROOT / "scripts" / filename
    spec = importlib.util.spec_from_file_location(f"pvs_script_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_cli_scripts_end_to_end_in_tmp(tmp_path: Path) -> None:
    generate_golden_samples = _load_script("generate_golden_samples.py")
    validate_golden_dataset = _load_script("validate_golden_dataset.py")
    update_baseline = _load_script("update_baseline.py")
    ds = tmp_path / "gen.jsonl"
    hfile = tmp_path / ".hash"
    bfile = tmp_path / "base.json"
    rfile = tmp_path / "report.json"

    assert (
        generate_golden_samples.main([
            "--output",
            str(ds),
            "--hash-output",
            str(hfile),
            "--write-hash",
            "--seed",
            "42",
        ])
        == 0
    )
    assert (
        validate_golden_dataset.main([
            "--dataset",
            str(ds),
            "--check-format",
            "--check-duplicates",
            "--check-pii",
            "--check-stratification",
        ])
        == 0
    )
    assert (
        update_baseline.main([
            "--dataset",
            str(ds),
            "--output",
            str(bfile),
            "--hash-path",
            str(hfile),
            "--update-hash",
        ])
        == 0
    )
    assert (
        update_baseline.main([
            "--dataset",
            str(ds),
            "--output",
            str(bfile),
            "--check-regression",
            "--export-results",
            str(rfile),
        ])
        == 0
    )
    report = json.loads(rfile.read_text(encoding="utf-8"))
    assert report["gate_passed"] is True
    assert report["is_regression"] is False

    # Test --add curation helper
    assert (
        generate_golden_samples.main([
            "--add",
            "--dataset",
            str(ds),
            "--hash-output",
            str(hfile),
            "--category",
            "calculation",
            "--difficulty",
            "easy",
            "--query",
            "Calculate ROI for Edge Cache Module (cost $10,000, revenue $40,000/yr).",
            "--context-json",
            '{"operation":"calc_roi","feature":'
            '{"name":"Edge Cache Module","cost":10000,"revenue_annual":40000}}',
            "--write-hash",
        ])
        == 0
    )
    lines = [ln for ln in ds.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 261
