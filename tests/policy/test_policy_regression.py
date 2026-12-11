"""Golden-dataset regression suite covering 240 authorization decisions (W5-03)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    Decision,
    PolicyEngine,
)

pytestmark = [pytest.mark.regression, pytest.mark.policy_validation]

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = REPO_ROOT / "policies" / "agent_authorization.cedar"
GOLDEN_PATH = Path(__file__).resolve().parent / "fixtures" / "golden_authorization_decisions.jsonl"
GOLDEN_RECORDS: list[dict[str, Any]] = [
    json.loads(line)
    for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines()
    if line.strip()
]
POLICY_TEXT = POLICY_FILE.read_text(encoding="utf-8")
EVALUATOR = CedarPolicyEvaluator(POLICY_TEXT, source_name="agent_authorization")
ENGINE = PolicyEngine(policies_dir=REPO_ROOT / "policies", policies_file=POLICY_FILE)


def test_golden_dataset_size_uniqueness_and_rule_coverage() -> None:
    assert len(GOLDEN_RECORDS) >= 200
    ids = [str(r["id"]) for r in GOLDEN_RECORDS]
    assert len(ids) == len(set(ids))
    groups = Counter(str(r["rule_group"]) for r in GOLDEN_RECORDS)
    assert len(groups) >= 11
    for group, count in groups.items():
        assert count >= 5, f"Rule group {group} has only {count} cases (< 5)"
    raw = GOLDEN_PATH.read_text(encoding="utf-8")
    assert "@" not in raw


@pytest.mark.parametrize("record", GOLDEN_RECORDS, ids=[str(r["id"]) for r in GOLDEN_RECORDS])
def test_regression_golden_decision(record: dict[str, Any]) -> None:
    req = AuthorizationRequest.from_dict(record)
    expected = Decision(str(record["expected_decision"]).lower())
    assert EVALUATOR.is_authorized(req).decision == expected
    assert ENGINE.is_authorized(req).decision == expected


def test_regression_detects_intentionally_broken_policy() -> None:
    broken_text = POLICY_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 2")
    broken_eval = CedarPolicyEvaluator(broken_text, source_name="agent_authorization")
    mismatches = [
        rec["id"]
        for rec in GOLDEN_RECORDS
        if broken_eval.is_authorized(AuthorizationRequest.from_dict(rec)).decision
        != Decision(str(rec["expected_decision"]).lower())
    ]
    assert len(mismatches) > 0
