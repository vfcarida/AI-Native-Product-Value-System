"""Tests for SafeConditionEvaluator and DecisionGate (W8-06)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest

from product_value_system.orchestrator.conditional_state_machine import WorkflowContext
from product_value_system.orchestrator.decision_gate import (
    ConditionEvaluationError,
    DecisionGate,
    SafeConditionEvaluator,
)


@dataclass
class _ScoreResult:
    score: float
    tags: list[str]


def test_safe_evaluator_supports_attribute_and_dict_access() -> None:
    """Both dot notation and subscripting work on dict and dataclass results."""
    dict_ctx = WorkflowContext(last_result={"score": 0.85, "tier": "pro"})
    obj_ctx = WorkflowContext(last_result=_ScoreResult(score=0.85, tags=["mvp", "ai"]))

    assert SafeConditionEvaluator.evaluate("result.score > 0.8", dict_ctx) is True
    assert SafeConditionEvaluator.evaluate("result['score'] > 0.8", dict_ctx) is True
    assert SafeConditionEvaluator.evaluate("result.score > 0.8", obj_ctx) is True
    assert SafeConditionEvaluator.evaluate("'ai' in result.tags", obj_ctx) is True


def test_safe_evaluator_supports_nested_boolean_and_chained_comparisons() -> None:
    """Compound AND/OR/NOT and chained numeric comparisons evaluate accurately."""
    ctx = WorkflowContext(
        input_data={"env": "staging", "budget": 500},
        last_result={"score": 0.72, "status": "ok"},
        variables={"approved": True},
    )
    expr = (
        "0.5 < result.score <= 0.8 and inputs.env in ['staging', 'prod'] "
        "and not (variables.approved == False)"
    )
    assert SafeConditionEvaluator.evaluate(expr, ctx) is True
    assert (
        SafeConditionEvaluator.evaluate("result.score < 0.5 or inputs.budget < 100", ctx) is False
    )


def test_safe_evaluator_supports_whitelisted_pure_functions_and_arithmetic() -> None:
    """Whitelisted functions (len, round, min, max, abs) and arithmetic work safely."""
    ctx = WorkflowContext(last_result={"items": [1, 2, 3], "delta": -4})
    assert SafeConditionEvaluator.evaluate("len(result.items) == 3", ctx) is True
    assert SafeConditionEvaluator.evaluate("abs(result.delta) + 1 == 5", ctx) is True
    assert SafeConditionEvaluator.evaluate("max(1, 2, 3) > 2", ctx) is True


@pytest.mark.parametrize(
    "malicious_expr",
    [
        "().__class__.__base__.__subclasses__()",
        "__import__('os').system('echo pwned')",
        "context.__dict__",
        "eval('1+1')",
        "open('/etc/passwd')",
        "(lambda x: x)(1)",
        "[x for x in [1, 2]]",
        "result.score > 0.5; import os",
    ],
)
def test_safe_evaluator_blocks_code_injection_and_dunders(malicious_expr: str) -> None:
    """Unsafe AST constructs and dunder attributes are rejected immediately."""
    ctx = WorkflowContext(last_result={"score": 0.9})
    with pytest.raises(ConditionEvaluationError):
        SafeConditionEvaluator.validate_expression(malicious_expr)
    assert SafeConditionEvaluator.evaluate(malicious_expr, ctx) is False


def test_safe_evaluator_rejects_empty_and_overlong_expressions() -> None:
    """Empty and oversized expressions fail validation."""
    with pytest.raises(ConditionEvaluationError):
        SafeConditionEvaluator.validate_expression("   ")
    with pytest.raises(ConditionEvaluationError):
        SafeConditionEvaluator.validate_expression("1 + " * 200 + "1")


def test_safe_evaluator_handles_missing_keys_gracefully() -> None:
    """Missing keys return False by default and raise when raise_on_error=True."""
    ctx = WorkflowContext(last_result={"score": 0.7})
    assert SafeConditionEvaluator.evaluate("result.nonexistent > 0", ctx) is False
    with pytest.raises(ConditionEvaluationError):
        SafeConditionEvaluator.evaluate("result.nonexistent > 0", ctx, raise_on_error=True)


def test_safe_evaluator_latency_under_5ms() -> None:
    """Condition evaluation overhead stays well under the 5ms NFR1 ceiling."""
    ctx = WorkflowContext(last_result={"score": 0.88, "region": "us-east-1"})
    expr = "result.score >= 0.8 and result.region in ['us-east-1', 'eu-west-1']"
    t0 = time.perf_counter()
    iterations = 200
    for _ in range(iterations):
        assert SafeConditionEvaluator.evaluate(expr, ctx) is True
    avg_ms = ((time.perf_counter() - t0) / iterations) * 1000.0
    assert avg_ms < 5.0


def test_decision_gate_n_way_ordered_routing() -> None:
    """DecisionGate selects the first matching rule in priority order."""
    gate = DecisionGate.from_branches(
        "opt_gate",
        {
            "result.score > 0.8": "aggressive",
            "result.score > 0.5": "balanced",
            "default": "conservative",
        },
    )

    high = gate.evaluate(WorkflowContext(last_result={"score": 0.91}))
    mid = gate.evaluate(WorkflowContext(last_result={"score": 0.65}))
    low = gate.evaluate(WorkflowContext(last_result={"score": 0.25}))

    assert high.selected_stage == "aggressive"
    assert high.used_default is False
    assert mid.selected_stage == "balanced"
    assert low.selected_stage == "conservative"
    assert low.used_default is True
    assert low.to_dict()["gate_name"] == "opt_gate"


def test_decision_gate_no_match_without_default_returns_none() -> None:
    """DecisionGate without a default branch returns selected_stage=None when unmatched."""
    gate = DecisionGate.from_branches("strict_gate", {"result.score > 0.9": "fast_track"})
    outcome = gate.evaluate(WorkflowContext(last_result={"score": 0.4}))
    assert outcome.selected_stage is None
    assert outcome.used_default is False


def test_decision_gate_callable_predicates_and_error_isolation() -> None:
    """Callable rules isolate predicate exceptions and fall through safely."""
    gate = DecisionGate(name="callable_gate", default_stage="fallback")
    gate.add_rule(lambda _ctx: 1 / 0 > 0, "broken_target", label="div_zero")
    gate.add_rule(lambda ctx: ctx.input_data.get("vip") is True, "vip_lane", label="vip_check")

    vip_out = gate.evaluate(WorkflowContext(input_data={"vip": True}))
    std_out = gate.evaluate(WorkflowContext(input_data={"vip": False}))

    assert vip_out.selected_stage == "vip_lane"
    assert vip_out.matched_rule == "vip_check"
    assert std_out.selected_stage == "fallback"
    assert gate.target_stages() == ["broken_target", "vip_lane", "fallback"]
