"""
Deterministic ``ValueStreamWorkflow`` state machine & Temporal.io workflow
definition supporting multi-day HITL quorum pauses, FinOps budget-override
signals, and per-iteration ReAct build checkpoints (v3.3.0).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from product_value_system.persistence.platform_store import (
    ApprovalVoteRecord,
    evaluate_approval_quorum,
)
from product_value_system.workflows.activities import (
    ValueStreamActivities,
    ValueStreamActivityInput,
)


@dataclass(frozen=True)
class ValueStreamWorkflowInput:
    """Serializable input starting a durable Value Stream workflow."""

    run_id: str
    tenant_id: str
    created_by: str
    require_human_approval: bool = True
    required_approvals: int = 1
    required_roles: tuple[str, ...] = ("approver",)
    block_self_approval: bool = False
    max_build_iterations: int = 3
    hitl_timeout_hours: float = 72.0


@dataclass(frozen=True)
class WorkflowApprovalSignal:
    """Signal delivered when a Tech Lead / AppSec reviewer approves the HITL gate."""

    actor_user_id: str
    actor_role: str
    comment: str = ""


@dataclass(frozen=True)
class WorkflowBudgetOverrideSignal:
    """Signal delivered when a platform_admin grants a temporary FinOps override."""

    override_id: str
    additional_usd: float
    granted_by: str


@dataclass
class ValueStreamWorkflowState:
    """
    Pure deterministic workflow state shared identically by Temporal replay and
    local in-process deterministic execution/testing.
    """

    run_id: str
    tenant_id: str
    created_by: str
    required_approvals: int = 1
    required_roles: tuple[str, ...] = ("approver",)
    block_self_approval: bool = False
    status: str = "running"
    current_stage: str = "discovery"
    approval_id: str = ""
    completed_stages: list[str] = field(default_factory=list)
    build_iteration: int = 0
    total_cost_usd: float = 0.0
    votes: list[ApprovalVoteRecord] = field(default_factory=list)
    budget_paused: bool = False
    budget_override_count: int = 0
    cancelled: bool = False
    rejected: bool = False
    termination_reason: str = ""

    def apply_approval(
        self,
        sig: WorkflowApprovalSignal,
        *,
        decided_at: datetime | None = None,
    ) -> bool:
        """Record an approval signal deterministically; return True if quorum is satisfied."""
        if self.block_self_approval and sig.actor_user_id == self.created_by:
            raise PermissionError("Self-approval is prohibited for Tier-1 repositories")
        if any(v.actor_user_id == sig.actor_user_id for v in self.votes):
            raise ValueError(f"Actor '{sig.actor_user_id}' already voted on this gate")

        # Deterministic decision ID & timestamp avoid Temporal replay non-determinism
        seq_num = len(self.votes) + 1
        decision_id = f"dec-{self.run_id}-{seq_num}"
        ts = decided_at or datetime(1970, 1, 1, tzinfo=UTC)

        self.votes.append(
            ApprovalVoteRecord(
                decision_id=decision_id,
                approval_id=self.approval_id or "gate",
                run_id=self.run_id,
                tenant_id=self.tenant_id,
                actor_user_id=sig.actor_user_id,
                actor_role=sig.actor_role.strip().lower(),
                decision="approved",
                comment=sig.comment,
                decided_at=ts,
            )
        )
        return self.is_gate_satisfied()

    def apply_rejection(self, actor_user_id: str, comment: str = "") -> None:
        """Apply rejection for ``ValueStreamWorkflowState``.

        Args:
            actor_user_id: Input value for actor user id.
            comment: Input value for comment.
        """
        self.rejected = True
        self.termination_reason = f"Rejected by {actor_user_id}: {comment}".strip(": ")
        self.status = "cancelled"

    def apply_cancel(self, reason: str = "") -> None:
        """Apply cancel for ``ValueStreamWorkflowState``.

        Args:
            reason: Input value for reason.
        """
        self.cancelled = True
        self.termination_reason = reason or "Cancelled by operator"
        self.status = "cancelled"

    def apply_budget_override(self, sig: WorkflowBudgetOverrideSignal) -> None:
        """Apply budget override for ``ValueStreamWorkflowState``.

        Args:
            sig: Input value for sig.
        """
        self.budget_override_count += 1
        self.budget_paused = False
        if self.status == "waiting_budget_override":
            self.status = "running"

    def is_gate_satisfied(self) -> bool:
        """Return whether is gate satisfied for ``ValueStreamWorkflowState``.

        Returns:
            bool: Computed result of ``is_gate_satisfied``.
        """
        quorum = evaluate_approval_quorum(
            approval_id=self.approval_id or "gate",
            votes=self.votes,
            required_approvals=self.required_approvals,
            required_roles=self.required_roles,
        )
        return quorum.is_satisfied

    def is_gate_resolved(self) -> bool:
        """Return whether is gate resolved for ``ValueStreamWorkflowState``.

        Returns:
            bool: Computed result of ``is_gate_resolved``.
        """
        return self.is_gate_satisfied() or self.rejected or self.cancelled

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ValueStreamWorkflowState`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        quorum = evaluate_approval_quorum(
            approval_id=self.approval_id or "gate",
            votes=self.votes,
            required_approvals=self.required_approvals,
            required_roles=self.required_roles,
        )
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "status": self.status,
            "current_stage": self.current_stage,
            "completed_stages": list(self.completed_stages),
            "build_iteration": self.build_iteration,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "budget_paused": self.budget_paused,
            "budget_override_count": self.budget_override_count,
            "cancelled": self.cancelled,
            "rejected": self.rejected,
            "termination_reason": self.termination_reason,
            "quorum": quorum.to_dict(),
        }


class ValueStreamWorkflowRunner:
    """
    Async in-process runner executing the exact same deterministic workflow
    state machine as ``TemporalValueStreamWorkflow`` (used for zero-infra tests
    and local dev without a Temporal cluster).
    """

    def __init__(
        self,
        *,
        workflow_input: ValueStreamWorkflowInput,
        activities: ValueStreamActivities,
    ) -> None:
        self.inp = workflow_input
        self.activities = activities
        self.state = ValueStreamWorkflowState(
            run_id=workflow_input.run_id,
            tenant_id=workflow_input.tenant_id,
            created_by=workflow_input.created_by,
            required_approvals=workflow_input.required_approvals,
            required_roles=workflow_input.required_roles,
            block_self_approval=workflow_input.block_self_approval,
        )
        self._signal_event = asyncio.Event()

    def signal_approval(self, sig: WorkflowApprovalSignal) -> bool:
        """Deliver a approval workflow signal for ``ValueStreamWorkflowRunner``.

        Args:
            sig: Input value for sig.

        Returns:
            bool: Computed result of ``signal_approval``.
        """
        satisfied = self.state.apply_approval(sig)
        self._signal_event.set()
        return satisfied

    def signal_rejection(self, actor_user_id: str, comment: str = "") -> None:
        """Deliver a rejection workflow signal for ``ValueStreamWorkflowRunner``.

        Args:
            actor_user_id: Input value for actor user id.
            comment: Input value for comment.
        """
        self.state.apply_rejection(actor_user_id, comment)
        self._signal_event.set()

    def signal_cancel(self, reason: str = "") -> None:
        """Deliver a cancel workflow signal for ``ValueStreamWorkflowRunner``.

        Args:
            reason: Input value for reason.
        """
        self.state.apply_cancel(reason)
        self._signal_event.set()

    def signal_budget_override(self, sig: WorkflowBudgetOverrideSignal) -> None:
        """Deliver a budget override workflow signal for ``ValueStreamWorkflowRunner``.

        Args:
            sig: Input value for sig.
        """
        self.state.apply_budget_override(sig)
        self._signal_event.set()

    async def _wait_until(
        self, predicate: Any, *, timeout_seconds: float | None = None
    ) -> bool:
        deadline = (
            asyncio.get_running_loop().time() + timeout_seconds
            if timeout_seconds is not None
            else None
        )
        while not predicate():
            self._signal_event.clear()
            if predicate():
                return True
            if deadline is not None:
                rem = deadline - asyncio.get_running_loop().time()
                if rem <= 0:
                    return False
                try:
                    await asyncio.wait_for(self._signal_event.wait(), timeout=rem)
                except TimeoutError:
                    return bool(predicate())
            else:
                await self._signal_event.wait()
        return True

    async def _run_stage_with_budget_pause(
        self, stage_name: str, *, iteration: int = 1, is_build: bool = False
    ) -> Any:
        while True:
            if self.state.cancelled or self.state.rejected:
                return None
            self.state.current_stage = stage_name
            act_in = ValueStreamActivityInput(
                run_id=self.inp.run_id,
                tenant_id=self.inp.tenant_id,
                stage_name=stage_name,
                iteration=iteration,
            )
            res = (
                await self.activities.build_iteration_activity(act_in)
                if is_build
                else await self.activities.execute_stage_activity(act_in)
            )
            if res.status == "budget_blocked":
                self.state.budget_paused = True
                self.state.status = "waiting_budget_override"
                await self._wait_until(
                    lambda: (not self.state.budget_paused)
                    or self.state.cancelled
                    or self.state.rejected
                )
                continue
            self.state.total_cost_usd = round(self.state.total_cost_usd + res.cost_usd, 6)
            return res

    async def run(self, *, hitl_timeout_seconds: float | None = None) -> dict[str, Any]:
        """Execute full durable Value Stream lifecycle until terminal state."""
        # 1. Pre-gate stages: Discovery -> Specification -> 4-Perspective Parallel Review
        for stage in ("discovery", "specification", "parallel_review"):
            res = await self._run_stage_with_budget_pause(stage)
            if res is None:
                return await self.activities.finalize_run_activity(
                    self.inp.run_id,
                    self.inp.tenant_id,
                    final_status="cancelled",
                    reason=self.state.termination_reason,
                )
            self.state.completed_stages.append(stage)

        # 2. HITL Decision Gate (supports Tier-1 dual-approval quorum)
        if self.inp.require_human_approval:
            self.state.status = "waiting_approval"
            self.state.current_stage = "decision_gate"
            self.state.approval_id = await self.activities.open_hitl_gate_activity(
                self.inp.run_id,
                self.inp.tenant_id,
                required_approvals=self.inp.required_approvals,
                required_roles=list(self.inp.required_roles),
            )
            timeout = (
                hitl_timeout_seconds
                if hitl_timeout_seconds is not None
                else max(1.0, self.inp.hitl_timeout_hours * 3600.0)
            )
            resolved = await self._wait_until(
                self.state.is_gate_resolved, timeout_seconds=timeout
            )
            if not resolved:
                self.state.apply_cancel("HITL approval gate timed out")
            if self.state.rejected or self.state.cancelled:
                return await self.activities.finalize_run_activity(
                    self.inp.run_id,
                    self.inp.tenant_id,
                    final_status="cancelled",
                    reason=self.state.termination_reason,
                )
            self.state.status = "running"

        # 3. Post-gate ReAct Build iterations (per-iteration checkpointing)
        for iteration in range(1, max(1, self.inp.max_build_iterations) + 1):
            self.state.build_iteration = iteration
            build_res = await self._run_stage_with_budget_pause(
                "build", iteration=iteration, is_build=True
            )
            if build_res is None:
                return await self.activities.finalize_run_activity(
                    self.inp.run_id,
                    self.inp.tenant_id,
                    final_status="cancelled",
                    reason=self.state.termination_reason,
                )
            if build_res.sandbox_verified:
                break
        self.state.completed_stages.append("build")

        # 4. Outcome Measurement baseline
        meas_res = await self._run_stage_with_budget_pause("measurement")
        if meas_res is None:
            return await self.activities.finalize_run_activity(
                self.inp.run_id,
                self.inp.tenant_id,
                final_status="cancelled",
                reason=self.state.termination_reason,
            )
        self.state.completed_stages.append("measurement")
        self.state.status = "completed"
        self.state.current_stage = "completed"
        return await self.activities.finalize_run_activity(
            self.inp.run_id,
            self.inp.tenant_id,
            final_status="completed",
        )


def build_temporal_workflow_class() -> type[Any]:
    """
    Build the real ``@temporalio.workflow.defn`` class ``ValueStreamWorkflow``
    when the optional ``temporalio`` extra is installed.
    """
    try:
        from temporalio import workflow
        from temporalio.common import RetryPolicy
    except ImportError as exc:
        raise ImportError(
            "temporalio is required for Temporal workflow definitions. "
            "Install via `pip install 'product-value-system[temporal]'`."
        ) from exc

    @workflow.defn(name="ValueStreamWorkflow")
    class TemporalValueStreamWorkflow:
        def __init__(self) -> None:
            self._state: ValueStreamWorkflowState | None = None

        @workflow.signal(name="submit_approval")
        def submit_approval(self, payload: dict[str, Any]) -> None:
            if self._state is not None:
                self._state.apply_approval(
                    WorkflowApprovalSignal(
                        actor_user_id=str(payload["actor_user_id"]),
                        actor_role=str(payload.get("actor_role", "approver")),
                        comment=str(payload.get("comment", "")),
                    )
                )

        @workflow.signal(name="reject_run")
        def reject_run(self, payload: dict[str, Any]) -> None:
            if self._state is not None:
                self._state.apply_rejection(
                    str(payload.get("actor_user_id", "reviewer")),
                    str(payload.get("comment", "")),
                )

        @workflow.signal(name="cancel_run")
        def cancel_run(self, payload: dict[str, Any]) -> None:
            if self._state is not None:
                self._state.apply_cancel(str(payload.get("reason", "")))

        @workflow.signal(name="grant_budget_override")
        def grant_budget_override(self, payload: dict[str, Any]) -> None:
            if self._state is not None:
                self._state.apply_budget_override(
                    WorkflowBudgetOverrideSignal(
                        override_id=str(payload.get("override_id", "")),
                        additional_usd=float(payload.get("additional_usd", 0.0)),
                        granted_by=str(payload.get("granted_by", "platform_admin")),
                    )
                )

        @workflow.query(name="get_state")
        def get_state(self) -> dict[str, Any]:
            return self._state.to_dict() if self._state is not None else {}

        @workflow.run
        async def run(self, inp: ValueStreamWorkflowInput) -> dict[str, Any]:
            state = ValueStreamWorkflowState(
                run_id=inp.run_id,
                tenant_id=inp.tenant_id,
                created_by=inp.created_by,
                required_approvals=inp.required_approvals,
                required_roles=inp.required_roles,
                block_self_approval=inp.block_self_approval,
            )
            self._state = state
            retry_policy = RetryPolicy(
                initial_interval=timedelta(seconds=2),
                backoff_coefficient=2.0,
                maximum_interval=timedelta(minutes=2),
                maximum_attempts=4,
            )

            async def _exec(act_name: str, arg: Any) -> Any:
                return await workflow.execute_activity(
                    act_name,
                    arg,
                    start_to_close_timeout=timedelta(minutes=15),
                    retry_policy=retry_policy,
                )

            async def _stage(stage_name: str, iteration: int = 1, is_build: bool = False) -> Any:
                act = "pvs.build_iteration" if is_build else "pvs.execute_stage"
                while True:
                    if state.cancelled or state.rejected:
                        return None
                    state.current_stage = stage_name
                    res = await _exec(
                        act,
                        ValueStreamActivityInput(
                            run_id=inp.run_id,
                            tenant_id=inp.tenant_id,
                            stage_name=stage_name,
                            iteration=iteration,
                        ),
                    )
                    if res.status == "budget_blocked":
                        state.budget_paused = True
                        state.status = "waiting_budget_override"
                        await workflow.wait_condition(
                            lambda: (not state.budget_paused)
                            or state.cancelled
                            or state.rejected
                        )
                        continue
                    state.total_cost_usd = round(state.total_cost_usd + res.cost_usd, 6)
                    return res

            for stage in ("discovery", "specification", "parallel_review"):
                res = await _stage(stage)
                if res is None:
                    return dict(
                        await _exec(
                            "pvs.finalize_run",
                            {
                                "run_id": inp.run_id,
                                "tenant_id": inp.tenant_id,
                                "final_status": "cancelled",
                                "reason": state.termination_reason,
                            },
                        )
                    )
                state.completed_stages.append(stage)

            if inp.require_human_approval:
                state.status = "waiting_approval"
                state.current_stage = "decision_gate"
                state.approval_id = str(
                    await _exec(
                        "pvs.open_hitl_gate",
                        {
                            "run_id": inp.run_id,
                            "tenant_id": inp.tenant_id,
                            "required_approvals": inp.required_approvals,
                            "required_roles": list(inp.required_roles),
                        },
                    )
                )
                try:
                    await workflow.wait_condition(
                        state.is_gate_resolved,
                        timeout=timedelta(hours=max(0.1, inp.hitl_timeout_hours)),
                    )
                except TimeoutError:
                    state.apply_cancel("HITL approval gate timed out")

                if state.rejected or state.cancelled:
                    return dict(
                        await _exec(
                            "pvs.finalize_run",
                            {
                                "run_id": inp.run_id,
                                "tenant_id": inp.tenant_id,
                                "final_status": "cancelled",
                                "reason": state.termination_reason,
                            },
                        )
                    )
                state.status = "running"

            for iteration in range(1, max(1, inp.max_build_iterations) + 1):
                state.build_iteration = iteration
                b_res = await _stage("build", iteration=iteration, is_build=True)
                if b_res is None:
                    return dict(
                        await _exec(
                            "pvs.finalize_run",
                            {
                                "run_id": inp.run_id,
                                "tenant_id": inp.tenant_id,
                                "final_status": "cancelled",
                                "reason": state.termination_reason,
                            },
                        )
                    )
                if b_res.sandbox_verified:
                    break
            state.completed_stages.append("build")

            m_res = await _stage("measurement")
            if m_res is None:
                return dict(
                    await _exec(
                        "pvs.finalize_run",
                        {
                            "run_id": inp.run_id,
                            "tenant_id": inp.tenant_id,
                            "final_status": "cancelled",
                            "reason": state.termination_reason,
                        },
                    )
                )
            state.completed_stages.append("measurement")
            state.status = "completed"
            state.current_stage = "completed"
            return dict(
                await _exec(
                    "pvs.finalize_run",
                    {
                        "run_id": inp.run_id,
                        "tenant_id": inp.tenant_id,
                        "final_status": "completed",
                    },
                )
            )

    return TemporalValueStreamWorkflow
