"""Unit tests for PolicyCoverageAnalyzer and cedar_parser (W5-03)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from product_value_system.policy import (
    Agent,
    AgentRole,
    AuthorizationContext,
    AuthorizationRequest,
    CedarPolicyEvaluator,
    Classification,
    ConditionCoverage,
    Decision,
    EntityRef,
    PolicyCoverageAnalyzer,
    RiskLevel,
    Tool,
    TrustLevel,
    extract_policy_version,
    parse_cedar_policies,
)
from product_value_system.policy.cedar_parser import format_list_preview

pytestmark = pytest.mark.unit

SAMPLE_CEDAR = """
// @version 1.2.0
@id("allow_prod_analyst")
permit (
    principal in Team::"discovery",
    action in [Action::"read", Action::"analyze"],
    resource in Product::"core"
) when {
    context.environment == "production" &&
    principal.role == "analyst"
};
"""


def _req(
    env: str = "production", role: str = "analyst", action: str = "read", team: str = "discovery"
) -> AuthorizationRequest:
    return AuthorizationRequest(
        principal=EntityRef("Agent", "a-1", {"role": role, "team": team, "costBudget": 50.0}),
        action=action,
        resource=EntityRef("Product", "p-1", {"domain": "core", "tags": ["internal"]}),
        context={"environment": env, "cost_so_far": 1.0, "iteration_count": 0},
    )


def test_tracks_both_true_and_false_to_100_percent(tmp_path: Path) -> None:
    pfile = tmp_path / "sample.cedar"
    pfile.write_text(SAMPLE_CEDAR, encoding="utf-8")
    analyzer = PolicyCoverageAnalyzer(tmp_path)
    analyzer.start_tracking()
    assert analyzer.is_tracking is True
    assert (
        analyzer.evaluate_policy_file(pfile, _req("production", "analyst")).decision
        == Decision.ALLOW
    )
    assert analyzer.evaluate_policy_file(pfile, _req("staging", "viewer")).decision == Decision.DENY
    report = analyzer.stop_tracking()
    assert analyzer.is_tracking is False
    assert report.coverage_percent == 100.0
    assert report.untested_conditions == []
    assert report.total_policies == 1
    assert report.total_conditions == 2


def test_manual_record_evaluation_never_false_and_never_true() -> None:
    analyzer = PolicyCoverageAnalyzer("nonexistent_dir_xyz")
    assert analyzer.get_coverage_percent() == 100.0
    analyzer.record_evaluation("p", "ignored_while_stopped", True)
    assert analyzer.build_report().total_conditions == 0

    analyzer.start_tracking()
    analyzer.record_evaluation("p1", "principal.role == 'admin'", True)
    analyzer.record_evaluation("p1", "context.flag == true", False)
    analyzer.record_evaluation("", "empty_policy", True)
    report = analyzer.stop_tracking()
    assert report.coverage_percent == 0.0
    assert "principal.role == 'admin' (never False)" in report.untested_conditions
    assert "context.flag == true (never True)" in report.untested_conditions


def test_never_evaluated_condition_reported(tmp_path: Path) -> None:
    (tmp_path / "p.cedar").write_text(SAMPLE_CEDAR, encoding="utf-8")
    analyzer = PolicyCoverageAnalyzer(tmp_path)
    assert analyzer.get_coverage_percent() == 0.0
    assert any("(never evaluated)" in item for item in analyzer.get_untested_conditions())


def test_reset_clears_accumulated_counts(tmp_path: Path) -> None:
    pfile = tmp_path / "p.cedar"
    pfile.write_text(SAMPLE_CEDAR, encoding="utf-8")
    analyzer = PolicyCoverageAnalyzer(tmp_path)
    analyzer.start_tracking()
    analyzer.evaluate_policy_file(pfile, _req())
    analyzer.stop_tracking()
    analyzer.reset()
    assert all("(never evaluated)" in item for item in analyzer.get_untested_conditions())


def test_json_and_html_report_generation_and_save(tmp_path: Path) -> None:
    pfile = tmp_path / "p.cedar"
    pfile.write_text(SAMPLE_CEDAR, encoding="utf-8")
    (tmp_path / "broken.cedar").write_text(
        "permit (principal, action, resource) when { unclosed", encoding="utf-8"
    )
    analyzer = PolicyCoverageAnalyzer(tmp_path)
    report = analyzer.stop_tracking()
    assert len(report.errors) == 1

    json_file = report.save_json(tmp_path / "out" / "cov.json")
    html_file = report.save_html(tmp_path / "out" / "cov.html")
    parsed_json = json.loads(json_file.read_text(encoding="utf-8"))
    assert parsed_json["total_conditions"] == 2
    html_text = html_file.read_text(encoding="utf-8")
    assert "<html>" in html_text
    assert "Coverage: 0.0%" in html_text
    assert "allow_prod_analyst" in html_text
    assert "Instrumentation Warnings" in html_text


def test_annotate_policy_file_marks_covered_partial_and_uncovered(tmp_path: Path) -> None:
    policy = """
permit (principal, action, resource) when {
    context.a == 1 &&
    context.b == 2 &&
    context.c == 3 &&
    context.d == 4
};
"""
    pfile = tmp_path / "ann.cedar"
    pfile.write_text(policy, encoding="utf-8")
    analyzer = PolicyCoverageAnalyzer(tmp_path)
    analyzer.start_tracking()
    analyzer.record_evaluation("ann_policy_0", "context.a == 1", True)
    analyzer.record_evaluation("ann_policy_0", "context.a == 1", False)
    analyzer.record_evaluation("ann_policy_0", "context.b == 2", True)
    analyzer.record_evaluation("ann_policy_0", "context.c == 3", False)
    analyzer.stop_tracking()

    out = analyzer.annotate_policy_file(pfile, tmp_path / "ann.out")
    text = out.read_text(encoding="utf-8")
    assert "[COVERED]" in text
    assert "[PARTIAL:T]" in text
    assert "[PARTIAL:F]" in text
    assert "[UNCOVERED]" in text


def test_incremental_policy_files_scope(tmp_path: Path) -> None:
    p1 = tmp_path / "one.cedar"
    p2 = tmp_path / "two.cedar"
    p1.write_text("permit (principal, action, resource) when { context.x == 1 };", encoding="utf-8")
    p2.write_text("permit (principal, action, resource) when { context.y == 2 };", encoding="utf-8")
    analyzer = PolicyCoverageAnalyzer(tmp_path, policy_files=[p1])
    assert analyzer.build_report().total_conditions == 1
    # Evaluating uncatalogued file still works lazily
    assert analyzer.evaluate_policy_file(p2, _req()).decision == Decision.DENY


def test_condition_coverage_to_dict() -> None:
    cc = ConditionCoverage(policy_id="p", condition="c", line_number=3, true_count=1, false_count=2)
    assert cc.is_covered is True
    assert cc.missing_label is None
    assert cc.to_dict()["covered"] is True


@pytest.mark.parametrize(
    ("expr", "ctx", "expected"),
    [
        ("context.a != 2", {"a": 1}, Decision.ALLOW),
        ("context.a != 1", {"a": 1}, Decision.DENY),
        ("context.a <= 5", {"a": 5}, Decision.ALLOW),
        ("context.a <= 5", {"a": 6}, Decision.DENY),
        ("context.a > 5", {"a": 6}, Decision.ALLOW),
        ("context.a > 5", {"a": 5}, Decision.DENY),
        ("context.a == 1 || context.b == 2", {"a": 0, "b": 2}, Decision.ALLOW),
        ("context.a == 1 || context.b == 2", {"a": 0, "b": 0}, Decision.DENY),
        ("!(context.blocked == true)", {"blocked": False}, Decision.ALLOW),
        (
            "(context.a == 1 || context.b == 2) && context.c == 3",
            {"a": 1, "b": 0, "c": 3},
            Decision.ALLOW,
        ),
        ('"internal" in resource.tags', {}, Decision.ALLOW),
        ('"secret" in resource.tags', {}, Decision.DENY),
        ('context.role in ["a", "b"]', {"role": "b"}, Decision.ALLOW),
        ("context.flag", {"flag": True}, Decision.ALLOW),
        ("context.flag == 1", {"flag": True}, Decision.DENY),
        ("context.flag != 1", {"flag": True}, Decision.ALLOW),
        ("context.missing < 5", {}, Decision.DENY),
        ("context.a == 1.5", {"a": Decimal("1.5")}, Decision.ALLOW),
    ],
)
def test_cedar_parser_expression_operators(
    expr: str, ctx: dict[str, object], expected: Decision
) -> None:
    ev = CedarPolicyEvaluator(f"permit (principal, action, resource) when {{ {expr} }};")
    assert (
        ev.is_authorized(
            AuthorizationRequest(
                EntityRef("Agent", "a"), "read", EntityRef("Tool", "t", {"tags": ["internal"]}), ctx
            )
        ).decision
        == expected
    )


def test_cedar_parser_syntax_errors() -> None:
    with pytest.raises(ValueError, match="trailing"):
        parse_cedar_policies("garbage_token")
    with pytest.raises(ValueError, match="before policy header"):
        parse_cedar_policies("bad permit (principal, action, resource);")
    with pytest.raises(ValueError, match="Unterminated"):
        parse_cedar_policies("permit (principal, action, resource)")
    with pytest.raises(ValueError, match="Expected"):
        parse_cedar_policies("permit (principal, action, resource) invalid {}")
    with pytest.raises(ValueError, match="Unclosed"):
        parse_cedar_policies("permit (principal, action, resource) when { context.x == 1")


def test_entity_and_request_from_entities_and_helpers() -> None:
    role = AgentRole(name="discovery", trust_level=TrustLevel.LOW)
    agent = Agent(
        id="d-1",
        role=role,
        version="1.0",
        cost_budget=Decimal("25.0"),
        allowed_environments={"sandbox"},
    )
    tool = Tool(
        name="knowledge_base",
        classification=Classification.READ,
        risk_level=RiskLevel.LOW,
        data_access=set(),
        requires_approval=False,
    )
    ctx = AuthorizationContext(
        environment="sandbox",
        has_human_approval=False,
        cost_so_far=Decimal("1.0"),
        iteration_count=0,
        stage="discovery",
    )
    req = AuthorizationRequest.from_entities(agent, "query", tool, ctx)
    assert req.principal.id == "d-1"
    assert req.resource.id == "knowledge_base"
    assert req.to_engine_kwargs()["principal"]["role"] == "discovery"

    assert (
        AuthorizationRequest.from_dict(
            {"principal": "alice", "action": {"id": "read"}, "resource": "doc"}
        ).principal.id
        == "alice"
    )
    assert extract_policy_version("permit (principal, action, resource);") == "0.0.0"
    assert format_list_preview(["a", "b"], limit=5) == "a, b"
    assert "+2 more" in format_list_preview(["1", "2", "3", "4", "5"], limit=3)
