"""YAML-based Workflow DSL parser, validator, and CLI runner (W8-06).

Parses declarative YAML workflow definitions into executable
:class:`~product_value_system.orchestrator.conditional_state_machine.ConditionalStateMachine`
instances with fail-fast schema, executor, condition, and DAG cycle validation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from product_value_system.orchestrator.conditional_state_machine import (
    ConditionalStateMachine,
    StageExecutorFn,
    WorkflowContext,
    WorkflowValidationError,
)
from product_value_system.orchestrator.decision_gate import SafeConditionEvaluator
from product_value_system.orchestrator.retry_strategy import RetryConfig


def _default_score_for(context: WorkflowContext, stage_name: str, default: float) -> float:
    stage_scores = context.input_data.get("stage_scores")
    if isinstance(stage_scores, Mapping) and stage_name in stage_scores:
        return float(stage_scores[stage_name])
    if "score" in context.input_data:
        return float(context.input_data["score"])
    if isinstance(context.last_result, Mapping) and "score" in context.last_result:
        return float(context.last_result["score"])
    return default


def _make_builtin_stage(
    stage_name: str,
    default_score: float,
    strategy: str | None = None,
) -> StageExecutorFn:
    async def _executor(context: WorkflowContext) -> dict[str, Any]:
        fail_stages = context.input_data.get("fail_stages")
        if isinstance(fail_stages, list) and stage_name in fail_stages:
            raise RuntimeError(f"Simulated failure in stage '{stage_name}'")
        score = _default_score_for(context, stage_name, default_score)
        payload: dict[str, Any] = {
            "stage": stage_name,
            "score": score,
            "status": "ok",
            "input_keys": sorted(context.input_data.keys()),
        }
        if strategy is not None:
            payload["strategy"] = strategy
        return payload

    _executor.__name__ = f"{stage_name}_stage"
    return _executor


_BUILTIN_STAGE_EXECUTORS: dict[str, StageExecutorFn] = {
    "discovery": _make_builtin_stage("discovery", 0.78),
    "insight": _make_builtin_stage("insight", 0.82),
    "concept": _make_builtin_stage("concept", 0.74),
    "opportunity": _make_builtin_stage("opportunity", 0.76),
    "experiment": _make_builtin_stage("experiment", 0.85),
    "learning": _make_builtin_stage("learning", 0.80),
    "optimization": _make_builtin_stage("optimization", 0.88),
    "optimization_aggressive": _make_builtin_stage(
        "optimization_aggressive", 0.92, strategy="aggressive"
    ),
    "optimization_balanced": _make_builtin_stage(
        "optimization_balanced", 0.84, strategy="balanced"
    ),
    "optimization_conservative": _make_builtin_stage(
        "optimization_conservative", 0.72, strategy="conservative"
    ),
    "deployment": _make_builtin_stage("deployment", 0.95),
}


class WorkflowDSL:
    """Declarative YAML workflow parser and validator for :class:`ConditionalStateMachine`.

    Supports registering custom executors globally or passing per-call overrides,
    parsing stages, conditions, retry configs, decision gates, parallel groups,
    and explicit transitions with fail-fast validation.
    """

    _custom_executors: dict[str, StageExecutorFn] = {}

    @classmethod
    def register_executor(cls, name: str, executor: StageExecutorFn) -> None:
        """Register a named stage executor available to parsed YAML workflows.

        Args:
            name: Executor identifier referenced by ``executor:`` in YAML.
            executor: Async or sync callable accepting :class:`WorkflowContext`.
        """
        if not name or not name.strip():
            raise WorkflowValidationError("Executor name must be non-empty")
        if not callable(executor):
            raise WorkflowValidationError(f"Executor '{name}' must be callable")
        cls._custom_executors[name.strip()] = executor

    @classmethod
    def unregister_executor(cls, name: str) -> bool:
        """Remove a previously registered custom executor.

        Args:
            name: Executor identifier to remove.

        Returns:
            bool: ``True`` if removed, ``False`` if not present.
        """
        return cls._custom_executors.pop(name.strip(), None) is not None

    @classmethod
    def _get_stage_executors(
        cls,
        overrides: Mapping[str, StageExecutorFn] | None = None,
    ) -> dict[str, StageExecutorFn]:
        merged = dict(_BUILTIN_STAGE_EXECUTORS)
        merged.update(cls._custom_executors)
        if overrides:
            merged.update(overrides)
        return merged

    @classmethod
    def load_from_file(
        cls,
        file_path: Path | str,
        *,
        executors: Mapping[str, StageExecutorFn] | None = None,
        validate: bool = True,
    ) -> ConditionalStateMachine:
        """Load and parse a YAML workflow definition from disk.

        Args:
            file_path: Path to the ``.yaml`` workflow definition file.
            executors: Optional mapping of custom stage executor callables.
            validate: Validate graph integrity and acyclicity on load.

        Returns:
            ConditionalStateMachine: Executable workflow state machine.

        Raises:
            FileNotFoundError: If ``file_path`` does not exist.
            WorkflowValidationError: If YAML syntax or workflow structure is invalid.
        """
        path = Path(file_path)
        raw_text = path.read_text(encoding="utf-8")
        return cls.load_from_yaml(raw_text, executors=executors, validate=validate)

    @classmethod
    def load_from_yaml(
        cls,
        yaml_text: str,
        *,
        executors: Mapping[str, StageExecutorFn] | None = None,
        validate: bool = True,
    ) -> ConditionalStateMachine:
        """Parse a YAML string into a :class:`ConditionalStateMachine`.

        Args:
            yaml_text: YAML workflow specification text.
            executors: Optional mapping of custom stage executor callables.
            validate: Validate graph integrity and acyclicity on load.

        Returns:
            ConditionalStateMachine: Executable workflow state machine.
        """
        try:
            definition = yaml.safe_load(yaml_text)
        except yaml.YAMLError as exc:
            raise WorkflowValidationError(f"Invalid YAML workflow syntax: {exc}") from exc
        if not isinstance(definition, Mapping):
            raise WorkflowValidationError("Workflow YAML must decode to a top-level mapping")
        return cls.parse(definition, executors=executors, validate=validate)

    @classmethod
    def parse(
        cls,
        workflow_definition: Mapping[str, Any],
        *,
        executors: Mapping[str, StageExecutorFn] | None = None,
        validate: bool = True,
    ) -> ConditionalStateMachine:
        """Compile a workflow definition mapping into a :class:`ConditionalStateMachine`.

        Args:
            workflow_definition: Parsed YAML/JSON dictionary describing stages,
                decision gates, parallel groups, and transitions.
            executors: Optional per-call stage executor mapping.
            validate: When ``True``, fail fast on missing references or DAG cycles.

        Returns:
            ConditionalStateMachine: Compiled and validated state machine.

        Raises:
            WorkflowValidationError: If required fields, executors, or conditions
                are missing or invalid.
        """
        if not isinstance(workflow_definition, Mapping):
            raise WorkflowValidationError("Workflow definition must be a mapping")

        name = str(workflow_definition.get("name", "yaml_workflow"))
        machine = ConditionalStateMachine(name=name)
        registry = cls._get_stage_executors(executors)

        stages_raw = workflow_definition.get("stages")
        if not isinstance(stages_raw, list):
            raise WorkflowValidationError("Workflow definition must contain a 'stages' list")

        cls._register_stages(machine, stages_raw, registry)
        cls._register_decision_gates(machine, workflow_definition.get("decision_gates", []))
        cls._register_parallel_groups(machine, workflow_definition.get("parallel_groups", []))
        cls._register_transitions(machine, workflow_definition.get("transitions", []))

        start_stage = workflow_definition.get("start_stage")
        if start_stage is not None:
            machine.set_start_stage(str(start_stage))

        if validate:
            machine.validate()
        return machine

    @classmethod
    def _register_stages(
        cls,
        machine: ConditionalStateMachine,
        stages_raw: list[Any],
        registry: dict[str, StageExecutorFn],
    ) -> None:
        seen: set[str] = set()
        for idx, stage_def in enumerate(stages_raw):
            if not isinstance(stage_def, Mapping):
                raise WorkflowValidationError(f"Stage at index {idx} must be a mapping")
            stage_name = stage_def.get("name")
            if not isinstance(stage_name, str) or not stage_name.strip():
                raise WorkflowValidationError(f"Stage at index {idx} is missing a valid 'name'")
            if stage_name in seen:
                raise WorkflowValidationError(f"Duplicate stage name '{stage_name}'")
            seen.add(stage_name)

            executor_name = stage_def.get("executor", stage_name)
            if not isinstance(executor_name, str) or executor_name not in registry:
                raise WorkflowValidationError(
                    f"Unknown stage executor '{executor_name}' for stage '{stage_name}'"
                )

            condition_str: str | None = None
            if "condition" in stage_def and stage_def["condition"] is not None:
                condition_str = str(stage_def["condition"])
                SafeConditionEvaluator.validate_expression(condition_str)

            retry_config = cls._parse_retry_config(stage_def.get("retry"), stage_name)
            timeout = (
                float(stage_def["timeout_seconds"])
                if stage_def.get("timeout_seconds") is not None
                else None
            )

            machine.add_stage(
                name=stage_name,
                executor=registry[executor_name],
                condition=condition_str,
                retry_config=retry_config,
                parallel=bool(stage_def.get("parallel", False)),
                parallel_group=(
                    str(stage_def["parallel_group"])
                    if stage_def.get("parallel_group") is not None
                    else None
                ),
                skip_on_failure=bool(stage_def.get("skip_on_failure", False)),
                timeout_seconds=timeout,
                metadata=dict(stage_def.get("metadata") or {}),
            )

    @staticmethod
    def _parse_retry_config(raw: Any, stage_name: str) -> RetryConfig | None:
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            raise WorkflowValidationError(
                f"Retry config for stage '{stage_name}' must be a mapping"
            )
        try:
            return RetryConfig.from_dict(dict(raw))
        except (TypeError, ValueError) as exc:
            raise WorkflowValidationError(
                f"Invalid retry config for stage '{stage_name}': {exc}"
            ) from exc

    @staticmethod
    def _register_decision_gates(machine: ConditionalStateMachine, gates_raw: Any) -> None:
        if not isinstance(gates_raw, list):
            raise WorkflowValidationError("'decision_gates' must be a list")
        for idx, gate_def in enumerate(gates_raw):
            if not isinstance(gate_def, Mapping):
                raise WorkflowValidationError(f"Decision gate at index {idx} must be a mapping")
            gate_name = gate_def.get("name")
            branches = gate_def.get("branches")
            if not isinstance(gate_name, str) or not gate_name.strip():
                raise WorkflowValidationError(f"Decision gate at index {idx} missing valid 'name'")
            if not isinstance(branches, Mapping) or not branches:
                raise WorkflowValidationError(
                    f"Decision gate '{gate_name}' must specify a non-empty 'branches' mapping"
                )
            default_stage = (
                str(gate_def["default"]) if gate_def.get("default") is not None else None
            )
            machine.add_decision_gate(
                gate_name,
                {str(k): str(v) for k, v in branches.items()},
                default_stage=default_stage,
            )

    @staticmethod
    def _register_parallel_groups(machine: ConditionalStateMachine, groups_raw: Any) -> None:
        if not isinstance(groups_raw, list):
            raise WorkflowValidationError("'parallel_groups' must be a list")
        for idx, group_def in enumerate(groups_raw):
            if not isinstance(group_def, Mapping):
                raise WorkflowValidationError(f"Parallel group at index {idx} must be a mapping")
            group_name = group_def.get("name")
            members = group_def.get("stages")
            if not isinstance(group_name, str) or not group_name.strip():
                raise WorkflowValidationError(f"Parallel group at index {idx} missing valid 'name'")
            if not isinstance(members, list) or not members:
                raise WorkflowValidationError(
                    f"Parallel group '{group_name}' must specify a non-empty 'stages' list"
                )
            sync_to = (
                str(group_def["synchronize_to"])
                if group_def.get("synchronize_to") is not None
                else None
            )
            cond = str(group_def["condition"]) if group_def.get("condition") is not None else None
            machine.add_parallel_group(
                group_name,
                [str(s) for s in members],
                synchronize_to=sync_to,
                condition=cond,
            )

    @staticmethod
    def _register_transitions(machine: ConditionalStateMachine, transitions_raw: Any) -> None:
        if not isinstance(transitions_raw, list):
            raise WorkflowValidationError("'transitions' must be a list")
        for idx, trans in enumerate(transitions_raw):
            if not isinstance(trans, Mapping):
                raise WorkflowValidationError(f"Transition at index {idx} must be a mapping")
            src = trans.get("from")
            dst = trans.get("to")
            if not isinstance(src, str) or not isinstance(dst, str):
                raise WorkflowValidationError(
                    f"Transition at index {idx} must include string 'from' and 'to' keys"
                )
            machine.set_transition(src, dst)

    @staticmethod
    def _eval_condition(condition: str, context: WorkflowContext) -> bool:
        """Evaluate ``condition`` against ``context`` using :class:`SafeConditionEvaluator`."""
        return SafeConditionEvaluator.evaluate(condition, context)


def _parse_cli_inputs(raw_pairs: list[str]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for item in raw_pairs:
        if "=" not in item:
            raise ValueError(f"Input parameter must use key=value syntax: {item!r}")
        key, raw_val = item.split("=", 1)
        try:
            parsed[key.strip()] = yaml.safe_load(raw_val)
        except yaml.YAMLError:
            parsed[key.strip()] = raw_val
    return parsed


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for validating and running YAML workflow definitions.

    Args:
        argv: Optional command-line arguments (defaults to ``sys.argv[1:]``).

    Returns:
        int: ``0`` on successful workflow completion, ``1`` on validation or
        execution failure.
    """
    parser = argparse.ArgumentParser(
        prog="python -m product_value_system.orchestrator.workflow_dsl",
        description="Validate and execute a YAML Conditional Workflow DSL file.",
    )
    parser.add_argument("workflow_file", type=Path, help="Path to the YAML workflow file.")
    parser.add_argument(
        "--input",
        dest="inputs",
        action="append",
        default=[],
        help="Workflow input entry in key=value form (repeatable).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit execution summary as formatted JSON.",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate the workflow DAG without executing stages.",
    )
    args = parser.parse_args(argv)

    try:
        input_data = _parse_cli_inputs(args.inputs)
        machine = WorkflowDSL.load_from_file(args.workflow_file)
    except Exception as exc:
        print(f"Workflow validation error: {exc}", file=sys.stderr)
        return 1

    if args.validate_only:
        print(f"VALID: {machine.name} ({len(machine.stages)} stages)")
        return 0

    result = asyncio.run(machine.execute(WorkflowContext(input_data=input_data)))
    if args.as_json:
        print(json.dumps(result.to_dict(), indent=2, default=str))
    else:
        print(f"Workflow: {machine.name} (succeeded={result.succeeded})")
        print(f"Executed ({len(result.stages_executed)}): {result.stages_executed}")
        print(f"Skipped  ({len(result.stages_skipped)}): {result.stages_skipped}")
        if result.stages_failed:
            print(f"Failed   ({len(result.stages_failed)}): {result.stages_failed}")
        print(f"Duration: {result.duration_seconds * 1000:.2f} ms")
    return 0 if result.succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["WorkflowDSL", "main"]
