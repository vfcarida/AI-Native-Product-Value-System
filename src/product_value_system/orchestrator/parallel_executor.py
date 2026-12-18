"""
Asyncio parallel agent execution engine with topological layer scheduling,
resource throttling, exception isolation, conflict resolution, and sequential
fallback (EVO-028).
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, overload

from product_value_system.orchestrator.conflict_resolver import (
    ConflictResolver,
    ResolutionReport,
)
from product_value_system.orchestrator.dependency_graph import (
    DependencyGraph,
    ExecutionLayer,
    ResourceRequirements,
)
from product_value_system.orchestrator.resource_manager import (
    ResourceManager,
    ResourceSnapshot,
)

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result returned for a single agent within a DAG execution."""

    agent_name: str
    output: Any
    success: bool
    error: Exception | None = None
    duration_seconds: float = 0.0
    layer_number: int = 0
    started_at: float = 0.0
    completed_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ExecutionResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "agent_name": self.agent_name,
            "success": self.success,
            "error": str(self.error) if self.error is not None else None,
            "duration_seconds": round(self.duration_seconds, 6),
            "layer_number": self.layer_number,
        }


@dataclass
class ParallelExecutionSummary:
    """Complete execution report with latency speedup, concurrency, and conflict audit."""

    results: dict[str, ExecutionResult]
    layers_executed: int
    total_duration_seconds: float
    sequential_duration_seconds: float
    speedup: float
    used_sequential_fallback: bool
    peak_concurrent_agents: int
    resource_snapshot: ResourceSnapshot
    resolution_report: ResolutionReport | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ParallelExecutionSummary`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "results": {k: v.to_dict() for k, v in self.results.items()},
            "layers_executed": self.layers_executed,
            "total_duration_seconds": round(self.total_duration_seconds, 6),
            "sequential_duration_seconds": round(self.sequential_duration_seconds, 6),
            "speedup": round(self.speedup, 4),
            "used_sequential_fallback": self.used_sequential_fallback,
            "peak_concurrent_agents": self.peak_concurrent_agents,
            "resource_snapshot": self.resource_snapshot.to_dict(),
            "conflicts": (
                len(self.resolution_report.conflicts) if self.resolution_report is not None else 0
            ),
        }


@dataclass(frozen=True, slots=True)
class ParallelExecutionConfig:
    """Configuration governing enhanced workflow stage parallelism (W5-02)."""

    max_concurrency: int = 5
    fail_fast: bool = False
    timeout_seconds: float | None = None
    enable_graceful_degradation: bool = True

    def __post_init__(self) -> None:
        if self.max_concurrency < 1:
            raise ValueError("ParallelExecutionConfig.max_concurrency must be >= 1")
        if self.timeout_seconds is not None and self.timeout_seconds <= 0.0:
            raise ValueError("ParallelExecutionConfig.timeout_seconds must be > 0")


async def execute_stage_configs(
    stages: Sequence[Any],
    context: Any,
    *,
    max_concurrency: int | None = None,
    timeout_seconds: float | None = None,
) -> list[Any]:
    """Execute conditional-state-machine ``StageConfig`` objects concurrently (W8-06).

    Preserves input order and isolates exceptions via ``return_exceptions=True``.
    Supports both async and sync executors, optional per-stage ``retry_config``,
    and bounded concurrency.

    Args:
        stages: Sequence of ``StageConfig`` instances (or objects with ``executor``).
        context: Workflow execution context forwarded to each stage executor.
        max_concurrency: Optional upper bound on concurrent tasks.
        timeout_seconds: Optional per-stage timeout overriding stage defaults.

    Returns:
        list[Any]: Stage outputs (or raised ``BaseException`` instances) in order.
    """
    stage_list = list(stages)
    if not stage_list:
        return []

    semaphore = (
        asyncio.Semaphore(max_concurrency)
        if max_concurrency and max_concurrency > 0
        else None
    )

    async def _run_one(stage: Any) -> Any:
        from product_value_system.orchestrator.retry_strategy import RetryStrategy

        stage_timeout = timeout_seconds if timeout_seconds is not None else getattr(
            stage, "timeout_seconds", None
        )
        retry_cfg = getattr(stage, "retry_config", None)
        executor_fn = getattr(stage, "executor", None)

        async def _invoke() -> Any:
            if callable(executor_fn):
                raw = executor_fn(context)
            elif hasattr(stage, "execute") and callable(stage.execute):
                raw = stage.execute(context)
            else:
                raise TypeError(f"Stage {stage!r} has neither callable 'executor' nor 'execute()'")
            if inspect.isawaitable(raw):
                if stage_timeout is not None:
                    return await asyncio.wait_for(raw, timeout=stage_timeout)
                return await raw
            return raw

        async def _guarded() -> Any:
            if retry_cfg is not None:
                outcome = await RetryStrategy(retry_cfg).execute_with_retry(
                    _invoke,
                    stage_name=str(getattr(stage, "name", "stage")),
                )
                return outcome.result
            return await _invoke()

        if semaphore is not None:
            async with semaphore:
                return await _guarded()
        return await _guarded()

    results = await asyncio.gather(
        *(_run_one(stage) for stage in stage_list),
        return_exceptions=True,
    )
    return list(results)


class _ExecuteParallelDescriptor:
    """Descriptor exposing ``ParallelExecutor.execute_parallel`` as both class and instance API."""

    @overload
    def __get__(
        self,
        instance: None,
        owner: type[ParallelExecutor] | None = None,
    ) -> Callable[..., Awaitable[list[Any]]]: ...

    @overload
    def __get__(
        self,
        instance: ParallelExecutor,
        owner: type[ParallelExecutor] | None = None,
    ) -> Callable[..., Awaitable[list[Any]]]: ...

    def __get__(
        self,
        instance: ParallelExecutor | None,
        owner: type[ParallelExecutor] | None = None,
    ) -> Callable[..., Awaitable[list[Any]]]:
        if instance is None:
            return execute_stage_configs
        return instance._execute_parallel_instance


class ParallelExecutor:
    """
    Execute agents concurrently per topological layer of a ``DependencyGraph`` (EVO-028)
    and execute enhanced workflow ``Stage`` batches with error isolation and fan-out/fan-in
    (W5-02).

    Guarantees:

    - All upstream dependencies finish before any downstream agent starts.
    - Concurrency never exceeds ``max_concurrent`` / ``config.max_concurrency`` or
      ``ResourceManager`` bounds.
    - An exception in one unit is isolated unless ``fail_fast=True`` is requested.
    - Identical per-agent dependency input shaping in parallel and sequential modes.
    """

    def __init__(
        self,
        resource_manager: ResourceManager | ParallelExecutionConfig | None = None,
        conflict_resolver: ConflictResolver | None = None,
        max_concurrent: int = 5,
        *,
        config: ParallelExecutionConfig | None = None,
        fallback_to_sequential: bool = True,
        enabled: bool = True,
    ) -> None:
        resolved_cfg: ParallelExecutionConfig | None = config
        resolved_rm: ResourceManager | None
        if isinstance(resource_manager, ParallelExecutionConfig):
            resolved_cfg = resource_manager
            resolved_rm = None
        else:
            resolved_rm = resource_manager

        effective_max = resolved_cfg.max_concurrency if resolved_cfg is not None else max_concurrent
        if effective_max < 1:
            raise ValueError("max_concurrent must be >= 1")
        self.resource_manager = resolved_rm or ResourceManager()
        self.conflict_resolver = conflict_resolver or ConflictResolver()
        self.max_concurrent = int(effective_max)
        self.parallel_config = resolved_cfg or ParallelExecutionConfig(
            max_concurrency=self.max_concurrent,
            fail_fast=False,
            timeout_seconds=None,
            enable_graceful_degradation=fallback_to_sequential,
        )
        self.fallback_to_sequential = (
            resolved_cfg.enable_graceful_degradation
            if resolved_cfg is not None
            else fallback_to_sequential
        )
        self.enabled = enabled
        self.last_summary: ParallelExecutionSummary | None = None
        self.last_peak_concurrency: int = 0
        self.last_used_sequential_fallback: bool = False
        self._stage_lock = threading.RLock()

    async def execute(
        self,
        dependency_graph: DependencyGraph,
        initial_inputs: dict[str, Any],
        agent_registry: dict[str, Any],
    ) -> dict[str, ExecutionResult]:
        """Execute all agents in ``dependency_graph`` and return per-agent results."""
        summary = await self.execute_with_summary(
            dependency_graph=dependency_graph,
            initial_inputs=initial_inputs,
            agent_registry=agent_registry,
        )
        return summary.results

    async def execute_with_summary(
        self,
        dependency_graph: DependencyGraph,
        initial_inputs: dict[str, Any],
        agent_registry: dict[str, Any],
    ) -> ParallelExecutionSummary:
        """Execute DAG and return rich latency, concurrency, and conflict telemetry."""
        layers = dependency_graph.get_execution_layers()
        missing_agents = [
            name for layer in layers for name in layer.agents if name not in agent_registry
        ]
        if missing_agents:
            raise KeyError(f"Agents missing from agent_registry: {sorted(missing_agents)}")

        start_wall = time.monotonic()
        used_fallback = False
        tracker = {"current": 0, "peak": 0}

        if not self.enabled:
            results = await self._execute_sequential_layers(
                dependency_graph, layers, initial_inputs, agent_registry, tracker
            )
        else:
            try:
                results = await self._execute_parallel_layers(
                    dependency_graph, layers, initial_inputs, agent_registry, tracker
                )
            except Exception as exc:
                if not self.fallback_to_sequential:
                    raise
                logger.warning(
                    "Parallel execution infrastructure error (%s); falling back to sequential.",
                    exc,
                )
                used_fallback = True
                results = await self._execute_sequential_layers(
                    dependency_graph, layers, initial_inputs, agent_registry, tracker
                )

        total_wall = time.monotonic() - start_wall
        seq_sum = sum(r.duration_seconds for r in results.values())
        speedup = (seq_sum / total_wall) if total_wall > 0 and seq_sum > 0 else 1.0

        successful_outputs = {name: res.output for name, res in results.items() if res.success}
        output_types = {
            name: dependency_graph.agents[name].output_type
            for name in successful_outputs
            if name in dependency_graph.agents
        }
        priorities = {
            name: dependency_graph.agents[name].priority
            for name in successful_outputs
            if name in dependency_graph.agents
        }
        resolution_report = self.conflict_resolver.resolve(
            successful_outputs,
            output_types=output_types,
            priorities=priorities,
        )

        summary = ParallelExecutionSummary(
            results=results,
            layers_executed=len(layers),
            total_duration_seconds=total_wall,
            sequential_duration_seconds=seq_sum,
            speedup=speedup,
            used_sequential_fallback=used_fallback,
            peak_concurrent_agents=tracker["peak"],
            resource_snapshot=self.resource_manager.get_snapshot(),
            resolution_report=resolution_report,
        )
        self.last_summary = summary
        return summary

    async def _execute_parallel_layers(
        self,
        dependency_graph: DependencyGraph,
        layers: list[ExecutionLayer],
        initial_inputs: dict[str, Any],
        agent_registry: dict[str, Any],
        tracker: dict[str, int],
    ) -> dict[str, ExecutionResult]:
        results: dict[str, ExecutionResult] = {}
        logger.info("Executing %d layers with max_concurrent=%d", len(layers), self.max_concurrent)

        for layer in layers:
            logger.info(
                "Layer %d: launching %d agent(s) concurrently: %s",
                layer.layer_number,
                len(layer.agents),
                layer.agents,
            )
            layer_inputs = self._prepare_layer_inputs(
                dependency_graph, layer, initial_inputs, results
            )
            layer_results = await self._execute_layer(
                dependency_graph=dependency_graph,
                layer=layer,
                layer_inputs=layer_inputs,
                agent_registry=agent_registry,
                tracker=tracker,
            )
            results.update(layer_results)

            failed = [r.agent_name for r in layer_results.values() if not r.success]
            if failed:
                logger.error(
                    "Layer %d had %d failure(s): %s",
                    layer.layer_number,
                    len(failed),
                    failed,
                )

        return results

    async def _execute_sequential_layers(
        self,
        dependency_graph: DependencyGraph,
        layers: list[ExecutionLayer],
        initial_inputs: dict[str, Any],
        agent_registry: dict[str, Any],
        tracker: dict[str, int],
    ) -> dict[str, ExecutionResult]:
        results: dict[str, ExecutionResult] = {}
        for layer in layers:
            layer_inputs = self._prepare_layer_inputs(
                dependency_graph, layer, initial_inputs, results
            )
            for agent_name in layer.agents:
                res = await self._execute_agent_with_resources(
                    agent=agent_registry[agent_name],
                    agent_name=agent_name,
                    inputs=layer_inputs[agent_name],
                    layer_number=layer.layer_number,
                    declared_req=dependency_graph.agents[agent_name].resource_requirements,
                    tracker=tracker,
                )
                results[agent_name] = res
        return results

    def _prepare_layer_inputs(
        self,
        dependency_graph: DependencyGraph,
        layer: ExecutionLayer,
        initial_inputs: dict[str, Any],
        previous_results: dict[str, ExecutionResult],
    ) -> dict[str, dict[str, Any]]:
        """Build isolated deterministic input dicts for each agent in ``layer``."""
        layer_inputs: dict[str, dict[str, Any]] = {}
        for agent_name in layer.agents:
            agent_inputs: dict[str, Any] = dict(initial_inputs)
            direct_deps = dependency_graph.get_direct_dependencies(agent_name)
            dep_outputs: dict[str, Any] = {}
            missing_deps: list[str] = []
            for dep_name in direct_deps:
                prev = previous_results.get(dep_name)
                if prev is not None and prev.success:
                    agent_inputs[f"{dep_name}_output"] = prev.output
                    dep_outputs[dep_name] = prev.output
                else:
                    missing_deps.append(dep_name)
            agent_inputs["dependency_outputs"] = dep_outputs
            if missing_deps:
                agent_inputs["missing_dependencies"] = missing_deps
            layer_inputs[agent_name] = agent_inputs
        return layer_inputs

    async def _execute_layer(
        self,
        *,
        dependency_graph: DependencyGraph,
        layer: ExecutionLayer,
        layer_inputs: dict[str, dict[str, Any]],
        agent_registry: dict[str, Any],
        tracker: dict[str, int],
    ) -> dict[str, ExecutionResult]:
        semaphore = asyncio.Semaphore(self.max_concurrent)

        async def _bounded_run(name: str) -> ExecutionResult:
            async with semaphore:
                return await self._execute_agent_with_resources(
                    agent=agent_registry[name],
                    agent_name=name,
                    inputs=layer_inputs[name],
                    layer_number=layer.layer_number,
                    declared_req=dependency_graph.agents[name].resource_requirements,
                    tracker=tracker,
                )

        gathered = await asyncio.gather(
            *(_bounded_run(name) for name in layer.agents),
            return_exceptions=True,
        )

        layer_results: dict[str, ExecutionResult] = {}
        for name, outcome in zip(layer.agents, gathered, strict=True):
            if isinstance(outcome, BaseException):
                err = outcome if isinstance(outcome, Exception) else RuntimeError(str(outcome))
                layer_results[name] = ExecutionResult(
                    agent_name=name,
                    output=None,
                    success=False,
                    error=err,
                    layer_number=layer.layer_number,
                )
            else:
                layer_results[name] = outcome
        return layer_results

    async def _invoke_agent_callable(self, agent: Any, inputs: dict[str, Any]) -> Any:
        if hasattr(agent, "execute") and callable(agent.execute):
            raw = agent.execute(inputs)
        elif callable(agent):
            raw = agent(inputs)
        else:
            raise TypeError(f"Agent object {agent!r} is neither callable nor has execute()")
        return await raw if inspect.isawaitable(raw) else raw

    async def _execute_agent_with_resources(
        self,
        *,
        agent: Any,
        agent_name: str,
        inputs: dict[str, Any],
        layer_number: int,
        declared_req: ResourceRequirements,
        tracker: dict[str, int],
    ) -> ExecutionResult:
        # Prefer explicit requirements on agent object if present, else DAG AgentDefinition
        req = getattr(agent, "resource_requirements", None)
        effective_req = req if isinstance(req, ResourceRequirements) else declared_req

        acquired_req: ResourceRequirements | None = None
        started = time.monotonic()
        in_tracker = False
        try:
            acquired_req = await self.resource_manager.acquire(effective_req)
            started = time.monotonic()
            tracker["current"] += 1
            tracker["peak"] = max(tracker["peak"], tracker["current"])
            in_tracker = True

            logger.info("Executing agent %s (layer=%d)", agent_name, layer_number)
            output = await self._invoke_agent_callable(agent, inputs)
            completed = time.monotonic()
            return ExecutionResult(
                agent_name=agent_name,
                output=output,
                success=True,
                duration_seconds=completed - started,
                layer_number=layer_number,
                started_at=started,
                completed_at=completed,
            )
        except Exception as exc:
            completed = time.monotonic()
            logger.error("Agent %s failed after %.3fs: %s", agent_name, completed - started, exc)
            return ExecutionResult(
                agent_name=agent_name,
                output=None,
                success=False,
                error=exc,
                duration_seconds=completed - started,
                layer_number=layer_number,
                started_at=started,
                completed_at=completed,
            )
        finally:
            if in_tracker:
                tracker["current"] = max(0, tracker["current"] - 1)
            if acquired_req is not None:
                await self.resource_manager.release(acquired_req)

    # ------------------------------------------------------------------
    # Enhanced Workflow Engine stage-level API (W5-02 / L6-ENH)
    # ------------------------------------------------------------------

    def identify_independent_stages(self, stages: Sequence[Any]) -> list[list[Any]]:
        """Partition workflow ``Stage`` instances into topological layers of independent work."""
        from product_value_system.orchestrator.dynamic_stage_manager import DynamicStageManager

        return DynamicStageManager(list(stages)).get_execution_layers()

    async def _execute_parallel_instance(
        self,
        stages: Sequence[Any],
        context: Any,
        *,
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None = None,
    ) -> list[Any]:
        """Execute workflow stages concurrently honoring ``max_concurrency`` and ``fail_fast``."""
        stage_list = list(stages)
        with self._stage_lock:
            self.last_peak_concurrency = 0
            self.last_used_sequential_fallback = False
        if not stage_list:
            return []

        if not self.enabled:
            with self._stage_lock:
                self.last_used_sequential_fallback = True
            return await self._execute_stages_sequential(stage_list, context, stage_runner)

        try:
            if self.parallel_config.fail_fast:
                return await self._execute_stages_fail_fast(stage_list, context, stage_runner)
            return await self._execute_stages_isolated(stage_list, context, stage_runner)
        except Exception as exc:
            if not self.parallel_config.enable_graceful_degradation:
                raise
            logger.warning(
                "workflow.parallel.fallback error=%s; degrading gracefully to sequential mode",
                exc,
            )
            with self._stage_lock:
                self.last_used_sequential_fallback = True
            return await self._execute_stages_sequential(stage_list, context, stage_runner)

    execute_parallel = _ExecuteParallelDescriptor()

    async def _invoke_workflow_stage(
        self,
        stage: Any,
        context: Any,
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None,
        state: dict[str, int],
    ) -> Any:
        from product_value_system.orchestrator.workflow_result import WorkflowStageResult

        started_dt = datetime.now(UTC)
        started_mono = time.perf_counter()
        entered = False
        try:
            with self._stage_lock:
                state["current"] += 1
                state["peak"] = max(state["peak"], state["current"])
                self.last_peak_concurrency = max(self.last_peak_concurrency, state["peak"])
                entered = True
            coro = (
                stage_runner(stage, context) if stage_runner is not None else stage.execute(context)
            )
            timeout = self.parallel_config.timeout_seconds
            outcome = (
                await asyncio.wait_for(coro, timeout=timeout) if timeout is not None else await coro
            )
            if isinstance(outcome, WorkflowStageResult):
                return outcome
            return WorkflowStageResult(
                stage_name=str(getattr(stage, "name", "unknown")),
                output=outcome,
                succeeded=True,
                duration_seconds=time.perf_counter() - started_mono,
                started_at=started_dt,
                completed_at=datetime.now(UTC),
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            stage_name = str(getattr(stage, "name", "unknown"))
            logger.error("workflow.parallel.stage_failed stage=%s error=%s", stage_name, exc)
            failed = WorkflowStageResult(
                stage_name=stage_name,
                output=None,
                succeeded=False,
                failed=True,
                error=f"Parallel stage '{stage_name}' failed ({type(exc).__name__}): {exc}",
                exception_type=type(exc).__name__,
                duration_seconds=time.perf_counter() - started_mono,
                started_at=started_dt,
                completed_at=datetime.now(UTC),
            )
            if hasattr(context, "record_result"):
                context.record_result(failed)
            return failed
        finally:
            if entered:
                with self._stage_lock:
                    state["current"] = max(0, state["current"] - 1)

    async def _execute_stages_sequential(
        self,
        stages: list[Any],
        context: Any,
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None,
    ) -> list[Any]:
        state = {"current": 0, "peak": 0}
        results: list[Any] = []
        for stage in stages:
            res = await self._invoke_workflow_stage(stage, context, stage_runner, state)
            results.append(res)
            if res.failed and self.parallel_config.fail_fast:
                break
        return results

    async def _execute_stages_isolated(
        self,
        stages: list[Any],
        context: Any,
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None,
    ) -> list[Any]:
        semaphore = asyncio.Semaphore(self.parallel_config.max_concurrency)
        state = {"current": 0, "peak": 0}

        async def _bounded(stage: Any) -> Any:
            async with semaphore:
                return await self._invoke_workflow_stage(stage, context, stage_runner, state)

        gathered = await asyncio.gather(*(_bounded(stage) for stage in stages))
        with self._stage_lock:
            return list(gathered)

    async def _execute_stages_fail_fast(
        self,
        stages: list[Any],
        context: Any,
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None,
    ) -> list[Any]:
        from product_value_system.orchestrator.workflow_result import WorkflowStageResult

        semaphore = asyncio.Semaphore(self.parallel_config.max_concurrency)
        state = {"current": 0, "peak": 0}
        slots: list[Any] = [None] * len(stages)

        async def _bounded(stage: Any) -> Any:
            async with semaphore:
                return await self._invoke_workflow_stage(stage, context, stage_runner, state)

        tasks: dict[asyncio.Task[Any], tuple[int, Any]] = {
            asyncio.create_task(_bounded(stage)): (idx, stage) for idx, stage in enumerate(stages)
        }
        pending: set[asyncio.Task[Any]] = set(tasks.keys())
        triggered_by: str | None = None

        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for finished in done:
                idx, stage = tasks[finished]
                try:
                    res = finished.result()
                except Exception as exc:
                    res = WorkflowStageResult(
                        stage_name=str(getattr(stage, "name", f"stage-{idx}")),
                        succeeded=False,
                        failed=True,
                        error=str(exc),
                        exception_type=type(exc).__name__,
                    )
                slots[idx] = res
                if res.failed and triggered_by is None:
                    triggered_by = res.stage_name
            if triggered_by is not None and pending:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in pending:
                    idx, stage = tasks[task]
                    slots[idx] = WorkflowStageResult(
                        stage_name=str(getattr(stage, "name", f"stage-{idx}")),
                        succeeded=False,
                        failed=True,
                        error=f"Cancelled due to fail_fast after '{triggered_by}' failed",
                        exception_type="CancelledError",
                        metadata={"cancelled_by": triggered_by},
                    )
                pending.clear()

        with self._stage_lock:
            return slots

    async def fan_out_fan_in(
        self,
        fan_out_stages: Sequence[Any],
        aggregator: Callable[[list[Any]], Any],
        context: Any,
        *,
        name: str = "fan_out_fan_in",
        stage_runner: Callable[[Any, Any], Awaitable[Any]] | None = None,
    ) -> Any:
        """Execute ``fan_out_stages`` in parallel and aggregate results via ``aggregator``."""
        from product_value_system.orchestrator.workflow_result import WorkflowStageResult

        started_dt = datetime.now(UTC)
        started_mono = time.perf_counter()
        branch_results = await self.execute_parallel(
            fan_out_stages,
            context,
            stage_runner=stage_runner,
        )
        failed_names = [r.stage_name for r in branch_results if r.failed]
        try:
            raw = aggregator(branch_results)
            aggregated = await raw if inspect.isawaitable(raw) else raw
            result = WorkflowStageResult(
                stage_name=name,
                output=aggregated,
                succeeded=True,
                duration_seconds=time.perf_counter() - started_mono,
                started_at=started_dt,
                completed_at=datetime.now(UTC),
                metadata={
                    "fan_out_count": len(branch_results),
                    "failed_stages": failed_names,
                    "peak_concurrency": self.last_peak_concurrency,
                    "partial_failure": len(failed_names) > 0,
                },
            )
        except Exception as exc:
            result = WorkflowStageResult(
                stage_name=name,
                output=None,
                succeeded=False,
                failed=True,
                error=f"Fan-in aggregator '{name}' failed ({type(exc).__name__}): {exc}",
                exception_type=type(exc).__name__,
                duration_seconds=time.perf_counter() - started_mono,
                started_at=started_dt,
                completed_at=datetime.now(UTC),
                metadata={
                    "fan_out_count": len(branch_results),
                    "failed_stages": failed_names,
                },
            )
        if hasattr(context, "record_result"):
            context.record_result(result)
        return result
