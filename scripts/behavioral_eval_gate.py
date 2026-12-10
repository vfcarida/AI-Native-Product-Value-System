"""CLI behavioral regression gate for CI/CD pipelines (W4-04 / ADR-008).

Exits with status ``0`` when behavior matches the baseline (or bootstraps a new baseline
when none exists), and status ``1`` when ``should_block_deployment(regression)`` is ``True``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from product_value_system.evaluation.behavioral_evaluator import (
    BehavioralEvaluator,
    load_trajectories_from_jsonl,
)
from product_value_system.evaluation.behavioral_metrics import BehavioralProfile


def run_gate(
    *,
    trajectories_path: Path,
    baseline_path: Path | None,
    agent_type: str,
    config_path: Path,
    output_path: Path | None = None,
    update_baseline: bool = False,
) -> int:
    evaluator = BehavioralEvaluator.from_config(config_path)
    trajectories = load_trajectories_from_jsonl(trajectories_path)
    current = asyncio.run(evaluator.analyze(trajectories, agent_type=agent_type))

    baseline: BehavioralProfile | None = None
    if baseline_path is not None and baseline_path.is_file():
        baseline = BehavioralProfile.load(baseline_path)

    detector = evaluator.build_regression_detector(baseline, baseline_path=baseline_path)
    regression = asyncio.run(detector.detect(current))
    blocked = detector.should_block_deployment(regression)

    if update_baseline and baseline_path is not None and not blocked:
        current.save(baseline_path)

    payload = {
        "gate_passed": not blocked,
        "agent_type": agent_type,
        "profile": current.to_dict(),
        "regression": regression.to_dict(),
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(BehavioralEvaluator.format_report(current))
    print(f"\nRegression gate: {'BLOCKED' if blocked else 'PASSED'} — {regression.explanation}")
    return 1 if blocked else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run W4-04 behavioral regression eval gate.")
    parser.add_argument("--trajectories", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--agent-type", default="discovery")
    parser.add_argument("--config", type=Path, default=Path("config/behavioral_evaluation.yaml"))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)
    return run_gate(
        trajectories_path=args.trajectories,
        baseline_path=args.baseline,
        agent_type=args.agent_type,
        config_path=args.config,
        output_path=args.output,
        update_baseline=args.update_baseline,
    )


if __name__ == "__main__":
    raise SystemExit(main())
