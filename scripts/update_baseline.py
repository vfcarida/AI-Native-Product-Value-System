#!/usr/bin/env python3
"""Update or verify golden dataset baseline metrics & export CI evaluation reports (W2-01).

Usage:
    # Regenerate baseline metrics and dataset SHA-256 lock after intentional changes:
    python scripts/update_baseline.py \
        --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
        --output tests/fixtures/baselines/product_value_v1_baseline.json \
        --update-hash

    # CI gate check mode (compares against baseline without overwriting it):
    python scripts/update_baseline.py \
        --check-regression \
        --export-results eval_results.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
for entry in (str(REPO_ROOT), str(REPO_ROOT / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from tests.evaluation.baseline_manager import BaselineManager  # noqa: E402
from tests.evaluation.eval_framework import (  # noqa: E402
    DeterministicProductValueAdapter,
    EvalFramework,
    build_default_judges,
    load_eval_config,
)
from tests.evaluation.regression_detector import RegressionDetector  # noqa: E402


def _resolve_adapter(provider: str) -> Any:
    provider_norm = provider.strip().lower()
    if provider_norm in {"", "none", "deterministic", "mock"}:
        return DeterministicProductValueAdapter()
    if provider_norm == "bedrock":
        from product_value_system.adapters.bedrock_adapter import BedrockAdapter

        model_id = os.environ.get("BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0")
        return BedrockAdapter(model=model_id)
    if provider_norm == "anthropic":
        from product_value_system.adapters.anthropic_adapter import AnthropicAdapter

        return AnthropicAdapter(api_key=os.environ["ANTHROPIC_API_KEY"])
    if provider_norm == "openai":
        from product_value_system.adapters.openai_adapter import OpenAIAdapter

        return OpenAIAdapter(api_key=os.environ["OPENAI_API_KEY"])
    raise ValueError(f"Unsupported --live-provider: {provider!r}")


async def _run_async(args: argparse.Namespace) -> int:
    cfg = load_eval_config(args.config)
    dataset_path = Path(args.dataset or cfg.dataset_path)
    output_path = Path(args.output or cfg.baseline_path)
    hash_path = Path(args.hash_path or cfg.dataset_hash_path)

    adapter = _resolve_adapter(args.live_provider)
    judges = build_default_judges(enabled=cfg.enabled_judges)
    framework = EvalFramework(
        dataset_path=dataset_path,
        judges=judges,
        llm_adapter=adapter,
        pass_threshold=cfg.pass_threshold,
        judge_weights=cfg.judge_weights,
        max_parallel_samples=cfg.max_parallel_samples,
        timeout_per_sample_sec=cfg.timeout_per_sample_sec,
        retry_attempts=cfg.retry_attempts,
        retry_base_delay_sec=cfg.retry_base_delay_sec,
        check_pii=args.check_pii,
    )

    results = await framework.run()
    summary = framework.summarize(results, duration_seconds=framework.last_duration_seconds)
    manager = BaselineManager(baseline_path=output_path, hash_path=hash_path)

    print(
        f"Evaluated {summary.total_samples} samples in {summary.total_duration_seconds:.3f}s "
        f"({summary.throughput_samples_per_sec:.1f} samples/s)"
    )
    print(
        f"  Overall pass rate: {summary.pass_rate:.2%} "
        f"({summary.passed_samples}/{summary.total_samples})"
    )
    print(f"  Mean score:        {summary.mean_score:.4f}")
    print(f"  Avg judge latency: {summary.avg_judge_latency_ms:.3f} ms")
    print("  Judge scores:")
    for name, score in summary.judge_scores.items():
        print(f"    - {name}: {score:.4f}")
    print("  Per-category pass rates:")
    for cat, rate in summary.per_category_pass_rates.items():
        print(f"    - {cat}: {rate:.2%}")

    if args.check_regression:
        detector = RegressionDetector(
            degradation_threshold=cfg.degradation_threshold,
            alpha=cfg.statistical_significance,
            min_pass_rate=cfg.min_pass_rate,
            min_category_pass_rate=cfg.min_category_pass_rate,
            min_judge_score=cfg.min_judge_score,
        )
        report = detector.detect(results, output_path)
        payload = {
            **report.to_dict(),
            "summary": summary.to_dict(),
            "dataset_version": cfg.dataset_version,
        }
        if args.export_results:
            export_path = Path(args.export_results)
            export_path.parent.mkdir(parents=True, exist_ok=True)
            export_path.write_text(
                json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
            print(f"[OK] Exported evaluation report -> {export_path}")

        print(
            f"  Baseline pass rate: {report.baseline_pass_rate:.2%} | "
            f"Degradation: {report.degradation_pct:.2%} | p={report.statistical_significance:.4f}"
        )
        if not report.gate_passed:
            print("[FAIL] Evaluation quality gate breached!", file=sys.stderr)
            return 1
        print("[PASS] Evaluation quality gate passed (no regression detected).")
        return 0

    previous = manager.load_baseline(output_path) if output_path.is_file() else None
    baseline = manager.build_baseline(
        summary,
        dataset_path,
        dataset_version=args.dataset_version or cfg.dataset_version,
        adapter_model=str(getattr(adapter, "model", type(adapter).__name__)),
    )
    saved = manager.save_baseline(baseline, output_path)
    print(f"[OK] Saved baseline -> {saved}")

    if args.update_hash:
        digest = manager.save_dataset_hash(dataset_path, hash_path)
        print(f"[OK] Updated dataset hash -> {hash_path} ({digest})")

    if previous is not None:
        deltas = manager.diff_baselines(previous, baseline)
        print(f"  Diff vs previous baseline: pass_rate_delta={deltas['pass_rate_delta']:+.4f}")

    if args.export_results:
        export_path = Path(args.export_results)
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(
            json.dumps(
                {
                    "is_regression": False,
                    "gate_passed": summary.pass_rate >= cfg.min_pass_rate,
                    "pass_rate": round(summary.pass_rate * 100.0, 2),
                    "baseline_pass_rate": round(summary.pass_rate * 100.0, 2),
                    "degradation": 0.0,
                    "p_value": 1.0,
                    "summary": summary.to_dict(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"[OK] Exported evaluation report -> {export_path}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run golden dataset evaluation to update or verify baseline metrics."
    )
    parser.add_argument("--config", default="eval_config.yaml", help="Path to eval_config.yaml")
    parser.add_argument("--dataset", default="", help="Override path to JSONL golden dataset")
    parser.add_argument("--output", default="", help="Override path to baseline JSON file")
    parser.add_argument("--hash-path", default="", help="Override path to .hash lock file")
    parser.add_argument("--dataset-version", default="", help="Override dataset_version label")
    parser.add_argument(
        "--live-provider",
        default=os.environ.get("EVAL_LIVE_PROVIDER", "deterministic"),
        help="deterministic (default, $0), bedrock, anthropic, or openai",
    )
    parser.add_argument("--update-hash", action="store_true", help="Also refresh .hash digest")
    parser.add_argument("--check-pii", action="store_true", help="Abort if PII found in dataset")
    parser.add_argument(
        "--check-regression",
        action="store_true",
        help="Compare against existing baseline and exit 1 on regression (CI gate mode)",
    )
    parser.add_argument("--export-results", default="", help="Write JSON report for CI PR comment")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_run_async(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
