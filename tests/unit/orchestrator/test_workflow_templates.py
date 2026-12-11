"""Unit tests for WorkflowTemplate, built-ins, composition, and registry (W5-02)."""

from __future__ import annotations

from typing import Any

import pytest

from product_value_system.orchestrator import (
    MVPWorkflow,
    ProductionWorkflow,
    PrototypeWorkflow,
    Stage,
    TemplateCompositionError,
    TemplateParameter,
    TemplateRegistry,
    TemplateValidationError,
    WorkflowTemplate,
    compose_templates,
    default_template_registry,
)

pytestmark = pytest.mark.unit


class _DiscoveryAddonTemplate(WorkflowTemplate):
    def name(self) -> str:
        return "discovery_addon"

    def parameters(self) -> list[TemplateParameter]:
        return [
            TemplateParameter("region", str, "global", "Target market region"),
            TemplateParameter("depth", int, 2, "Research depth level"),
            TemplateParameter("weight", float, 1.0, "Scoring weight"),
        ]

    def build_workflow(self, **params: Any) -> list[Stage]:
        cfg = self.resolve_parameters(**params)
        return self.validate_workflow_stages(
            [
                Stage("intake_brief", metadata={"region": cfg["region"], "depth": cfg["depth"]}),
                Stage("stakeholder_map", depends_on=["intake_brief"]),
            ]
        )


def test_prototype_template_defaults_and_opt_in_gates() -> None:
    tpl = PrototypeWorkflow()
    names = [s.name for s in tpl.build_workflow()]
    assert "requirements_gathering" in names
    assert "prototyping" in names
    assert "unit_tests" not in names
    assert "security_review" not in names

    full_proto = tpl.build_workflow(
        skip_tests=False, skip_security_review=False, parallel_research=False
    )
    full_names = [s.name for s in full_proto]
    assert "unit_tests" in full_names
    assert "security_review" in full_names
    comp = next(s for s in full_proto if s.name == "competitor_analysis")
    assert comp.depends_on == ["market_research"]
    assert comp.parallel_config is None


def test_mvp_template_parameters_and_parallel_config() -> None:
    tpl = MVPWorkflow()
    wf = tpl.build_workflow(skip_security_review=True, parallel_research=True)
    names = [s.name for s in wf]
    assert "security_review" not in names
    assert "unit_tests" in names
    assert "analytics_instrumentation" in names
    research = [s for s in wf if "research" in s.tags]
    assert len(research) == 3
    assert all(s.parallel_config is not None for s in research)

    minimal = tpl.build_workflow(
        skip_tests=True, skip_security_review=True, include_analytics=False, parallel_research=False
    )
    release = next(s for s in minimal if s.name == "mvp_release")
    assert release.depends_on == ["implementation"]


def test_production_template_full_rigor_and_overrides() -> None:
    tpl = ProductionWorkflow()
    wf = tpl.build_workflow()
    names = [s.name for s in wf]
    for expected in (
        "requirements_gathering",
        "market_research",
        "competitor_analysis",
        "user_research",
        "architecture_design",
        "implementation",
        "unit_tests",
        "integration_tests",
        "security_review",
        "compliance_check",
        "performance_validation",
        "canary_rollout",
        "production_release",
    ):
        assert expected in names

    lean = tpl.build_workflow(
        skip_tests=True,
        skip_security_review=True,
        full_validation=False,
        enable_canary=False,
        parallel_research=False,
    )
    assert "canary_rollout" not in [s.name for s in lean]
    assert "compliance_check" not in [s.name for s in lean]


def test_template_custom_executors_injection() -> None:
    custom_called = False

    def _custom_proto() -> str:
        nonlocal custom_called
        custom_called = True
        return "custom"

    wf = PrototypeWorkflow().build_workflow(executors={"prototyping": _custom_proto})
    proto = next(s for s in wf if s.name == "prototyping")
    assert proto.executor is _custom_proto


def test_template_parameter_validation_errors_include_schema() -> None:
    tpl = PrototypeWorkflow()
    with pytest.raises(TemplateValidationError, match="unknown parameter.*Expected schema"):
        tpl.build_workflow(nonexistent=True)
    with pytest.raises(TemplateValidationError, match="expected bool, got str"):
        tpl.build_workflow(skip_tests="yes")
    with pytest.raises(TemplateValidationError, match="executors"):
        tpl.build_workflow(executors="not-a-dict")

    addon = _DiscoveryAddonTemplate()
    with pytest.raises(TemplateValidationError, match="expected int, got bool"):
        addon.build_workflow(depth=True)
    assert addon.build_workflow(region="latam", depth=3, weight=2)


def test_template_required_parameter_and_stage_validation_errors() -> None:
    class _BrokenTemplate(WorkflowTemplate):
        def name(self) -> str:
            return "broken"

        def required_stages(self) -> set[str]:
            return {"must_exist"}

        def parameters(self) -> list[TemplateParameter]:
            return [TemplateParameter("token_budget", int, 0, "Budget", required=True)]

        def build_workflow(self, **params: Any) -> list[Stage]:
            mode = self.resolve_parameters(**params)["token_budget"]
            if mode == 1:
                return self.validate_workflow_stages([])
            if mode == 2:
                return self.validate_workflow_stages([Stage("other")])
            return self.validate_workflow_stages(
                [Stage("must_exist", depends_on=["b"]), Stage("b", depends_on=["must_exist"])]
            )

    tpl = _BrokenTemplate()
    with pytest.raises(TemplateValidationError, match="missing required parameter"):
        tpl.build_workflow()
    with pytest.raises(TemplateValidationError, match="empty workflow"):
        tpl.build_workflow(token_budget=1)
    with pytest.raises(TemplateValidationError, match="missing required stage"):
        tpl.build_workflow(token_budget=2)
    with pytest.raises(TemplateValidationError, match="invalid workflow graph"):
        tpl.build_workflow(token_budget=3)


def test_compose_templates_chains_and_rejects_conflicts() -> None:
    composed = compose_templates(
        [
            (_DiscoveryAddonTemplate(), {"region": "na"}),
            PrototypeWorkflow(),
        ]
    )
    req = next(s for s in composed if s.name == "requirements_gathering")
    assert req.depends_on == ["stakeholder_map"]

    with pytest.raises(TemplateCompositionError, match="duplicate stage name"):
        compose_templates([PrototypeWorkflow(), MVPWorkflow()])
    with pytest.raises(TemplateCompositionError, match="at least one"):
        compose_templates([])


def test_template_registry_operations_and_defaults() -> None:
    reg = default_template_registry()
    assert reg.list_templates() == ["mvp", "production", "prototype"]
    assert reg.has_template("MVP") is True
    assert isinstance(reg.get_template("prototype"), PrototypeWorkflow)

    with pytest.raises(TemplateValidationError, match="already registered"):
        reg.register(PrototypeWorkflow(), overwrite=False)
    assert reg.unregister("mvp") is True
    assert reg.unregister("mvp") is False
    with pytest.raises(KeyError, match="Available"):
        reg.get_template("mvp")

    class _BlankName(WorkflowTemplate):
        def name(self) -> str:
            return "   "

        def parameters(self) -> list[TemplateParameter]:
            return []

        def build_workflow(self, **params: Any) -> list[Stage]:
            return [Stage("x")]

    with pytest.raises(TemplateValidationError, match="non-empty"):
        TemplateRegistry().register(_BlankName())


def test_prototype_template_name_and_parameter_schema_summary() -> None:
    tpl = PrototypeWorkflow()
    assert tpl.name() == "prototype"
    summary = tpl.parameter_schema_summary()
    assert "skip_tests: bool" in summary
    assert "parallel_research: bool" in summary


def test_mvp_template_name_and_required_stages() -> None:
    tpl = MVPWorkflow()
    assert tpl.name() == "mvp"
    assert {"requirements_gathering", "architecture_design", "implementation", "mvp_release"} == (
        tpl.required_stages()
    )


def test_production_template_attaches_retry_policy_to_test_stages() -> None:
    wf = ProductionWorkflow().build_workflow()
    unit_stage = next(s for s in wf if s.name == "unit_tests")
    integ_stage = next(s for s in wf if s.name == "integration_tests")
    assert unit_stage.retry_policy is not None
    assert integ_stage.retry_policy is not None
    assert unit_stage.retry_policy.max_attempts == 3


def test_compose_templates_without_sequential_chaining_keeps_roots_independent() -> None:
    composed = compose_templates(
        [_DiscoveryAddonTemplate(), PrototypeWorkflow()],
        chain_sequentially=False,
    )
    req = next(s for s in composed if s.name == "requirements_gathering")
    intake = next(s for s in composed if s.name == "intake_brief")
    assert req.depends_on == []
    assert intake.depends_on == []


def test_template_registry_overwrite_replaces_existing_entry() -> None:
    reg = TemplateRegistry()
    first = PrototypeWorkflow()
    second = PrototypeWorkflow()
    reg.register(first)
    reg.register(second, overwrite=True)
    assert reg.get_template("prototype") is second


def test_template_default_executors_populate_context_metadata() -> None:
    from product_value_system.orchestrator import WorkflowContext

    wf = PrototypeWorkflow().build_workflow()
    first = wf[0]
    assert first.executor is not None
    ctx = WorkflowContext()
    out = first.executor(ctx)
    assert out["status"] == "ok"
    assert ctx.get_metadata(f"completed:{first.name}") is True


def test_template_float_parameter_rejects_bool_and_accepts_float() -> None:
    addon = _DiscoveryAddonTemplate()
    with pytest.raises(TemplateValidationError, match="expected float, got bool"):
        addon.build_workflow(weight=False)
    stages = addon.build_workflow(weight=2.5)
    assert len(stages) == 2
