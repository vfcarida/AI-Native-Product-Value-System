"""Enhanced conditional workflow state machine with branching, retries, and parallelism (W8-06).

Provides :class:`ConditionalStateMachine`, :class:`StageConfig`,
:class:`TransitionCondition`, :class:`WorkflowContext`, and :class:`WorkflowResult`
for flexible DAG-based orchestration while preserving full backward compatibility
with :class:`~product_value_system.orchestrator.state_machine.ValueStreamStateMachine`.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from product_value_system.orchestrator.decision_gate import (
    DecisionGate,
    DecisionOutcome,
    SafeConditionEvaluator,
)
from product_value_system.orchestrator.retry_strategy import (
    RetryConfig,
    RetryExhaustedError,
    RetryOutcome,
    RetryStrategy,
)

logger = logging.getLogger(__name__)

StageExecutorFn = Callable[["WorkflowContext"], Any]
ConditionSpec = Callable[["WorkflowContext"], bool] | str


class WorkflowValidationError(ValueError):
    """Raised when a workflow graph or DSL definition fails validation."""


class CycleDetectedError(WorkflowValidationError):
    """Raised when a directed cycle is detected in a workflow DAG."""

    def __init__(self, cycle: Sequence[str]) -> None:
        self.cycle = tuple(cycle)
        cycle_str = " -> ".join(self.cycle)
        super().__init__(f"Circular dependency detected in workflow DAG: {cycle_str}")


class StageExecutionError(RuntimeError):
    """Raised internally when a stage fails execution without skip fallback."""


class TransitionCondition(Enum):
    """Transition semantics governing how a stage routes to downstream stages."""

    ALWAYS = "always"
    SKIP = "skip"
    BRANCH = "branch"
    RETRY = "retry"
    PARALLEL = "parallel"


@dataclass
class WorkflowContext:
    """Immutable-update execution context carrying inputs, results, and variables.

    Carries ``input_data``, ``last_result``, ``variables``, ``stage_results``,
    and ``metadata`` across stage transitions without mutating prior snapshots.
    """

    input_data: dict[str, Any] = field(default_factory=dict)
    last_result: Any = None
    variables: dict[str, Any] = field(default_factory=dict)
    stage_results: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.input_data is None:
            self.input_data = {}
        if self.variables is None:
            self.variables = {}
        if self.stage_results is None:
            self.stage_results = {}
        if self.metadata is None:
            self.metadata = {}

    def update(self, **kwargs: Any) -> WorkflowContext:
        """Return a new :class:`WorkflowContext` with updated fields (immutable pattern).

        Args:
            **kwargs: Supported keys are ``input_data``, ``last_result``,
                ``variables`` (merged), ``stage_results`` (merged),
                ``stage_result`` (``(stage_name, value)`` tuple), and
                ``metadata`` (merged).

        Returns:
            WorkflowContext: New context instance leaving the receiver untouched.
        """
        new_inputs = copy.deepcopy(
            kwargs["input_data"] if "input_data" in kwargs else self.input_data
        )
        new_last = kwargs["last_result"] if "last_result" in kwargs else self.last_result
        new_vars = {**copy.deepcopy(self.variables), **copy.deepcopy(kwargs.get("variables", {}))}
        new_results = {
            **copy.deepcopy(self.stage_results),
            **copy.deepcopy(kwargs.get("stage_results", {})),
        }
        if "stage_result" in kwargs and kwargs["stage_result"] is not None:
            stage_name, stage_val = kwargs["stage_result"]
            new_results[str(stage_name)] = copy.deepcopy(stage_val)
        new_meta = {**copy.deepcopy(self.metadata), **copy.deepcopy(kwargs.get("metadata", {}))}
        return WorkflowContext(
            input_data=new_inputs,
            last_result=copy.deepcopy(new_last),
            variables=new_vars,
            stage_results=new_results,
            metadata=new_meta,
        )

    def get_stage_result(self, stage_name: str, default: Any = None) -> Any:
        """Look up the recorded output for ``stage_name``.

        Args:
            stage_name: Completed stage identifier.
            default: Value returned when ``stage_name`` has no recorded output.

        Returns:
            Any: Recorded stage output or ``default``.
        """
        return self.stage_results.get(stage_name, default)

    def to_dict(self) -> dict[str, Any]:
        """Serialize context data to a JSON-compatible dictionary.

        Returns:
            dict[str, Any]: Snapshot of input data, results, variables, and metadata.
        """
        return {
            "input_data": copy.deepcopy(self.input_data),
            "last_result": copy.deepcopy(self.last_result),
            "variables": copy.deepcopy(self.variables),
            "stage_results": copy.deepcopy(self.stage_results),
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_engine_context(cls, engine_ctx: Any) -> WorkflowContext:
        """Convert a W5-02 ``workflow_result.WorkflowContext`` into this context model.

        Args:
            engine_ctx: Engine context exposing ``inputs``, ``metadata``, and
                ``stage_results``.

        Returns:
            WorkflowContext: Adapted conditional workflow context.
        """
        raw_results = getattr(engine_ctx, "stage_results", {}) or {}
        mapped_results = {
            name: getattr(val, "output", val) for name, val in raw_results.items()
        }
        history = list(getattr(engine_ctx, "execution_history", []) or [])
        last_result = mapped_results.get(history[-1]) if history else None
        return cls(
            input_data=dict(getattr(engine_ctx, "inputs", {}) or {}),
            last_result=last_result,
            variables=dict(getattr(engine_ctx, "metadata", {}) or {}),
            stage_results=mapped_results,
            metadata={"workflow_id": getattr(engine_ctx, "workflow_id", "")},
        )


@dataclass
class StageConfig:
    """Declarative configuration for a single stage, decision gate, or parallel group.

    Encapsulates stage ``name``, async/sync ``executor``, optional gating
    ``condition``, ``transition_type``, ``next_stages``, ``retry_config``,
    parallel flags (``parallel``, ``parallel_group``, ``parallel_stages``),
    ``skip_on_failure``, ``timeout_seconds``, ``decision_gate``, and ``metadata``.
    """

    name: str
    executor: StageExecutorFn
    condition: ConditionSpec | None = None
    transition_type: TransitionCondition = TransitionCondition.ALWAYS
    next_stages: dict[str, str] | None = None
    retry_config: RetryConfig | None = None
    parallel: bool = False
    parallel_group: str | None = None
    parallel_stages: tuple[str, ...] = ()
    skip_on_failure: bool = False
    timeout_seconds: float | None = None
    decision_gate: DecisionGate | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def should_execute(self, context: WorkflowContext) -> bool:
        """Evaluate whether this stage should run under ``context``.

        Args:
            context: Current workflow execution context.

        Returns:
            bool: ``True`` to execute the stage, ``False`` to skip it.
        """
        if self.condition is None:
            return True
        if isinstance(self.condition, str):
            return SafeConditionEvaluator.evaluate(self.condition, context)
        try:
            return bool(self.condition(context))
        except Exception as exc:
            logger.warning(
                "workflow.stage.condition_error stage=%s error=%s; skipping stage",
                self.name,
                exc,
            )
            return False

    def evaluate_branch(self, context: WorkflowContext) -> DecisionOutcome | None:
        """Evaluate branching logic if this stage is a decision gate.

        Args:
            context: Current workflow execution context.

        Returns:
            DecisionOutcome | None: Routing outcome when branching applies, else ``None``.
        """
        if self.transition_type != TransitionCondition.BRANCH:
            return None
        gate = self.decision_gate
        if gate is None and self.next_stages:
            gate = DecisionGate.from_branches(self.name, self.next_stages)
        if gate is None:
            return None
        return gate.evaluate(context)

    def get_next_stage(self, context: WorkflowContext) -> str | None:
        """Determine the next stage name from branching rules, if configured.

        Args:
            context: Current workflow execution context.

        Returns:
            str | None: Target stage identifier or ``None``.
        """
        outcome = self.evaluate_branch(context)
        return outcome.selected_stage if outcome is not None else None


@dataclass
class WorkflowResult:
    """Outcome of a :meth:`ConditionalStateMachine.execute` run."""

    context: WorkflowContext
    execution_trace: list[dict[str, Any]]
    duration_seconds: float = 0.0
    succeeded: bool = True
    error: str | None = None

    @property
    def stages_executed(self) -> list[str]:
        """Names of stages that completed execution successfully.

        Returns:
            list[str]: Executed stage names in execution order.
        """
        return [
            str(item["stage"])
            for item in self.execution_trace
            if item.get("status") == "completed"
        ]

    @property
    def stages_skipped(self) -> list[str]:
        """Names of stages skipped due to conditions or skip-on-failure rules.

        Returns:
            list[str]: Skipped stage names in encounter order.
        """
        return [
            str(item["stage"])
            for item in self.execution_trace
            if item.get("status") == "skipped"
        ]

    @property
    def stages_failed(self) -> list[str]:
        """Names of stages that failed execution.

        Returns:
            list[str]: Failed stage names in encounter order.
        """
        return [
            str(item["stage"])
            for item in self.execution_trace
            if item.get("status") == "failed"
        ]

    @property
    def branch_decisions(self) -> list[dict[str, Any]]:
        """Decision-gate routing records captured during execution.

        Returns:
            list[dict[str, Any]]: Trace entries with ``status == "routed"``.
        """
        return [item for item in self.execution_trace if item.get("status") == "routed"]

    def to_dict(self) -> dict[str, Any]:
        """Serialize workflow result and trace into a JSON-compatible dictionary.

        Returns:
            dict[str, Any]: Structured execution summary.
        """
        return {
            "succeeded": self.succeeded,
            "error": self.error,
            "duration_seconds": round(self.duration_seconds, 6),
            "stages_executed": self.stages_executed,
            "stages_skipped": self.stages_skipped,
            "stages_failed": self.stages_failed,
            "branch_decisions": self.branch_decisions,
            "execution_trace": list(self.execution_trace),
            "context": self.context.to_dict(),
        }


async def _noop_executor(context: WorkflowContext) -> Any:
    return context.last_result


async def _invoke_stage_callable(
    executor: StageExecutorFn,
    context: WorkflowContext,
    *,
    timeout_seconds: float | None = None,
) -> Any:
    raw = executor(context)
    if inspect.isawaitable(raw):
        if timeout_seconds is not None:
            return await asyncio.wait_for(raw, timeout=timeout_seconds)
        return await raw
    return raw


class ConditionalStateMachine:
    """DAG-based state machine with conditional skipping, decision gates, retries, and parallelism.

    Example:
        >>> machine = ConditionalStateMachine()
        >>> machine.add_stage("discovery", discovery_executor)
        >>> machine.add_stage("experiment", experiment_executor,
        ...                   condition=lambda ctx: ctx.last_result["score"] > 0.5)
        >>> result = await machine.execute(WorkflowContext(input_data={"id": "p-1"}))
    """

    def __init__(
        self,
        name: str = "conditional_workflow",
        *,
        max_steps: int = 1000,
    ) -> None:
        self.name = name
        self.max_steps = max(1, int(max_steps))
        self.stages: dict[str, StageConfig] = {}
        self.start_stage: str | None = None
        self.execution_graph: dict[str, list[str]] = {}
        self._branch_targets: set[str] = set()
        self._parallel_member_stages: set[str] = set()

    def add_stage(
        self,
        name: str,
        executor: StageExecutorFn,
        condition: ConditionSpec | None = None,
        retry_config: RetryConfig | None = None,
        parallel: bool = False,
        *,
        parallel_group: str | None = None,
        skip_on_failure: bool = False,
        timeout_seconds: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ConditionalStateMachine:
        """Register a workflow stage with optional condition, retry, and parallel flags.

        Args:
            name: Unique stage identifier.
            executor: Async or sync callable receiving :class:`WorkflowContext`.
            condition: Optional callable or safe expression string gating execution.
            retry_config: Optional :class:`RetryConfig` for exponential-backoff retries.
            parallel: When ``True``, allows concurrent execution with adjacent parallel stages.
            parallel_group: Optional parallel group label.
            skip_on_failure: When ``True``, failures skip the stage instead of aborting.
            timeout_seconds: Optional per-attempt timeout in seconds.
            metadata: Optional metadata dictionary stored with the stage.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.
        """
        if not name or not name.strip():
            raise WorkflowValidationError("Stage name must be a non-empty string")
        if not callable(executor):
            raise WorkflowValidationError(f"Executor for stage '{name}' must be callable")
        if isinstance(condition, str):
            SafeConditionEvaluator.validate_expression(condition)

        transition_type = (
            TransitionCondition.SKIP if condition is not None else TransitionCondition.ALWAYS
        )
        if retry_config is not None and condition is None:
            transition_type = TransitionCondition.RETRY

        self.stages[name] = StageConfig(
            name=name,
            executor=executor,
            condition=condition,
            transition_type=transition_type,
            retry_config=retry_config,
            parallel=parallel,
            parallel_group=parallel_group,
            skip_on_failure=skip_on_failure,
            timeout_seconds=timeout_seconds,
            metadata=dict(metadata or {}),
        )
        if self.start_stage is None:
            self.start_stage = name
        return self

    def remove_stage(self, name: str) -> bool:
        """Dynamically remove a stage and any transitions referencing it.

        Args:
            name: Stage identifier to remove.

        Returns:
            bool: ``True`` if the stage existed and was removed, else ``False``.
        """
        if name not in self.stages:
            return False
        del self.stages[name]
        self.execution_graph.pop(name, None)
        for src, targets in list(self.execution_graph.items()):
            self.execution_graph[src] = [t for t in targets if t != name]
            if not self.execution_graph[src]:
                del self.execution_graph[src]
        self._branch_targets.discard(name)
        self._parallel_member_stages.discard(name)
        if self.start_stage == name:
            self.start_stage = next(iter(self.stages), None)
        return True

    def replace_stage(
        self,
        name: str,
        executor: StageExecutorFn,
        *,
        condition: ConditionSpec | None = None,
        retry_config: RetryConfig | None = None,
        skip_on_failure: bool | None = None,
    ) -> ConditionalStateMachine:
        """Replace an existing stage's executor and optional policies in place.

        Args:
            name: Existing stage identifier.
            executor: Replacement async or sync callable.
            condition: Optional replacement condition (keeps existing if omitted).
            retry_config: Optional replacement retry config (keeps existing if omitted).
            skip_on_failure: Optional replacement skip-on-failure flag.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.

        Raises:
            WorkflowValidationError: If ``name`` is not registered or ``executor`` is invalid.
        """
        if name not in self.stages:
            raise WorkflowValidationError(f"Cannot replace unknown stage '{name}'")
        if not callable(executor):
            raise WorkflowValidationError(f"Replacement executor for '{name}' must be callable")
        existing = self.stages[name]
        if isinstance(condition, str):
            SafeConditionEvaluator.validate_expression(condition)
        existing.executor = executor
        if condition is not None:
            existing.condition = condition
        if retry_config is not None:
            existing.retry_config = retry_config
        if skip_on_failure is not None:
            existing.skip_on_failure = skip_on_failure
        return self

    def add_decision_gate(
        self,
        name: str,
        branches: Mapping[str, str] | DecisionGate,
        *,
        default_stage: str | None = None,
    ) -> ConditionalStateMachine:
        """Add an N-way decision gate routing execution based on context conditions.

        Args:
            name: Unique decision gate identifier.
            branches: Mapping of ``{condition_expr: target_stage}`` (with optional
                ``"default"`` key) or a pre-built :class:`DecisionGate`.
            default_stage: Optional explicit fallback stage when no rule matches.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.
        """
        if isinstance(branches, DecisionGate):
            gate = branches
            next_stages_map = {
                rule.describe(): rule.target_stage for rule in gate.rules
            }
            if gate.default_stage is not None:
                next_stages_map["default"] = gate.default_stage
        else:
            gate = DecisionGate.from_branches(name, branches, default_stage=default_stage)
            next_stages_map = dict(branches)
            if default_stage is not None:
                next_stages_map["default"] = default_stage

        self.stages[name] = StageConfig(
            name=name,
            executor=_noop_executor,
            transition_type=TransitionCondition.BRANCH,
            next_stages=next_stages_map,
            decision_gate=gate,
        )
        self._branch_targets.update(gate.target_stages())
        if self.start_stage is None:
            self.start_stage = name
        return self

    def add_parallel_group(
        self,
        name: str,
        stage_names: Sequence[str],
        *,
        synchronize_to: str | None = None,
        condition: ConditionSpec | None = None,
    ) -> ConditionalStateMachine:
        """Register an explicit parallel fork/join node synchronizing member stages.

        Args:
            name: Unique parallel-group stage identifier.
            stage_names: Names of independent stages to run concurrently.
            synchronize_to: Optional downstream stage executed after all branches finish.
            condition: Optional condition gating the entire parallel group.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.
        """
        if not stage_names:
            raise WorkflowValidationError(
                f"Parallel group '{name}' must contain at least one stage"
            )
        if isinstance(condition, str):
            SafeConditionEvaluator.validate_expression(condition)
        members = tuple(stage_names)
        self.stages[name] = StageConfig(
            name=name,
            executor=_noop_executor,
            condition=condition,
            transition_type=TransitionCondition.PARALLEL,
            parallel=True,
            parallel_stages=members,
        )
        self._parallel_member_stages.update(members)
        if synchronize_to is not None:
            self.set_transition(name, synchronize_to)
        if self.start_stage is None:
            self.start_stage = name
        return self

    def set_start_stage(self, name: str) -> ConditionalStateMachine:
        """Explicitly designate the entry stage of the workflow.

        Args:
            name: Registered stage identifier.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.
        """
        if name not in self.stages:
            raise WorkflowValidationError(f"Unknown start stage '{name}'")
        self.start_stage = name
        return self

    def set_transition(self, from_stage: str, to_stage: str) -> ConditionalStateMachine:
        """Define an explicit directed transition from ``from_stage`` to ``to_stage``.

        Args:
            from_stage: Source stage identifier.
            to_stage: Destination stage identifier.

        Returns:
            ConditionalStateMachine: ``self`` for fluent chaining.
        """
        targets = self.execution_graph.setdefault(from_stage, [])
        if to_stage not in targets:
            targets.append(to_stage)
        return self

    def remove_transition(self, from_stage: str, to_stage: str) -> bool:
        """Remove a previously defined explicit transition.

        Args:
            from_stage: Source stage identifier.
            to_stage: Destination stage identifier.

        Returns:
            bool: ``True`` if the transition existed and was removed.
        """
        targets = self.execution_graph.get(from_stage)
        if not targets or to_stage not in targets:
            return False
        targets.remove(to_stage)
        if not targets:
            del self.execution_graph[from_stage]
        return True

    def validate(self) -> None:
        """Validate graph references and verify the workflow is a cycle-free DAG.

        Raises:
            WorkflowValidationError: If transitions, decision gates, or parallel
                groups reference unknown stages.
            CycleDetectedError: If any cycle exists in the workflow graph.
        """
        if not self.stages:
            return
        if self.start_stage is not None and self.start_stage not in self.stages:
            raise WorkflowValidationError(f"Start stage '{self.start_stage}' is not registered")

        adjacency = self._build_validation_adjacency()
        self._assert_acyclic(adjacency)

    def _build_validation_adjacency(self) -> dict[str, list[str]]:
        adjacency: dict[str, list[str]] = {name: [] for name in self.stages}
        self._add_explicit_edges(adjacency)
        self._add_stage_structural_edges(adjacency)
        return adjacency

    def _add_explicit_edges(self, adjacency: dict[str, list[str]]) -> None:
        for src, targets in self.execution_graph.items():
            if src not in self.stages:
                raise WorkflowValidationError(f"Transition source '{src}' is not registered")
            for dst in targets:
                if dst not in self.stages:
                    raise WorkflowValidationError(
                        f"Transition target '{dst}' (from '{src}') is not registered"
                    )
                adjacency[src].append(dst)

    def _add_stage_structural_edges(self, adjacency: dict[str, list[str]]) -> None:
        for name, cfg in self.stages.items():
            if cfg.transition_type == TransitionCondition.BRANCH and cfg.decision_gate is not None:
                self._validate_gate_targets(name, cfg.decision_gate, adjacency)
            if cfg.transition_type == TransitionCondition.PARALLEL:
                self._validate_parallel_members(name, cfg.parallel_stages)

    def _validate_gate_targets(
        self,
        gate_name: str,
        gate: DecisionGate,
        adjacency: dict[str, list[str]],
    ) -> None:
        for dst in gate.target_stages():
            if dst not in self.stages:
                raise WorkflowValidationError(
                    f"Decision gate '{gate_name}' references unknown target stage '{dst}'"
                )
            if dst not in adjacency[gate_name]:
                adjacency[gate_name].append(dst)

    def _validate_parallel_members(self, group_name: str, members: Sequence[str]) -> None:
        for member in members:
            if member not in self.stages:
                raise WorkflowValidationError(
                    f"Parallel group '{group_name}' references unknown stage '{member}'"
                )

    def _assert_acyclic(self, adjacency: dict[str, list[str]]) -> None:
        white, gray, black = 0, 1, 2
        color: dict[str, int] = {node: white for node in adjacency}
        path: list[str] = []

        def _dfs(node: str) -> None:
            color[node] = gray
            path.append(node)
            for neighbor in adjacency.get(node, ()):
                state = color.get(neighbor, white)
                if state == gray:
                    cycle_start = path.index(neighbor)
                    raise CycleDetectedError([*path[cycle_start:], neighbor])
                if state == white:
                    _dfs(neighbor)
            path.pop()
            color[node] = black

        for node in adjacency:
            if color[node] == white:
                _dfs(node)

    async def execute(
        self,
        context: WorkflowContext | None = None,
        *,
        validate: bool = True,
    ) -> WorkflowResult:
        """Execute the workflow DAG starting from :attr:`start_stage`.

        Args:
            context: Initial workflow context (empty context created if omitted).
            validate: Validate references and DAG acyclicity before execution.

        Returns:
            WorkflowResult: Final context, status, duration, and structured trace.
        """
        started = time.perf_counter()
        ctx = context if context is not None else WorkflowContext()
        execution_trace: list[dict[str, Any]] = []

        if validate:
            self.validate()
        if not self.stages or self.start_stage is None:
            return WorkflowResult(
                context=ctx,
                execution_trace=execution_trace,
                duration_seconds=time.perf_counter() - started,
                succeeded=True,
            )

        current_stage: str | None = self.start_stage
        steps = 0
        succeeded = True
        workflow_error: str | None = None

        while current_stage is not None:
            steps += 1
            if steps > self.max_steps:
                succeeded = False
                workflow_error = f"Exceeded maximum workflow step limit ({self.max_steps})"
                execution_trace.append(
                    {"stage": current_stage, "status": "failed", "error": workflow_error}
                )
                break

            stage_config = self.stages.get(current_stage)
            if stage_config is None:
                break

            if stage_config.transition_type == TransitionCondition.BRANCH:
                current_stage = self._handle_decision_gate(stage_config, ctx, execution_trace)
                continue

            if stage_config.transition_type == TransitionCondition.PARALLEL:
                ctx, ok, err = await self._execute_parallel_group_node(
                    stage_config, ctx, execution_trace
                )
                if not ok:
                    succeeded = False
                    workflow_error = err
                    break
                current_stage = self._get_next_stage(current_stage, ctx, stage_config)
                continue

            batch = self._collect_consecutive_parallel_batch(current_stage)
            if len(batch) > 1:
                ctx, ok, err = await self._execute_parallel_batch(batch, ctx, execution_trace)
                if not ok:
                    succeeded = False
                    workflow_error = err
                    break
                last_cfg = batch[-1]
                current_stage = self._get_next_stage(last_cfg.name, ctx, last_cfg)
                continue

            ctx, ok, err = await self._execute_single_stage(stage_config, ctx, execution_trace)
            if not ok:
                succeeded = False
                workflow_error = err
                break
            current_stage = self._get_next_stage(current_stage, ctx, stage_config)

        return WorkflowResult(
            context=ctx,
            execution_trace=execution_trace,
            duration_seconds=time.perf_counter() - started,
            succeeded=succeeded,
            error=workflow_error,
        )

    def _handle_decision_gate(
        self,
        stage_config: StageConfig,
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
    ) -> str | None:
        outcome = stage_config.evaluate_branch(context)
        selected = outcome.selected_stage if outcome is not None else None
        execution_trace.append(
            {
                "stage": stage_config.name,
                "status": "routed",
                "selected_stage": selected,
                "decision": outcome.to_dict() if outcome is not None else None,
            }
        )
        return selected

    async def _execute_single_stage(
        self,
        stage_config: StageConfig,
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
    ) -> tuple[WorkflowContext, bool, str | None]:
        if not stage_config.should_execute(context):
            execution_trace.append(
                {
                    "stage": stage_config.name,
                    "status": "skipped",
                    "reason": "condition_not_met",
                }
            )
            return context, True, None

        stage_start = time.perf_counter()
        try:
            retry_meta: dict[str, Any] | None = None
            if stage_config.retry_config is not None:
                outcome = await self._execute_with_retry(stage_config, context)
                result = outcome.result
                retry_meta = outcome.to_metadata()
            else:
                result = await _invoke_stage_callable(
                    stage_config.executor,
                    context,
                    timeout_seconds=stage_config.timeout_seconds,
                )

            updated_ctx = context.update(
                last_result=result,
                stage_result=(stage_config.name, result),
            )
            entry: dict[str, Any] = {
                "stage": stage_config.name,
                "status": "completed",
                "result": result,
                "duration_seconds": round(time.perf_counter() - stage_start, 6),
            }
            if retry_meta is not None:
                entry["retry"] = retry_meta
            execution_trace.append(entry)
            return updated_ctx, True, None
        except RetryExhaustedError as exc:
            return self._handle_stage_failure(
                stage_config,
                context,
                execution_trace,
                error=str(exc.last_exception),
                duration_seconds=time.perf_counter() - stage_start,
                retry_meta={
                    "attempts": len(exc.history),
                    "retries_performed": max(0, len(exc.history) - 1),
                    "total_backoff_seconds": round(exc.total_backoff_seconds, 6),
                    "attempt_history": [r.to_dict() for r in exc.history],
                },
            )
        except Exception as exc:
            return self._handle_stage_failure(
                stage_config,
                context,
                execution_trace,
                error=str(exc),
                duration_seconds=time.perf_counter() - stage_start,
            )

    def _handle_stage_failure(
        self,
        stage_config: StageConfig,
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
        *,
        error: str,
        duration_seconds: float,
        retry_meta: dict[str, Any] | None = None,
    ) -> tuple[WorkflowContext, bool, str | None]:
        should_skip = stage_config.skip_on_failure or bool(
            stage_config.retry_config and stage_config.retry_config.skip_on_exhaustion
        )
        entry: dict[str, Any] = {
            "stage": stage_config.name,
            "status": "skipped" if should_skip else "failed",
            "error": error,
            "duration_seconds": round(duration_seconds, 6),
        }
        if should_skip:
            entry["reason"] = "failed_and_skipped"
        if retry_meta is not None:
            entry["retry"] = retry_meta
        execution_trace.append(entry)
        if should_skip:
            return context, True, None
        return context, False, error

    async def _execute_with_retry(
        self,
        stage_config: StageConfig,
        context: WorkflowContext,
    ) -> RetryOutcome:
        strategy = RetryStrategy(stage_config.retry_config)

        async def _attempt() -> Any:
            return await _invoke_stage_callable(
                stage_config.executor,
                context,
                timeout_seconds=stage_config.timeout_seconds,
            )

        return await strategy.execute_with_retry(_attempt, stage_name=stage_config.name)

    def _collect_consecutive_parallel_batch(self, start_name: str) -> list[StageConfig]:
        first = self.stages.get(start_name)
        if first is None or not first.parallel:
            return []
        if start_name in self.execution_graph:
            return [first]
        stage_names = list(self.stages.keys())
        idx = stage_names.index(start_name)
        batch = [first]
        for next_name in stage_names[idx + 1 :]:
            candidate = self.stages[next_name]
            if (
                not candidate.parallel
                or candidate.transition_type != TransitionCondition.ALWAYS
                and candidate.transition_type != TransitionCondition.SKIP
                and candidate.transition_type != TransitionCondition.RETRY
            ):
                break
            if (
                first.parallel_group is not None
                and candidate.parallel_group != first.parallel_group
            ):
                break
            batch.append(candidate)
            if next_name in self.execution_graph:
                break
        return batch

    async def _execute_parallel_group_node(
        self,
        group_config: StageConfig,
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
    ) -> tuple[WorkflowContext, bool, str | None]:
        if not group_config.should_execute(context):
            execution_trace.append(
                {
                    "stage": group_config.name,
                    "status": "skipped",
                    "reason": "condition_not_met",
                }
            )
            return context, True, None

        members = [
            self.stages[name] for name in group_config.parallel_stages if name in self.stages
        ]
        return await self._execute_parallel_batch(
            members,
            context,
            execution_trace,
            group_name=group_config.name,
        )

    def _filter_eligible_parallel_stages(
        self,
        batch: list[StageConfig],
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
        *,
        group_name: str | None,
    ) -> list[StageConfig]:
        eligible: list[StageConfig] = []
        for cfg in batch:
            if cfg.should_execute(context):
                eligible.append(cfg)
            else:
                execution_trace.append(
                    {
                        "stage": cfg.name,
                        "status": "skipped",
                        "reason": "condition_not_met",
                        "parallel_group": group_name or cfg.parallel_group,
                    }
                )
        return eligible

    def _record_parallel_outcomes(
        self,
        eligible: list[StageConfig],
        raw_results: list[Any],
        execution_trace: list[dict[str, Any]],
        *,
        group_name: str | None,
    ) -> tuple[dict[str, Any], str | None]:
        merged_results: dict[str, Any] = {}
        first_error: str | None = None
        for cfg, outcome in zip(eligible, raw_results, strict=True):
            if isinstance(outcome, BaseException):
                err_msg = str(outcome)
                should_skip = cfg.skip_on_failure or bool(
                    cfg.retry_config and cfg.retry_config.skip_on_exhaustion
                )
                execution_trace.append(
                    {
                        "stage": cfg.name,
                        "status": "skipped" if should_skip else "failed",
                        "error": err_msg,
                        "parallel_group": group_name or cfg.parallel_group,
                    }
                )
                if not should_skip and first_error is None:
                    first_error = err_msg
            else:
                merged_results[cfg.name] = outcome
                execution_trace.append(
                    {
                        "stage": cfg.name,
                        "status": "completed",
                        "result": outcome,
                        "parallel_group": group_name or cfg.parallel_group,
                    }
                )
        return merged_results, first_error

    async def _execute_parallel_batch(
        self,
        batch: list[StageConfig],
        context: WorkflowContext,
        execution_trace: list[dict[str, Any]],
        *,
        group_name: str | None = None,
    ) -> tuple[WorkflowContext, bool, str | None]:
        from product_value_system.orchestrator.parallel_executor import execute_stage_configs

        eligible = self._filter_eligible_parallel_stages(
            batch, context, execution_trace, group_name=group_name
        )
        if not eligible:
            return context, True, None

        started = time.perf_counter()
        raw_results = await execute_stage_configs(eligible, context)
        merged_results, first_error = self._record_parallel_outcomes(
            eligible, raw_results, execution_trace, group_name=group_name
        )
        updated_ctx = context.update(
            last_result=merged_results if merged_results else context.last_result,
            stage_results=merged_results,
        )
        execution_trace.append(
            {
                "stage": group_name or f"parallel_sync:{','.join(c.name for c in eligible)}",
                "status": "synchronized",
                "parallel_stages": [c.name for c in eligible],
                "duration_seconds": round(time.perf_counter() - started, 6),
            }
        )
        return updated_ctx, first_error is None, first_error

    def _get_next_stage(
        self,
        current_stage: str,
        context: WorkflowContext,
        stage_config: StageConfig,
    ) -> str | None:
        next_from_branch = stage_config.get_next_stage(context)
        if next_from_branch is not None:
            return next_from_branch

        explicit_targets = self.execution_graph.get(current_stage)
        if explicit_targets:
            return explicit_targets[0]

        # Do not fall through sequentially out of a decision-gate branch target.
        if current_stage in self._branch_targets:
            return None

        stage_names = list(self.stages.keys())
        if current_stage not in stage_names:
            return None

        incoming_targets = {
            dst for targets in self.execution_graph.values() for dst in targets
        }
        blocked = (
            self._parallel_member_stages
            | self._branch_targets
            | incoming_targets
        )
        if self.start_stage is not None:
            blocked = blocked | {self.start_stage}

        current_idx = stage_names.index(current_stage)
        for candidate in stage_names[current_idx + 1 :]:
            if candidate in blocked:
                continue
            return candidate
        return None

    def to_mermaid(self) -> str:
        """Render the workflow DAG as a Mermaid flowchart diagram for documentation/debugging.

        Returns:
            str: Mermaid ``flowchart LR`` representation of registered stages and edges.
        """
        lines = ["flowchart LR"]
        for name, cfg in self.stages.items():
            if cfg.transition_type == TransitionCondition.BRANCH:
                lines.append(f'    {name}{{"{name}"}}')
            else:
                lines.append(f'    {name}["{name}"]')
        for src, targets in self.execution_graph.items():
            for dst in targets:
                lines.append(f"    {src} --> {dst}")
        for name, cfg in self.stages.items():
            if cfg.decision_gate is not None:
                for rule in cfg.decision_gate.rules:
                    lines.append(f'    {name} -->|"{rule.describe()}"| {rule.target_stage}')
                if cfg.decision_gate.default_stage:
                    lines.append(f'    {name} -->|"default"| {cfg.decision_gate.default_stage}')
        return "\n".join(lines)

    def to_workflow_stages(self) -> list[Any]:
        """Compile this state machine into layered :class:`WorkflowEngine` ``Stage`` objects.

        Preserves DAG edges, conditional guards (mapped to ``SkipPolicy``), and
        retry configurations (mapped to ``RetryPolicy``) so declarative state
        machines execute on the unified ``WorkflowEngine`` + ``SagaCoordinator`` spine.
        """
        from product_value_system.orchestrator.retry_policy import (
            RetryPolicy,
            SkipConditionType,
            SkipPolicy,
        )
        from product_value_system.orchestrator.stage import Stage

        deps_by_stage: dict[str, list[str]] = {name: [] for name in self.stages}
        for src, targets in self.execution_graph.items():
            for dst in targets:
                if dst in deps_by_stage and src not in deps_by_stage[dst]:
                    deps_by_stage[dst].append(src)

        compiled: list[Stage] = []
        for name, cfg in self.stages.items():
            skip_policy: SkipPolicy | None = None
            if cfg.condition is not None:
                cond = cfg.condition

                def _skip_when_false(ctx: Any, _c: ConditionSpec = cond) -> bool:
                    csm_ctx = WorkflowContext.from_engine_context(ctx)
                    if isinstance(_c, str):
                        return not SafeConditionEvaluator.evaluate(_c, csm_ctx)
                    return not bool(_c(csm_ctx))

                skip_policy = SkipPolicy(
                    skip_predicate=_skip_when_false,
                    skip_reason=f"ConditionalStateMachine guard false for '{name}'",
                    condition_type=SkipConditionType.CUSTOM,
                )

            retry_policy: RetryPolicy | None = None
            if cfg.retry_config is not None:
                retry_policy = RetryPolicy(
                    max_attempts=max(1, cfg.retry_config.max_attempts),
                    base_delay_seconds=cfg.retry_config.initial_backoff_seconds,
                    max_delay_seconds=cfg.retry_config.max_backoff_seconds,
                    jitter=cfg.retry_config.jitter,
                )

            exec_fn = cfg.executor

            async def _wrapped_executor(
                engine_ctx: Any, _fn: StageExecutorFn = exec_fn
            ) -> Any:
                csm_ctx = WorkflowContext.from_engine_context(engine_ctx)
                res = _fn(csm_ctx)
                if inspect.isawaitable(res):
                    res = await res
                return res

            compiled.append(
                Stage(
                    name=name,
                    executor=_wrapped_executor,
                    depends_on=deps_by_stage[name],
                    skip_policy=skip_policy,
                    retry_policy=retry_policy,
                    metadata=dict(cfg.metadata),
                    description=f"Compiled from ConditionalStateMachine stage '{name}'",
                )
            )
        return compiled


ConditionalWorkflowContext = WorkflowContext
ConditionalWorkflowResult = WorkflowResult

__all__ = [
    "ConditionSpec",
    "ConditionalStateMachine",
    "ConditionalWorkflowContext",
    "ConditionalWorkflowResult",
    "CycleDetectedError",
    "RetryConfig",
    "StageConfig",
    "StageExecutionError",
    "StageExecutorFn",
    "TransitionCondition",
    "WorkflowContext",
    "WorkflowResult",
    "WorkflowValidationError",
]
