"""Unit tests for CedarSchema and PolicyTestGenerator (W5-03)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings

from product_value_system.policy import (
    AuthorizationRequest,
    CedarSchema,
    PolicyTestGenerator,
    append_edge_cases_to_golden,
)

pytestmark = pytest.mark.unit

SCHEMA_FILE = Path(__file__).resolve().parents[3] / "policies" / "schema.cedarschema"


def test_schema_from_file_extracts_entities_actions_and_context() -> None:
    schema = CedarSchema.from_file(SCHEMA_FILE)
    assert "Agent" in schema.entity_types
    assert "Tool" in schema.entity_types
    assert set(schema.actions) == {"read", "write", "execute", "deploy", "query", "call", "approve"}
    assert schema.context_fields["environment"] == "String"
    assert schema.context_fields["has_human_approval"] == "Bool"
    assert schema.context_fields["iteration_count"] == "Long"


def test_schema_from_empty_text_uses_defaults() -> None:
    schema = CedarSchema.from_text("// empty")
    assert len(schema.actions) == 7
    assert "Agent" in schema.entity_types


@settings(max_examples=25, deadline=None, derandomize=True)
@given(PolicyTestGenerator().principal_strategy())
def test_principal_strategy_produces_valid_agent(principal: object) -> None:
    assert getattr(principal, "type") == "ProductValueSystem::Agent"
    attrs = getattr(principal, "attributes")
    assert attrs["trustLevel"] in {"low", "medium", "high"}
    assert 0.01 <= attrs["costBudget"] <= 500.0


@settings(max_examples=15, deadline=None, derandomize=True)
@given(PolicyTestGenerator().principal_strategy(roles=["build"], trust_levels=["high"]))
def test_principal_strategy_filters_roles_and_trust(principal: object) -> None:
    attrs = getattr(principal, "attributes")
    assert attrs["role"] == "build"
    assert attrs["trustLevel"] == "high"


@settings(max_examples=20, deadline=None, derandomize=True)
@given(PolicyTestGenerator().action_strategy())
def test_action_strategy_within_schema(action: str) -> None:
    assert action in CedarSchema().actions


@settings(max_examples=10, deadline=None, derandomize=True)
@given(PolicyTestGenerator().action_strategy(actions=["read", "query"]))
def test_action_strategy_custom_pool(action: str) -> None:
    assert action in {"read", "query"}


@settings(max_examples=20, deadline=None, derandomize=True)
@given(PolicyTestGenerator().resource_strategy())
def test_resource_strategy_assigns_environment_type(resource: object) -> None:
    rid = getattr(resource, "id")
    rtype = getattr(resource, "type")
    if rid in {"production", "staging"}:
        assert rtype == "ProductValueSystem::Environment"
    else:
        assert rtype == "ProductValueSystem::Tool"


@settings(max_examples=10, deadline=None, derandomize=True)
@given(PolicyTestGenerator().resource_strategy(resource_ids=["external_api"]))
def test_resource_strategy_marks_high_risk(resource: object) -> None:
    assert getattr(resource, "attributes")["requiresApproval"] is True


@settings(max_examples=20, deadline=None, derandomize=True)
@given(
    PolicyTestGenerator().context_strategy(
        environments=["sandbox"], stages=["build"], has_approval=True
    )
)
def test_context_strategy_respects_constraints(ctx: dict[str, object]) -> None:
    assert ctx["environment"] == "sandbox"
    assert ctx["stage"] == "build"
    assert ctx["has_human_approval"] is True
    assert 0 <= int(ctx["iteration_count"]) <= 20  # type: ignore[arg-type]


@settings(max_examples=20, deadline=None, derandomize=True)
@given(PolicyTestGenerator().authorization_request_strategy())
def test_authorization_request_strategy_builds_request(req: AuthorizationRequest) -> None:
    assert isinstance(req, AuthorizationRequest)
    assert req.action in CedarSchema().actions


@settings(max_examples=30, deadline=None, derandomize=True)
@given(PolicyTestGenerator().edge_case_request_strategy())
def test_edge_case_request_strategy_generates_requests(req: AuthorizationRequest) -> None:
    assert isinstance(req, AuthorizationRequest)
    assert "cost_so_far" in req.context


def test_invariant_decorator_runs_and_attaches_metadata() -> None:
    seen: list[str] = []

    @PolicyTestGenerator.invariant("Actions are always non-empty strings", max_examples=25)
    def _check(req: AuthorizationRequest) -> None:
        assert isinstance(req.action, str) and len(req.action) > 0
        seen.append(req.action)

    _check()
    assert len(seen) == 25
    assert getattr(_check, "__policy_invariant__") == "Actions are always non-empty strings"


def test_append_edge_cases_to_golden_creates_and_deduplicates(tmp_path: Path) -> None:
    golden = tmp_path / "golden.jsonl"
    case1 = {
        "id": "edge_001",
        "principal": "a",
        "action": "read",
        "resource": "r",
        "expected_decision": "DENY",
    }
    case2 = {
        "id": "edge_002",
        "principal": "b",
        "action": "query",
        "resource": "r",
        "expected_decision": "ALLOW",
    }
    assert append_edge_cases_to_golden(golden, [case1, case1, case2], policy_version="1.0.0") == 2
    assert append_edge_cases_to_golden(golden, [case2], policy_version="1.0.0") == 0
    rows = [
        json.loads(line) for line in golden.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert [r["id"] for r in rows] == ["edge_001", "edge_002"]
    assert rows[0]["policy_version"] == "1.0.0"


def test_append_edge_cases_handles_empty_list(tmp_path: Path) -> None:
    golden = tmp_path / "empty.jsonl"
    assert append_edge_cases_to_golden(golden, []) == 0
    assert golden.read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("idx", range(6))
def test_derandomized_strategy_matches_same_sequence(idx: int) -> None:
    from hypothesis import seed as h_seed

    gen = PolicyTestGenerator(seed=42 + idx)
    seq1: list[str] = []
    seq2: list[str] = []

    @h_seed(42 + idx)
    @settings(max_examples=5, deadline=None, database=None)
    @given(gen.action_strategy())
    def _c1(a: str) -> None:
        seq1.append(a)

    @h_seed(42 + idx)
    @settings(max_examples=5, deadline=None, database=None)
    @given(gen.action_strategy())
    def _c2(a: str) -> None:
        seq2.append(a)

    _c1()
    _c2()
    assert seq1 == seq2
