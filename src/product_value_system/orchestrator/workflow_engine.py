"""Enhanced adaptive workflow engine with branching, dynamic DAG, and parallelism (W5-02)."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.orchestrator.conditional_workflow import BranchStage, ChoiceStage
from product_value_system.orchestrator.dynamic_stage_manager import (
    DynamicStageManager,
    WorkflowCycleError,
)
from product_value_system.orchestrator.parallel_executor import (
    ParallelExecutionConfig,
    ParallelExecutor,
)
from product_value_system.orchestrator.retry_policy import (
    BackoffStrategy,
    CircuitBreaker,
    RetryPolicy,
    SkipConditionType,
)
from product_value_system.orchestrator.stage import Stage
from product_value_system.orchestrator.trajectory_recorder import get_active_recorder
from product_value_system.orchestrator.workflow_result import (
    WorkflowContext,
    WorkflowResult,
    WorkflowStageResult,
)
from product_value_system.orchestrator.workflow_templates import (
    TemplateRegistry,
    default_template_registry,
)

logger = logging.getLogger(__name__)

WORKFLOW_ENABLE_BRANCHING_ENV = "WORKFLOW_ENABLE_BRANCHING"
WORKFLOW_ENABLE_PARALLEL_ENV = "WORKFLOW_ENABLE_PARALLEL"
WORKFLOW_ENABLE_DYNAMIC_STAGES_ENV = "WORKFLOW_ENABLE_DYNAMIC_STAGES"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _read_bool_env(name: str, fallback: bool, env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get(name)
    if raw is None:
        return fallback
    normalized = raw.strip().lower()
    if normalized in _TRUTHY:
        return True
    if normalized in _FALSY:
        return False
    return fallback


def _is_branch_stage(stage: Stage) -> bool:
    return isinstance(stage, (BranchStage, ChoiceStage))


def _select_next_wave(ready: list[Stage]) -> list[Stage]:
    """Keep conditional stages as ordering barriers so implicit linear sequences stay race-free."""
    if len(ready) <= 1:
        return list(ready)
    if _is_branch_stage(ready[0]):
        return [ready[0]]
    wave: list[Stage] = []
    for stage in ready:
        if _is_branch_stage(stage):
            break
        wave.append(stage)
    return wave


def _flatten_results(results: Sequence[WorkflowStageResult]) -> list[WorkflowStageResult]:
    flat: list[WorkflowStageResult] = []
    for item in results:
        flat.append(item)
        nested = item.metadata.get("branch_results")
        if isinstance(nested, list):
            flat.extend(_flatten_results(nested))
    return flat


@dataclass
class WorkflowEngineConfig:
    """Runtime feature flags and resilience parameters for :class:`WorkflowEngine`."""

    enable_conditional_branching: bool = True
    enable_parallel_execution: bool = True
    enable_dynamic_stages: bool = True
    parallel_config: ParallelExecutionConfig = field(default_factory=ParallelExecutionConfig)
    default_retry_policy: RetryPolicy | None = None
    enable_circuit_breaker: bool = True
    circuit_breaker_threshold: int = 5
    circuit_breaker_reset_seconds: float = 300.0
    enable_idempotency: bool = True
    enable_low_priority_skip: bool = True
    export_execution_graph: bool = True
    trajectory_integration: bool = True


class WorkflowEngine:
    """Executes DAG workflows with conditional branching, runtime mutation, and parallelism."""

    def __init__(
        self,
        config: WorkflowEngineConfig | None = None,
        *,
        parallel_executor: ParallelExecutor | None = None,
        template_registry: TemplateRegistry | None = None,
        trajectory_recorder: Any | None = None,
    ) -> None:
        self.config = config or WorkflowEngineConfig()
        self.parallel_executor = parallel_executor or ParallelExecutor(
            config=self.config.parallel_config,
            enabled=self.config.enable_parallel_execution,
        )
        self.template_registry = template_registry or default_template_registry()
        self.trajectory_recorder = trajectory_recorder
        self.circuit_breaker: CircuitBreaker | None = (
            CircuitBreaker(
                failure_threshold=self.config.circuit_breaker_threshold,
                reset_timeout_seconds=self.config.circuit_breaker_reset_seconds,
            )
            if self.config.enable_circuit_breaker
            else None
        )
        self._history_lock = threading.RLock()
        self._execution_history: list[WorkflowResult] = []

    def reset_circuit_breaker(self) -> None:
        """Reset the workflow-wide consecutive-failure circuit breaker, if enabled."""
        if self.circuit_breaker is not None:
            self.circuit_breaker.reset()

    def get_execution_history(self) -> list[WorkflowResult]:
        """Return a shallow copy of prior workflow execution summaries."""
        with self._history_lock:
            return list(self._execution_history)

    def _should_skip_enabled(self, stage: Stage) -> bool:
        policy = stage.skip_policy
        if policy is None:
            return False
        if (
            policy.condition_type == SkipConditionType.ALREADY_COMPLETED
            and not self.config.enable_idempotency
        ):
            return False
        if (
            policy.condition_type == SkipConditionType.LOW_PRIORITY
            and not self.config.enable_low_priority_skip
        ):
            return False
        return True

    def _record_trajectory_stage(self, stage: Stage, result: WorkflowStageResult) -> None:
        if not self.config.trajectory_integration:
            return
        recorder = self.trajectory_recorder or get_active_recorder()
        if recorder is None:
            return
        action_name = f"workflow.stage.{stage.name}"
        status_label = (
            "skipped" if result.skipped else ("succeeded" if result.succeeded else "failed")
        )
        recorder.record_step_sync(
            observation=f"Running workflow stage '{stage.name}'",
            thought=stage.description or f"Execute stage '{stage.name}'",
            action=action_name,
            action_input={"status": status_label, "retry_count": result.retry_count},
            result=result.skip_reason if result.skipped else result.output,
            duration_ms=result.duration_seconds * 1000.0,
            error=result.error,
        )

    async def _run_single_stage(
        self,
        stage: Stage,
        context: WorkflowContext,
    ) -> WorkflowStageResult:
        enable_skip = self._should_skip_enabled(stage)
        if _is_branch_stage(stage):
            if not self.config.enable_conditional_branching:
                reason = "Conditional branching disabled by configuration"
                logger.info("workflow.branch.disabled stage=%s reason=%s", stage.name, reason)
                skipped = WorkflowStageResult(
                    stage_name=stage.name,
                    succeeded=False,
                    failed=False,
                    skipped=True,
                    skip_reason=reason,
                )
                context.record_event("stage_skipped", stage.name, reason=reason)
                context.record_result(skipped)
                return skipped
            assert isinstance(stage, (BranchStage, ChoiceStage))
            return await stage.execute(
                context,
                shared_circuit_breaker=self.circuit_breaker,
                enable_skip=enable_skip,
                stage_runner=self._run_single_stage,
            )

        original_policy = stage.retry_policy
        applied_default = False
        if original_policy is None and self.config.default_retry_policy is not None:
            stage.retry_policy = self.config.default_retry_policy
            applied_default = True
        try:
            result = await stage.execute(
                context,
                shared_circuit_breaker=self.circuit_breaker,
                enable_skip=enable_skip,
            )
        finally:
            if applied_default:
                stage.retry_policy = original_policy

        self._record_trajectory_stage(stage, result)
        return result

    async def execute_workflow(
        self,
        stages: Sequence[Stage],
        context: WorkflowContext | None = None,
        *,
        workflow_id: str | None = None,
    ) -> WorkflowResult:
        """Validate and execute ``stages`` with dynamic frontier scheduling and audit capture."""
        ctx = context if context is not None else WorkflowContext()
        if workflow_id is not None:
            ctx.workflow_id = workflow_id

        manager = DynamicStageManager(list(stages))
        validation = manager.validate_workflow()
        if not validation.is_valid:
            raise WorkflowCycleError(
                validation.error_message,
                cycle=validation.cycle,
                graph_state=validation.graph_state,
            )

        previous_manager = ctx.stage_manager
        ctx.stage_manager = manager if self.config.enable_dynamic_stages else None
        started_mono = time.perf_counter()
        top_results: list[WorkflowStageResult] = []
        handled: set[str] = set()
        parallel_layers: list[list[str]] = []
        peak_concurrency = 0
        used_fallback = False

        logger.info(
            "workflow.started workflow_id=%s stage_count=%d parallel=%s branching=%s dynamic=%s",
            ctx.workflow_id,
            len(stages),
            self.config.enable_parallel_execution,
            self.config.enable_conditional_branching,
            self.config.enable_dynamic_stages,
        )
        ctx.record_event("workflow_started", ctx.workflow_id, stage_count=len(stages))

        try:
            while True:
                current_stages = manager.list_stages()
                remaining = [s for s in current_stages if s.name not in handled]
                if not remaining:
                    break
                remaining_names = {s.name for s in remaining}
                ready = [
                    s for s in remaining if all(dep not in remaining_names for dep in s.depends_on)
                ]
                if not ready:
                    report = manager.validate_workflow()
                    raise WorkflowCycleError(
                        report.error_message or "Workflow execution deadlocked on cyclic edges",
                        cycle=report.cycle,
                        graph_state=report.graph_state,
                    )

                wave = _select_next_wave(ready)
                parallel_layers.append([s.name for s in wave])

                if self.config.enable_parallel_execution and len(wave) > 1:
                    wave_results = await self.parallel_executor.execute_parallel(
                        wave,
                        ctx,
                        stage_runner=self._run_single_stage,
                    )
                    peak_concurrency = max(
                        peak_concurrency, self.parallel_executor.last_peak_concurrency
                    )
                    used_fallback = (
                        used_fallback or self.parallel_executor.last_used_sequential_fallback
                    )
                else:
                    wave_results = []
                    for stage in wave:
                        peak_concurrency = max(peak_concurrency, 1)
                        res = await self._run_single_stage(stage, ctx)
                        wave_results.append(res)
                        if res.failed and self.config.parallel_config.fail_fast:
                            break

                top_results.extend(wave_results)
                for res in wave_results:
                    handled.add(res.stage_name)
                if any(r.failed for r in wave_results) and self.config.parallel_config.fail_fast:
                    break

            for removal in manager.get_removed_stages():
                ctx.record_event(
                    "stage_removed",
                    removal.stage_name,
                    reason=removal.reason,
                    removed_at=removal.timestamp,
                )
        finally:
            ctx.stage_manager = previous_manager

        total_duration = time.perf_counter() - started_mono
        flat_results = _flatten_results(top_results)
        stages_map: dict[str, WorkflowStageResult] = {}
        executed_stages: list[str] = []
        skipped_stages: list[str] = []
        failed_stages: list[str] = []

        for item in flat_results:
            stages_map[item.stage_name] = item
            if item.skipped:
                skipped_stages.append(item.stage_name)
            elif item.failed:
                failed_stages.append(item.stage_name)
                executed_stages.append(item.stage_name)
            else:
                executed_stages.append(item.stage_name)

        seq_estimate = sum(item.duration_seconds for item in top_results if not item.skipped)
        speedup = (
            (seq_estimate / total_duration) if total_duration > 0 and seq_estimate > 0 else 1.0
        )
        succeeded = len(failed_stages) == 0
        first_error = next(
            (stages_map[n].error for n in failed_stages if stages_map[n].error), None
        )

        dot_graph: str | None = None
        if self.config.export_execution_graph:
            status_labels = {
                name: ("skipped" if res.skipped else ("succeeded" if res.succeeded else "failed"))
                for name, res in stages_map.items()
            }
            dot_graph = manager.to_dot(
                workflow_id=ctx.workflow_id,
                statuses=status_labels,
                branches_taken=ctx.branches_taken,
            )

        ctx.record_event(
            "workflow_completed" if succeeded else "workflow_failed",
            ctx.workflow_id,
            duration_seconds=round(total_duration, 6),
            executed=len(executed_stages),
            skipped=len(skipped_stages),
            failed=len(failed_stages),
            speedup=round(speedup, 4),
        )
        logger.info(
            "workflow.finished workflow_id=%s succeeded=%s executed=%d skipped=%d failed=%d "
            "duration_s=%.4f speedup=%.2fx",
            ctx.workflow_id,
            succeeded,
            len(executed_stages),
            len(skipped_stages),
            len(failed_stages),
            total_duration,
            speedup,
        )

        # Preserve prior idempotent results alongside current run outcomes.
        merged_stage_results = dict(ctx.stage_results)
        merged_stage_results.update(
            {k: v for k, v in stages_map.items() if not v.skipped or k not in merged_stage_results}
        )

        summary = WorkflowResult(
            workflow_id=ctx.workflow_id,
            succeeded=succeeded,
            results=top_results,
            stages=stages_map,
            stage_results=merged_stage_results,
            executed_stages=executed_stages,
            skipped_stages=skipped_stages,
            failed_stages=failed_stages,
            branches_taken=dict(ctx.branches_taken),
            audit_trail=list(ctx.audit_trail),
            parallel_layers=parallel_layers,
            peak_concurrency=peak_concurrency,
            duration=total_duration,
            estimated_sequential_duration=seq_estimate,
            speedup=speedup,
            used_sequential_fallback=used_fallback,
            dot_graph=dot_graph,
            error=first_error,
        )
        with self._history_lock:
            self._execution_history.append(summary)
        return summary

    async def execute_template(
        self,
        template_name: str,
        context: WorkflowContext | None = None,
        *,
        workflow_id: str | None = None,
        **template_params: Any,
    ) -> WorkflowResult:
        """Build a workflow from the named registered template and execute it."""
        template = self.template_registry.get_template(template_name)
        stages = template.build_workflow(**template_params)
        return await self.execute_workflow(stages, context=context, workflow_id=workflow_id)

    @classmethod
    def from_config(
        cls,
        config_path: str | Path = "config/enhanced_workflow.yaml",
        *,
        env: Mapping[str, str] | None = None,
        apply_env_overrides: bool = True,
        template_registry: TemplateRegistry | None = None,
        trajectory_recorder: Any | None = None,
    ) -> WorkflowEngine:
        """Instantiate :class:`WorkflowEngine` from a validated ``enhanced_workflow.yaml`` file."""
        from product_value_system.contracts.config_schemas import (
            EnhancedWorkflowConfigFile,
            validate_config_file,
        )

        validated = validate_config_file(config_path, schema=EnhancedWorkflowConfigFile)
        assert isinstance(validated, EnhancedWorkflowConfigFile)
        wf = validated.workflow_engine
        par = validated.parallel_execution
        ret = validated.retry_policies.default
        cb = validated.retry_policies.circuit_breaker
        skp = validated.skip_policies
        obs = validated.observability

        enable_branching = wf.enable_conditional_branching
        enable_parallel = wf.enable_parallel_execution
        enable_dynamic = wf.enable_dynamic_stages
        if apply_env_overrides:
            enable_branching = _read_bool_env(WORKFLOW_ENABLE_BRANCHING_ENV, enable_branching, env)
            enable_parallel = _read_bool_env(WORKFLOW_ENABLE_PARALLEL_ENV, enable_parallel, env)
            enable_dynamic = _read_bool_env(WORKFLOW_ENABLE_DYNAMIC_STAGES_ENV, enable_dynamic, env)

        engine_cfg = WorkflowEngineConfig(
            enable_conditional_branching=enable_branching,
            enable_parallel_execution=enable_parallel,
            enable_dynamic_stages=enable_dynamic,
            parallel_config=ParallelExecutionConfig(
                max_concurrency=par.max_concurrency,
                fail_fast=par.fail_fast,
                timeout_seconds=par.timeout_seconds,
                enable_graceful_degradation=par.enable_graceful_degradation,
            ),
            default_retry_policy=RetryPolicy(
                max_attempts=ret.max_attempts,
                backoff_strategy=BackoffStrategy(ret.backoff_strategy),
                base_delay_seconds=ret.base_delay_seconds,
                max_delay_seconds=ret.max_delay_seconds,
                jitter=ret.jitter,
            ),
            enable_circuit_breaker=cb.enabled,
            circuit_breaker_threshold=cb.failure_threshold,
            circuit_breaker_reset_seconds=cb.reset_timeout_seconds,
            enable_idempotency=skp.enable_idempotency,
            enable_low_priority_skip=skp.enable_low_priority_skip,
            export_execution_graph=obs.export_execution_graph,
            trajectory_integration=obs.trajectory_integration,
        )
        return cls(
            config=engine_cfg,
            template_registry=template_registry,
            trajectory_recorder=trajectory_recorder,
        )


__all__ = [
    "WORKFLOW_ENABLE_BRANCHING_ENV",
    "WORKFLOW_ENABLE_DYNAMIC_STAGES_ENV",
    "WORKFLOW_ENABLE_PARALLEL_ENV",
    "WorkflowEngine",
    "WorkflowEngineConfig",
]
