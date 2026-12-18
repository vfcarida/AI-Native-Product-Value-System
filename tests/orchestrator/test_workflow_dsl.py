"""Tests for WorkflowDSL YAML parsing, validation, example files, and CLI (W8-06)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from product_value_system.orchestrator.conditional_state_machine import (
    CycleDetectedError,
    WorkflowContext,
    WorkflowValidationError,
)
from product_value_system.orchestrator.decision_gate import ConditionEvaluationError
from product_value_system.orchestrator.workflow_dsl import WorkflowDSL, main

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "examples" / "workflows"


def test_parse_yaml_workflow() -> None:
    """WorkflowDSL parses a YAML mapping into a ConditionalStateMachine."""
    yaml_content = """
name: "Test Workflow"
stages:
  - name: "stage_a"
    executor: "discovery"
  - name: "stage_b"
    executor: "insight"
    condition: "result.score > 0.5"
"""
    workflow_def = yaml.safe_load(yaml_content)
    machine = WorkflowDSL.parse(workflow_def)

    assert len(machine.stages) == 2
    assert "stage_a" in machine.stages
    assert "stage_b" in machine.stages


@pytest.mark.parametrize(
    "filename",
    [
        "linear_workflow.yaml",
        "conditional_workflow.yaml",
        "branching_workflow.yaml",
        "parallel_workflow.yaml",
        "retry_workflow.yaml",
        "complex_workflow.yaml",
    ],
)
@pytest.mark.asyncio
async def test_all_example_workflows_load_and_execute_cleanly(filename: str) -> None:
    """Every shipped YAML workflow example validates and executes end-to-end offline."""
    path = EXAMPLES_DIR / filename
    assert path.exists(), f"Missing example workflow: {path}"
    machine = WorkflowDSL.load_from_file(path)
    result = await machine.execute(WorkflowContext(input_data={"score": 0.85}))
    assert result.succeeded is True
    assert "discovery" in result.stages_executed
    assert "deployment" in result.stages_executed


@pytest.mark.asyncio
async def test_conditional_workflow_yaml_skips_stages_on_low_score() -> None:
    """conditional_workflow.yaml skips experiment and optimization when score <= 0.5."""
    machine = WorkflowDSL.load_from_file(EXAMPLES_DIR / "conditional_workflow.yaml")
    result = await machine.execute(WorkflowContext(input_data={"score": 0.35}))
    assert result.succeeded is True
    assert "experiment" in result.stages_skipped
    assert "optimization" in result.stages_skipped
    assert "deployment" in result.stages_executed


@pytest.mark.asyncio
async def test_branching_workflow_yaml_routes_all_three_branches() -> None:
    """branching_workflow.yaml routes aggressive, balanced, and conservative paths accurately."""
    machine = WorkflowDSL.load_from_file(EXAMPLES_DIR / "branching_workflow.yaml")

    high = await machine.execute(WorkflowContext(input_data={"score": 0.92}))
    mid = await machine.execute(WorkflowContext(input_data={"score": 0.68}))
    low = await machine.execute(WorkflowContext(input_data={"score": 0.30}))

    assert "optimization_aggressive" in high.stages_executed
    assert "optimization_balanced" not in high.stages_executed
    assert "optimization_balanced" in mid.stages_executed
    assert "optimization_conservative" in low.stages_executed
    assert all("deployment" in r.stages_executed for r in (high, mid, low))


@pytest.mark.asyncio
async def test_retry_workflow_yaml_skips_exhausted_experiment() -> None:
    """retry_workflow.yaml recovers via skip_on_exhaustion when experiment fails."""
    machine = WorkflowDSL.load_from_file(EXAMPLES_DIR / "retry_workflow.yaml")
    result = await machine.execute(WorkflowContext(input_data={"fail_stages": ["experiment"]}))
    assert result.succeeded is True
    assert "experiment" in result.stages_skipped
    assert "deployment" in result.stages_executed


@pytest.mark.asyncio
async def test_complex_workflow_yaml_combines_parallel_skip_and_branch() -> None:
    """complex_workflow.yaml runs parallel group, skips experiment on low score, and branches."""
    machine = WorkflowDSL.load_from_file(EXAMPLES_DIR / "complex_workflow.yaml")
    result = await machine.execute(WorkflowContext(input_data={"score": 0.30}))

    assert result.succeeded is True
    assert "insight" in result.stages_executed
    assert "opportunity" in result.stages_executed
    assert "experiment" in result.stages_skipped
    assert "optimization_conservative" in result.stages_executed
    assert "deployment" in result.stages_executed


@pytest.mark.asyncio
async def test_custom_executor_registration_and_overrides() -> None:
    """WorkflowDSL supports both global executor registration and per-call overrides."""

    async def custom_fn(ctx: WorkflowContext) -> dict[str, int]:
        return {"double": int(ctx.input_data.get("n", 2)) * 2}

    WorkflowDSL.register_executor("custom_doubler", custom_fn)
    try:
        yaml_text = """
name: "Custom"
stages:
  - name: "s1"
    executor: "custom_doubler"
"""
        machine = WorkflowDSL.load_from_yaml(yaml_text)
        res = await machine.execute(WorkflowContext(input_data={"n": 5}))
        assert res.context.last_result == {"double": 10}
    finally:
        assert WorkflowDSL.unregister_executor("custom_doubler") is True


def test_dsl_rejects_missing_executor_and_duplicate_stages() -> None:
    """Fail-fast validation catches unknown executors and duplicate stage names."""
    with pytest.raises(WorkflowValidationError, match="Unknown stage executor"):
        WorkflowDSL.load_from_yaml("stages:\n  - name: a\n    executor: does_not_exist\n")

    with pytest.raises(WorkflowValidationError, match="Duplicate stage name"):
        WorkflowDSL.load_from_yaml(
            "stages:\n  - name: a\n    executor: discovery\n  - name: a\n    executor: insight\n"
        )


def test_dsl_rejects_cycles_invalid_yaml_and_unsafe_conditions() -> None:
    """YAML syntax errors, cycles, and unsafe condition expressions fail fast on load."""
    with pytest.raises(WorkflowValidationError, match="Invalid YAML"):
        WorkflowDSL.load_from_yaml("stages: [unterminated")

    cycle_yaml = """
stages:
  - name: "a"
    executor: "discovery"
  - name: "b"
    executor: "insight"
transitions:
  - from: "a"
    to: "b"
  - from: "b"
    to: "a"
"""
    with pytest.raises(CycleDetectedError):
        WorkflowDSL.load_from_yaml(cycle_yaml)

    unsafe_yaml = """
stages:
  - name: "a"
    executor: "discovery"
    condition: "__import__('os').system('id')"
"""
    with pytest.raises(ConditionEvaluationError):
        WorkflowDSL.load_from_yaml(unsafe_yaml)


def test_workflow_dsl_cli_validate_and_json_execution(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI entrypoint validates and executes YAML workflows emitting clean JSON."""
    rc_val = main([str(EXAMPLES_DIR / "conditional_workflow.yaml"), "--validate-only"])
    assert rc_val == 0
    assert "VALID:" in capsys.readouterr().out

    rc_run = main(
        [
            str(EXAMPLES_DIR / "conditional_workflow.yaml"),
            "--input",
            "score=0.3",
            "--json",
        ]
    )
    assert rc_run == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["succeeded"] is True
    assert "experiment" in payload["stages_skipped"]


def test_workflow_dsl_cli_returns_nonzero_on_invalid_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI exits with code 1 when workflow validation fails."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("stages:\n  - name: x\n    executor: unknown_exec\n", encoding="utf-8")
    rc = main([str(bad)])
    assert rc == 1
    assert "Workflow validation error" in capsys.readouterr().err
