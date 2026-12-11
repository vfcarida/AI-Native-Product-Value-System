"""Performance benchmarks validating W5-03 policy evaluation and diff budgets."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    Decision,
    PolicyVersionManager,
)

pytestmark = pytest.mark.benchmark

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = REPO_ROOT / "policies" / "agent_authorization.cedar"
GOLDEN_PATH = REPO_ROOT / "tests" / "policy" / "fixtures" / "golden_authorization_decisions.jsonl"
POLICY_TEXT = POLICY_FILE.read_text(encoding="utf-8")
GOLDEN_REQS = [
    AuthorizationRequest.from_dict(json.loads(line))
    for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines()
    if line.strip()
]


def test_single_policy_evaluation_under_10ms(benchmark: Any) -> None:
    evaluator = CedarPolicyEvaluator(POLICY_TEXT, source_name="agent_authorization")
    req = GOLDEN_REQS[0]

    def _eval() -> Decision:
        return evaluator.is_authorized(req).decision

    dec = benchmark(_eval)
    assert dec in {Decision.ALLOW, Decision.DENY}
    if benchmark.stats is not None:
        assert (benchmark.stats["mean"] * 1000.0) < 10.0


def test_breaking_change_detection_240_requests_under_10s(benchmark: Any) -> None:
    mutated = POLICY_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 5")
    manager = PolicyVersionManager(POLICY_FILE, GOLDEN_PATH)

    def _diff() -> int:
        report = manager.detect_breaking_changes(POLICY_TEXT, mutated)
        return len(report.breaking_changes)

    count = benchmark.pedantic(_diff, rounds=5, iterations=1)
    assert count > 0
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 10.0


def test_golden_batch_240_evaluations_under_1s() -> None:
    evaluator = CedarPolicyEvaluator(POLICY_TEXT, source_name="agent_authorization")
    t0 = time.perf_counter()
    for req in GOLDEN_REQS:
        evaluator.is_authorized(req)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
