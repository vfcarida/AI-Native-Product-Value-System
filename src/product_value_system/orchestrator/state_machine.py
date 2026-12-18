"""State machine for value stream runs with optional conditional transitions (W8-06).

Preserves 100% backward compatibility with the linear 10-stage
:class:`ValueStreamStateMachine` while offering opt-in conditional stage
skipping, decision gates, dynamic stage additions/removals, and conversion to
:class:`~product_value_system.orchestrator.conditional_state_machine.ConditionalStateMachine`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from product_value_system.orchestrator.conditional_state_machine import (
    ConditionalStateMachine,
    ConditionSpec,
    StageExecutorFn,
)
from product_value_system.orchestrator.decision_gate import DecisionGate, SafeConditionEvaluator
from product_value_system.orchestrator.retry_strategy import RetryConfig


class RunStatus(Enum):
    """Value stream run status."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(Enum):
    """Stage status."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class StageResult:
    """Result of a stage execution."""

    stage_name: str
    status: StageStatus
    started_at: datetime
    completed_at: datetime | None = None
    artifact_path: str | None = None
    agent_name: str | None = None
    cost_usd: float = 0.0
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValueStreamRun:
    """A single value stream run."""

    id: str = field(default_factory=lambda: str(uuid4()))
    problem_id: str = ""
    status: RunStatus = RunStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None

    # Stages
    stages: dict[str, StageResult] = field(default_factory=dict)
    current_stage: str | None = None

    # Costs
    total_cost_usd: float = 0.0

    # Outcome
    outcome_achieved: bool | None = None

    # Artifacts
    artifact_dir: str | None = None

    def add_stage_result(self, result: StageResult) -> None:
        """Add or replace stage result without double-counting retried stage costs."""
        previous = self.stages.get(result.stage_name)
        if previous is not None:
            self.total_cost_usd = max(0.0, self.total_cost_usd - previous.cost_usd)
        self.stages[result.stage_name] = result
        self.total_cost_usd += result.cost_usd

    def get_stage(self, name: str) -> StageResult | None:
        """Get stage result by name."""
        return self.stages.get(name)


class ValueStreamStateMachine:
    """State machine for value stream progression.

    By default, progresses linearly through :attr:`STAGE_ORDER`. Callers may
    opt into conditional stage skipping (:meth:`set_stage_condition`), decision
    gates (:meth:`add_decision_gate`), dynamic stage mutations
    (:meth:`add_stage`, :meth:`remove_stage`), or bridge to
    :class:`ConditionalStateMachine` via :meth:`to_conditional_state_machine`.
    """

    STAGE_ORDER = [
        "problem_analysis",
        "outcome_hypothesis",
        "discovery",
        "decision_gate",
        "specification",
        "review_architecture",
        "review_security",
        "build",
        "quality_gate",
        "release_decision",
    ]

    def __init__(
        self,
        run: ValueStreamRun,
        *,
        stage_order: Sequence[str] | None = None,
        stage_conditions: Mapping[str, ConditionSpec] | None = None,
        decision_gates: Mapping[str, DecisionGate | Mapping[str, str]] | None = None,
    ) -> None:
        self.run = run
        self.stages: list[str] = (
            list(stage_order) if stage_order is not None else list(self.STAGE_ORDER)
        )
        self.stage_conditions: dict[str, ConditionSpec] = dict(stage_conditions or {})
        self.decision_gates: dict[str, DecisionGate] = {}
        self.skipped_stages: list[str] = []
        for gate_name, spec in (decision_gates or {}).items():
            self.add_decision_gate(gate_name, spec)

    def add_stage(self, stage_name: str, *, after: str | None = None) -> None:
        """Dynamically insert a stage into this state machine's stage order.

        Args:
            stage_name: Unique stage identifier to insert.
            after: Optional existing stage name after which to insert. Appends
                to the end when omitted.
        """
        if stage_name in self.stages:
            return
        if after is not None and after in self.stages:
            idx = self.stages.index(after) + 1
            self.stages.insert(idx, stage_name)
        else:
            self.stages.append(stage_name)

    def remove_stage(self, stage_name: str) -> bool:
        """Dynamically remove a stage from the execution order.

        Args:
            stage_name: Stage identifier to remove.

        Returns:
            bool: ``True`` if the stage was present and removed.
        """
        if stage_name not in self.stages:
            return False
        self.stages.remove(stage_name)
        self.stage_conditions.pop(stage_name, None)
        self.decision_gates.pop(stage_name, None)
        return True

    def set_stage_condition(self, stage_name: str, condition: ConditionSpec) -> None:
        """Attach a conditional execution guard to ``stage_name``.

        Args:
            stage_name: Stage identifier whose execution is gated.
            condition: Safe expression string or callable predicate. When it
                evaluates to ``False``, :meth:`get_next_stage` skips the stage.
        """
        if isinstance(condition, str):
            SafeConditionEvaluator.validate_expression(condition)
        self.stage_conditions[stage_name] = condition

    def add_decision_gate(
        self,
        after_stage: str,
        branches: DecisionGate | Mapping[str, str],
        *,
        default_stage: str | None = None,
    ) -> None:
        """Attach a decision gate evaluated after ``after_stage`` completes.

        Args:
            after_stage: Stage identifier after which branching occurs.
            branches: :class:`DecisionGate` or ``{condition: target_stage}`` map.
            default_stage: Optional explicit fallback target stage.
        """
        gate = (
            branches
            if isinstance(branches, DecisionGate)
            else DecisionGate.from_branches(
                f"{after_stage}_gate",
                branches,
                default_stage=default_stage,
            )
        )
        self.decision_gates[after_stage] = gate

    def _should_execute_stage(self, stage_name: str, context: Any) -> bool:
        condition = self.stage_conditions.get(stage_name)
        if condition is None:
            return True
        if isinstance(condition, str):
            return SafeConditionEvaluator.evaluate(condition, context)
        try:
            return bool(condition(context))
        except Exception:
            return False

    def get_next_stage(self, context: Any | None = None) -> str | None:
        """Determine the next stage to execute, honoring opt-in gates and skip conditions.

        When called with no arguments (``context=None``) and no configured
        conditions/gates, behavior is identical to the linear progression over
        :attr:`STAGE_ORDER`.

        Args:
            context: Optional evaluation context used for decision gates and
                conditional stage skipping.

        Returns:
            str | None: Next stage identifier, or ``None`` when the workflow ends.
        """
        if not self.stages:
            return None

        if self.run.current_stage and self.run.current_stage in self.decision_gates:
            gate = self.decision_gates[self.run.current_stage]
            selected = gate.evaluate(context).selected_stage
            if selected is not None:
                return selected

        if not self.run.current_stage:
            start_idx = 0
        else:
            try:
                start_idx = self.stages.index(self.run.current_stage) + 1
            except ValueError:
                return None

        for candidate in self.stages[start_idx:]:
            if context is not None and not self._should_execute_stage(candidate, context):
                if candidate not in self.skipped_stages:
                    self.skipped_stages.append(candidate)
                continue
            return candidate

        return None

    def can_advance(self, stage_name: str) -> bool:
        """Check if we can advance from this stage."""
        stage = self.run.get_stage(stage_name)
        if not stage:
            return False

        return stage.status in (StageStatus.COMPLETED, StageStatus.SKIPPED)

    def is_complete(self) -> bool:
        """Check if run is complete."""
        if not self.stages:
            return True
        last_name = self.stages[-1]
        last_stage = self.run.get_stage(last_name)
        return (
            self.run.current_stage == last_name
            and last_stage is not None
            and last_stage.status in (StageStatus.COMPLETED, StageStatus.SKIPPED)
        )

    def to_conditional_state_machine(
        self,
        executors: Mapping[str, StageExecutorFn],
        *,
        retry_configs: Mapping[str, RetryConfig] | None = None,
    ) -> ConditionalStateMachine:
        """Convert this value stream state machine into an async :class:`ConditionalStateMachine`.

        Args:
            executors: Mapping of stage names to async/sync stage executors.
            retry_configs: Optional per-stage :class:`RetryConfig` overrides.

        Returns:
            ConditionalStateMachine: Executable conditional workflow machine.
        """
        machine = ConditionalStateMachine(name=f"value_stream:{self.run.problem_id or self.run.id}")
        retries = dict(retry_configs or {})
        for idx, stage_name in enumerate(self.stages):
            executor = executors[stage_name]
            machine.add_stage(
                stage_name,
                executor,
                condition=self.stage_conditions.get(stage_name),
                retry_config=retries.get(stage_name),
            )
            if stage_name in self.decision_gates:
                gate = self.decision_gates[stage_name]
                gate_id = f"{stage_name}__gate"
                machine.add_decision_gate(gate_id, gate)
                machine.set_transition(stage_name, gate_id)
            elif idx + 1 < len(self.stages):
                machine.set_transition(stage_name, self.stages[idx + 1])
        return machine


__all__ = [
    "RunStatus",
    "StageResult",
    "StageStatus",
    "ValueStreamRun",
    "ValueStreamStateMachine",
]
