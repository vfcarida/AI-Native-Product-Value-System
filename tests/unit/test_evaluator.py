"""Unit tests for deterministic targeting and A/B variant evaluation (W3-03)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from product_value_system.feature_flags.evaluator import (
    FlagContext,
    FlagEvaluator,
    normalize_targeting,
)

pytestmark = [pytest.mark.unit]


def test_disabled_and_deleted_flags_fail_closed() -> None:
    ev = FlagEvaluator()
    ctx = FlagContext(user_id="user-1")

    disabled = ev.evaluate(
        {"key": "f", "enabled": False, "targeting": {"user_whitelist": ["user-1"]}},
        ctx,
    )
    assert disabled.enabled is False
    assert disabled.variant is None
    assert disabled.reason == "flag_disabled_globally"
    assert disabled.flag_name == "f"
    assert disabled.to_dict()["flag_key"] == "f"

    deleted = ev.evaluate(
        {"key": "f", "enabled": True, "deleted_at": "2026-12-09T00:00:00Z"},
        ctx,
    )
    assert deleted.enabled is False
    assert deleted.reason == "flag_deleted"


def test_empty_cohort_rules_does_not_enable_zero_percent_flag() -> None:
    ev = FlagEvaluator()
    flag = {
        "key": "safe_flag",
        "enabled": True,
        "targeting": {"cohort_rules": []},
        "rollout": {"percentage": 0},
        "default_value": False,
    }
    res = ev.evaluate(flag, FlagContext(user_id="anyone"))
    assert res.enabled is False
    assert res.reason == "default_value"


def test_whitelist_and_blacklist_precedence() -> None:
    ev = FlagEvaluator()
    flag = {
        "key": "targeted",
        "enabled": True,
        "targeting": {
            "user_whitelist": ["vip-1", "both-1"],
            "user_blacklist": ["blocked-1", "both-1"],
        },
        "rollout": {"percentage": 100},
    }
    assert ev.evaluate(flag, FlagContext("vip-1")).reason == "user_whitelist_match"
    assert ev.evaluate(flag, FlagContext("both-1")).enabled is True
    blocked = ev.evaluate(flag, FlagContext("blocked-1"))
    assert blocked.enabled is False
    assert blocked.reason == "user_blacklist_match"


@pytest.mark.parametrize(
    ("operator", "expected", "actual", "should_match"),
    [
        ("equals", "US", "US", True),
        ("eq", "US", "EU", False),
        ("not_equals", "EU", "US", True),
        ("neq", "US", "US", False),
        ("in", ["premium", "enterprise"], "premium", True),
        ("in", ["premium"], "free", False),
        ("not_in", ["free", "trial"], "enterprise", True),
        ("not_in", ["free"], "free", False),
        ("contains", "@corp.io", "alice@corp.io", True),
        ("not_contains", "@spam.io", "alice@corp.io", True),
        ("starts_with", "br-", "br-south-1", True),
        ("ends_with", "-prod", "payments-prod", True),
        ("gt", 10, 15, True),
        ("gt", 10, 10, False),
        ("gte", 10, 10, True),
        ("lt", 5.5, 2.0, True),
        ("lte", 5, 5, True),
        ("gt", 1, True, False),
        ("exists", True, "present", True),
        ("exists", False, "present", False),
        ("regex", r"^team-[0-9]+$", "team-42", True),
        ("regex", r"[invalid", "team-42", False),
        ("regex", "a" * 250, "a" * 250, False),
        ("unknown_op", "x", "x", False),
    ],
)
def test_cohort_operators(
    operator: str,
    expected: Any,
    actual: Any,
    should_match: bool,
) -> None:
    ev = FlagEvaluator()
    flag = {
        "key": "op_flag",
        "enabled": True,
        "targeting": {
            "cohort_rules": [{"attribute": "attr", "operator": operator, "value": expected}]
        },
        "rollout": {"percentage": 0},
    }
    res = ev.evaluate(flag, FlagContext("u-1", {"attr": actual}))
    assert res.enabled is should_match


def test_cohort_and_or_and_nested_custom_rules() -> None:
    ev = FlagEvaluator()
    flag_and = {
        "key": "cohort_and",
        "enabled": True,
        "targeting": {
            "cohort_logic": "and",
            "cohort_rules": [
                {"attribute": "region", "operator": "equals", "value": "US"},
                {"attribute": "tier", "operator": "in", "value": ["premium", "enterprise"]},
            ],
        },
    }
    assert ev.evaluate(flag_and, FlagContext("u1", {"region": "US", "tier": "premium"})).enabled
    assert not ev.evaluate(flag_and, FlagContext("u2", {"region": "US", "tier": "free"})).enabled

    flag_or = {
        "key": "cohort_or",
        "enabled": True,
        "targeting": {
            "cohort_logic": "or",
            "cohort_rules": [
                {"attribute": "region", "operator": "equals", "value": "BR"},
                {"attribute": "beta", "operator": "equals", "value": True},
            ],
        },
    }
    assert ev.evaluate(flag_or, FlagContext("u3", {"region": "EU", "beta": True})).enabled
    assert not ev.evaluate(flag_or, FlagContext("u4", {"region": "EU", "beta": False})).enabled

    flag_nested = {
        "key": "nested",
        "enabled": True,
        "targeting": {
            "custom_rules": [
                {
                    "logic": "or",
                    "rules": [
                        {"attribute": "staff", "operator": "equals", "value": True},
                        {
                            "logic": "and",
                            "rules": [
                                {"attribute": "region", "operator": "equals", "value": "US"},
                                {"attribute": "age_days", "operator": "gte", "value": 90},
                            ],
                        },
                    ],
                }
            ]
        },
    }
    nested_hit = ev.evaluate(flag_nested, FlagContext("u5", {"region": "US", "age_days": 120}))
    assert nested_hit.enabled is True
    assert nested_hit.reason == "custom_rule_match"
    assert not ev.evaluate(flag_nested, FlagContext("u6", {"region": "US", "age_days": 30})).enabled


def test_relational_targeting_rules_normalization() -> None:
    normalized = normalize_targeting(
        {
            "targeting_rules": [
                {"rule_type": "user_blacklist", "rule_data": {"user_ids": ["b1"]}, "priority": 50},
                {"rule_type": "user_whitelist", "rule_data": {"user_ids": ["w1"]}, "priority": 100},
                {
                    "rule_type": "cohort",
                    "rule_data": {"attribute": "region", "operator": "equals", "value": "US"},
                    "priority": 40,
                },
                {
                    "rule_type": "cohort",
                    "rule_data": {
                        "logic": "or",
                        "rules": [{"attribute": "tier", "operator": "equals", "value": "vip"}],
                    },
                    "priority": 30,
                },
            ]
        }
    )
    assert normalized["user_whitelist"] == ["w1"]
    assert normalized["user_blacklist"] == ["b1"]
    assert len(normalized["cohort_rules"]) == 1
    assert len(normalized["custom_rules"]) == 1


def test_percentage_rollout_distribution_edges_and_monotonicity() -> None:
    ev = FlagEvaluator()
    users = [f"user-{i}" for i in range(1000)]

    def admitted(pct: int) -> set[str]:
        flag = {"key": "gradual_flag", "enabled": True, "rollout": {"percentage": pct}}
        return {u for u in users if ev.evaluate(flag, FlagContext(u)).enabled}

    s0, s10, s50, s100 = admitted(0), admitted(10), admitted(50), admitted(100)
    assert len(s0) == 0
    assert 70 <= len(s10) <= 130
    assert 450 <= len(s50) <= 550
    assert len(s100) == 1000
    assert s0 <= s10 <= s50 <= s100


def test_consistent_hashing_and_weighted_ab_variants() -> None:
    ev = FlagEvaluator()
    flag = {
        "key": "prompt_variant_test",
        "enabled": True,
        "rollout": {"percentage": 100},
        "variants": [
            {"key": "control", "weight": 50, "metadata": {"style": "baseline"}},
            {"key": "treatment_a", "weight": 25, "metadata": {"style": "concise"}},
            {"key": "treatment_b", "weight": 25, "metadata": {"style": "structured"}},
        ],
    }
    first = ev.evaluate(flag, FlagContext("user-123"))
    for _ in range(100):
        repeat = ev.evaluate(flag, FlagContext("user-123"))
        assert repeat.enabled == first.enabled
        assert repeat.variant == first.variant
    assert "style" in first.metadata

    counts = {"control": 0, "treatment_a": 0, "treatment_b": 0}
    for i in range(2000):
        res = ev.evaluate(flag, FlagContext(f"exp-user-{i}"))
        assert res.variant in counts
        counts[res.variant] += 1
    assert 900 <= counts["control"] <= 1100
    assert 420 <= counts["treatment_a"] <= 580
    assert 420 <= counts["treatment_b"] <= 580


def test_default_value_true_when_rollout_zero() -> None:
    ev = FlagEvaluator()
    res = ev.evaluate(
        {"key": "opt_out", "enabled": True, "rollout": {"percentage": 0}, "default_value": True},
        FlagContext("u-99"),
    )
    assert res.enabled is True
    assert res.variant == "default"
    assert res.reason == "default_value"


def test_large_catalog_10k_flags_latency() -> None:
    ev = FlagEvaluator()
    flags = {
        f"flag_{i}": {"key": f"flag_{i}", "enabled": True, "rollout": {"percentage": 50}}
        for i in range(10_000)
    }
    ctx = FlagContext("bench-user")
    t0 = time.perf_counter()
    for i in range(10_000):
        ev.evaluate(flags[f"flag_{i}"], ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms / 10_000.0 < 1.0
