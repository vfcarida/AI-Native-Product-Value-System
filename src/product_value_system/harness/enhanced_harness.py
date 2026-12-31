"""Enhanced agent execution harness with checkpointing, memory, and quality tracking (W4-03).

Adapts ADR-008 to the actual repository structure alongside legacy ``harness/harness.py``:
existing ``Harness`` callers experience zero overhead and zero breaking API changes while
long-running workflows opt into ``EnhancedAgentLoop``.
"""

from __future__ import annotations

import copy
import inspect
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    CheckpointStrategy,
    CleanupPolicy,
    CompositeCleanupPolicy,
    EventBasedStrategy,
    HybridStrategy,
    KeepRecentPolicy,
    StepBasedStrategy,
    StorageQuotaPolicy,
    TimeBasedStrategy,
    TTLPolicy,
)
from product_value_system.harness.memory_manager import (
    MemoryBudget,
    MemoryManager,
    SummarizerFn,
    build_pruning_strategy,
    get_tokenizer,
)
from product_value_system.harness.quality_tracker import (
    PVSMetricsTelemetryAdapter,
    QualityAlert,
    QualityMetrics,
    QualityThresholds,
    QualityTracker,
)
from product_value_system.harness.serialization import StateSerializer
from product_value_system.harness.storage.base import BaseStorage, StorageUnavailableError
from product_value_system.harness.storage.memory_storage import InMemoryStorage
from product_value_system.harness.storage.redis_storage import RedisStorage
from product_value_system.harness.storage.sqlite_storage import SQLiteStorage

logger = logging.getLogger(__name__)

_STEPS_HINT_RE = re.compile(r"\b(\d{1,3})\s+steps?\b", re.I)


@dataclass(slots=True)
class StepOutcome:
    """Normalized record yielded by a ``StepExecutor`` invocation."""

    thought: str
    action: str
    result: Any
    success: bool = True
    done: bool = False
    message: str | None = None
    role: str = "assistant"
    message_metadata: dict[str, Any] = field(default_factory=dict)
    event: str | None = None
    tokens_used: int = 0
    useful_tokens: int | None = None
    state_patch: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def coerce(cls, raw: StepOutcome | Mapping[str, Any]) -> StepOutcome:
        """Execute coerce for ``StepOutcome``.

        Args:
            raw: Input value for raw.

        Returns:
            StepOutcome: Computed result of ``coerce``.
        """
        if isinstance(raw, StepOutcome):
            return raw
        return cls(
            thought=str(raw.get("thought", "")),
            action=str(raw.get("action", "step")),
            result=raw.get("result"),
            success=bool(raw.get("success", True)),
            done=bool(raw.get("done", False)),
            message=str(raw["message"]) if raw.get("message") is not None else None,
            role=str(raw.get("role", "assistant")),
            message_metadata=dict(raw.get("message_metadata") or {}),
            event=str(raw["event"]) if raw.get("event") is not None else None,
            tokens_used=int(raw.get("tokens_used", 0)),
            useful_tokens=(
                int(raw["useful_tokens"]) if raw.get("useful_tokens") is not None else None
            ),
            state_patch=dict(raw.get("state_patch") or {}),
        )


StepExecutor = Callable[
    [str, int, dict[str, Any], dict[str, Any]],
    StepOutcome | Mapping[str, Any] | Any,
]


@dataclass(slots=True)
class EnhancedExecutionResult:
    """Structured execution report returned by :meth:`EnhancedAgentLoop.run`."""

    output: Any
    success: bool
    total_steps: int
    checkpoints_created: int
    memory_prunes: int
    quality_alerts: list[QualityAlert]
    final_quality: QualityMetrics
    execution_time: float
    degradation_events: list[str] = field(default_factory=list)
    checkpoint_ids: list[str] = field(default_factory=list)
    stopped_early: bool = False
    resumed_from: str | None = None
    final_state: dict[str, Any] = field(default_factory=dict)
    context_tokens: int = 0
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``EnhancedExecutionResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "output": self.output,
            "success": self.success,
            "total_steps": self.total_steps,
            "checkpoints_created": self.checkpoints_created,
            "memory_prunes": self.memory_prunes,
            "quality_alerts": [a.to_dict() for a in self.quality_alerts],
            "final_quality": self.final_quality.to_dict(),
            "execution_time": round(self.execution_time, 6),
            "degradation_events": list(self.degradation_events),
            "checkpoint_ids": list(self.checkpoint_ids),
            "stopped_early": self.stopped_early,
            "resumed_from": self.resumed_from,
            "context_tokens": self.context_tokens,
            "error_message": self.error_message,
        }


def _default_step_executor(
    task: str,
    step_number: int,
    state: dict[str, Any],
    _context_snapshot: dict[str, Any],
) -> StepOutcome:
    target_steps = int(state.get("target_steps", 10))
    done = step_number >= target_steps
    progress = round((step_number / max(1, target_steps)) * 100.0, 2)
    payload = {
        "step": step_number,
        "task": task,
        "progress": progress,
        "status": "completed" if done else "in_progress",
    }
    return StepOutcome(
        thought=(
            f"Step {step_number}/{target_steps}: analyze evidence and verify progress "
            f"for task '{task[:60]}' so that state remains consistent."
        ),
        action="finalize" if done else f"execute_step_{step_number}",
        result=payload,
        success=True,
        done=done,
        message=(f"Step {step_number} processed '{task[:80]}' with verified progress={progress}%."),
        event="phase_transition" if done else None,
        state_patch={"last_completed_step": step_number, "progress": progress},
    )


def _as_mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"Expected mapping or config model, got {type(value).__name__}")


def _build_storage(cfg: Mapping[str, Any], redis_client: Any | None) -> BaseStorage:
    kind = str(cfg.get("type", "sqlite")).strip().lower()
    if kind == "memory":
        return InMemoryStorage()
    if kind == "sqlite":
        return SQLiteStorage(db_path=str(cfg.get("path", "data/checkpoints/agent_checkpoints.db")))
    if kind == "redis":
        ttl = cfg.get("default_ttl_seconds")
        return RedisStorage(
            redis_url=str(cfg.get("redis_url", "redis://localhost:6379/0")),
            client=redis_client,
            key_prefix=str(cfg.get("key_prefix", "pvs:checkpoint:")),
            default_ttl_seconds=int(ttl) if ttl is not None else None,
        )
    raise ValueError(f"Unsupported checkpoint storage type: {kind!r}")


def _build_strategy(cfg: Mapping[str, Any]) -> CheckpointStrategy:
    kind = str(cfg.get("type", "hybrid")).strip().lower()
    time_s = float(cfg.get("time_interval_seconds", 300.0))
    step_n = int(cfg.get("step_interval", 10))
    events = list(cfg.get("checkpoint_on_events") or ("tool_call_complete", "phase_transition"))
    if kind == "time":
        return TimeBasedStrategy(interval_seconds=time_s)
    if kind == "step":
        return StepBasedStrategy(step_interval=step_n)
    if kind == "event":
        return EventBasedStrategy(events=events)
    if kind == "hybrid":
        return HybridStrategy(time_interval=time_s, step_interval=step_n, events=events)
    raise ValueError(f"Unsupported checkpoint strategy type: {kind!r}")


def _build_cleanup(cfg: Mapping[str, Any]) -> CleanupPolicy:
    kind = str(cfg.get("policy", "keep_recent_and_quota")).strip().lower()
    keep = int(cfg.get("keep_recent", 10))
    ttl_days = float(cfg.get("ttl_days", 7.0))
    max_mb = float(cfg.get("max_storage_mb", 1000.0))
    if kind == "keep_recent":
        return KeepRecentPolicy(keep=keep)
    if kind == "ttl":
        return TTLPolicy(ttl_days=ttl_days)
    if kind == "quota":
        return StorageQuotaPolicy(max_storage_mb=max_mb)
    if kind == "keep_recent_and_quota":
        return CompositeCleanupPolicy(
            [KeepRecentPolicy(keep=keep), StorageQuotaPolicy(max_storage_mb=max_mb)]
        )
    if kind == "all":
        return CompositeCleanupPolicy(
            [
                KeepRecentPolicy(keep=keep),
                TTLPolicy(ttl_days=ttl_days),
                StorageQuotaPolicy(max_storage_mb=max_mb),
            ]
        )
    raise ValueError(f"Unsupported checkpoint cleanup policy: {kind!r}")


class EnhancedAgentLoop:
    """Stateful harness unifying checkpoint/restore, memory pruning, and quality alerts."""

    def __init__(
        self,
        agent_type: str = "agent",
        checkpoint_manager: CheckpointManager | None = None,
        memory_manager: MemoryManager | None = None,
        quality_tracker: QualityTracker | None = None,
        enable_graceful_degradation: bool = True,
        *,
        step_executor: StepExecutor | None = None,
        max_steps: int = 10,
        check_interval_steps: int = 1,
        stop_on_early_stop: bool = False,
        telemetry_client: Any | None = None,
        conditional_state_machine: Any | None = None,
        policy_engine: Any | None = None,
        tool_registry: Any | None = None,
        context_manager: Any | None = None,
        model_gateway: Any | None = None,
        require_policy_authorization: bool = True,
    ) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        if check_interval_steps < 1:
            raise ValueError("check_interval_steps must be >= 1")
        self.agent_type = agent_type
        self.checkpoint_manager = checkpoint_manager
        self.memory_manager = memory_manager
        self.quality_tracker = quality_tracker
        self.enable_graceful_degradation = enable_graceful_degradation
        self.step_executor: StepExecutor = step_executor or _default_step_executor
        self.max_steps = int(max_steps)
        self.check_interval_steps = int(check_interval_steps)
        self.stop_on_early_stop = stop_on_early_stop
        self.telemetry_client = telemetry_client
        self.conditional_state_machine = conditional_state_machine
        self._policy_engine = policy_engine
        self._tool_registry = tool_registry
        self.context_manager = context_manager
        self.model_gateway = model_gateway
        self.require_policy_authorization = require_policy_authorization
        self._quality_failures = 0

    def _ensure_tool_registry(self) -> Any:
        """Lazily initialize Cedar-governed ``ToolRegistry`` for mandatory tool authorization."""
        if self._tool_registry is None:
            from product_value_system.harness.tools import ToolRegistry
            from product_value_system.policy.engine import PolicyEngine

            engine = self._policy_engine or PolicyEngine()
            self._policy_engine = engine
            self._tool_registry = ToolRegistry(engine)
        return self._tool_registry

    def register_tool(self, tool: Any) -> None:
        """Register a tool on the Cedar-governed tool registry."""
        self._ensure_tool_registry().register(tool)

    def authorize_tool(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Evaluate Cedar policy authorization for a tool invocation."""
        registry = self._ensure_tool_registry()
        return registry.authorize_call(
            agent_name=self.agent_type,
            tool_name=tool_name,
            parameters=parameters,
            context=context or {},
        )

    async def execute_tool(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a registered tool with mandatory Cedar ``PolicyEngine`` enforcement."""
        registry = self._ensure_tool_registry()
        return await registry.execute(
            agent_name=self.agent_type,
            tool_name=tool_name,
            parameters=parameters,
            context=context or {},
        )

    @classmethod
    def from_harness(cls, harness: Any, **kwargs: Any) -> EnhancedAgentLoop:
        """Construct an ``EnhancedAgentLoop`` sharing policy, tools, gateway, and memory."""
        return cls(
            agent_type=getattr(harness.context, "agent_name", "agent") or "agent",
            checkpoint_manager=getattr(harness, "enhanced_checkpoint_manager", None),
            memory_manager=getattr(harness, "memory_manager", None),
            quality_tracker=getattr(harness, "quality_tracker", None),
            policy_engine=getattr(harness.tools, "policy_engine", None),
            tool_registry=getattr(harness, "tools", None),
            context_manager=getattr(harness, "context_manager", None),
            model_gateway=getattr(harness, "model_gateway", None),
            **kwargs,
        )

    def _record_degradation(self, events: list[str], component: str, exc: Exception) -> None:
        msg = f"{component} degraded ({type(exc).__name__}): {exc}"
        events.append(msg)
        logger.warning("enhanced_harness.degradation agent=%s %s", self.agent_type, msg)
        if self.telemetry_client is not None:
            try:
                fn = getattr(self.telemetry_client, "record_event", None)
                if callable(fn):
                    fn(
                        "harness.degradation",
                        {"agent_type": self.agent_type, "component": component, "error": str(exc)},
                    )
            except Exception:
                pass

    async def initialize(self) -> bool:
        """Verify storage backend connectivity early when checkpointing is enabled (EH-4.3)."""
        if self.checkpoint_manager is None:
            return True
        healthy = await self.checkpoint_manager.health_check()
        if not healthy:
            raise StorageUnavailableError(
                f"[{self.checkpoint_manager.storage.storage_type}] "
                "Storage backend failed initialization health check."
            )
        return True

    def _build_checkpoint_envelope(
        self,
        *,
        task: str,
        step_number: int,
        state: dict[str, Any],
        history: list[dict[str, Any]],
        unmanaged_messages: list[dict[str, Any]],
        last_output: Any,
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "task": task,
            "agent_type": self.agent_type,
            "step_number": step_number,
            "user_state": copy.deepcopy(state),
            "history": copy.deepcopy(history),
            "last_output": copy.deepcopy(last_output),
        }
        if self.memory_manager is not None:
            envelope["memory_state"] = self.memory_manager.to_state()
        else:
            envelope["unmanaged_messages"] = copy.deepcopy(unmanaged_messages)
        if self.quality_tracker is not None:
            envelope["quality_state"] = self.quality_tracker.to_state()
        return envelope

    async def save_manual_checkpoint(
        self,
        state: dict[str, Any],
        *,
        step_number: int = 0,
        success: bool = True,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> str:
        """Explicitly persist ``state`` via the attached :class:`CheckpointManager`."""
        if self.checkpoint_manager is None:
            raise RuntimeError("CheckpointManager is not enabled on this EnhancedAgentLoop.")
        meta = {
            "agent_type": self.agent_type,
            "step_number": step_number,
            "success": success,
            **dict(extra_metadata or {}),
        }
        return await self.checkpoint_manager.save_checkpoint(state, meta)

    async def _ingest_message(
        self,
        role: str,
        content: str,
        metadata: dict[str, Any],
        task: str,
        unmanaged_messages: list[dict[str, Any]],
        degradation_events: list[str],
    ) -> None:
        if self.memory_manager is None:
            unmanaged_messages.append(
                {"role": role, "content": content, "metadata": dict(metadata)}
            )
            return
        try:
            await self.memory_manager.add_message(role, content, metadata, current_task=task)
        except Exception as exc:
            if not self.enable_graceful_degradation:
                raise
            self._record_degradation(degradation_events, "memory", exc)
            try:
                self.memory_manager.truncate_fallback()
            except Exception:
                pass

    def _resolve_target_steps(self, task: str, ctx: Mapping[str, Any]) -> int:
        if "max_steps" in ctx:
            return max(1, int(ctx["max_steps"]))
        if self.step_executor is _default_step_executor:
            match = _STEPS_HINT_RE.search(task)
            if match:
                return max(1, min(500, int(match.group(1))))
        return self.max_steps

    async def _restore_from_checkpoint(
        self,
        task: str,
        context: dict[str, Any] | None,
        resume_from: str,
    ) -> tuple[str, int, int, dict[str, Any], list[dict[str, Any]], Any, list[dict[str, Any]], int]:
        """Restore execution state, memory, and quality tracker from a saved checkpoint."""
        if self.checkpoint_manager is None:
            raise RuntimeError("Cannot resume without a configured CheckpointManager.")
        restored = await self.checkpoint_manager.load_checkpoint(resume_from)
        active_task = str(restored.get("task") or task)
        start_step = int(restored.get("step_number", 0))
        state = dict(restored.get("user_state") or {})
        history = list(restored.get("history") or [])
        last_output = restored.get("last_output")
        unmanaged_messages: list[dict[str, Any]] = []
        initial_prunes = self.memory_manager.get_stats().prune_count if self.memory_manager else 0

        if self.memory_manager is not None and "memory_state" in restored:
            self.memory_manager.load_state(restored["memory_state"])
            initial_prunes = self.memory_manager.get_stats().prune_count
        elif "unmanaged_messages" in restored:
            unmanaged_messages = list(restored["unmanaged_messages"])
        if self.quality_tracker is not None and "quality_state" in restored:
            self.quality_tracker.load_state(restored["quality_state"])

        target_steps = int(state.get("target_steps", self.max_steps))
        if context:
            state.update(copy.deepcopy(context))
            if "max_steps" in context:
                target_steps = max(1, int(context["max_steps"]))
                state["target_steps"] = target_steps
        return (
            active_task,
            start_step,
            target_steps,
            state,
            history,
            last_output,
            unmanaged_messages,
            initial_prunes,
        )

    async def _fetch_step_context(
        self,
        active_task: str,
        unmanaged_messages: list[dict[str, Any]],
        degradation_events: list[str],
    ) -> dict[str, Any]:
        """Retrieve memory context snapshot with graceful degradation on backend errors."""
        if self.memory_manager is None:
            return {"working_memory": unmanaged_messages}
        try:
            return await self.memory_manager.get_context(active_task)
        except Exception as exc:
            if not self.enable_graceful_degradation:
                raise
            self._record_degradation(degradation_events, "memory", exc)
            return {"working_memory": [], "semantic_memory": []}

    async def _evaluate_step_quality(
        self,
        step_number: int,
        outcome: StepOutcome,
        target_steps: int,
        alerts_seen: list[QualityAlert],
        degradation_events: list[str],
    ) -> tuple[bool, str | None]:
        """Track step quality metrics and return ``(stopped_early, error_message)``."""
        if self.quality_tracker is None or self.quality_tracker.disabled:
            return False, None
        if step_number % self.check_interval_steps != 0:
            return False, None
        try:
            await self.quality_tracker.track_step(
                step_number=step_number,
                thought=outcome.thought,
                action=outcome.action,
                result=outcome.result,
                success=outcome.success,
                tokens_used=outcome.tokens_used,
                useful_tokens=outcome.useful_tokens,
                expected_steps=target_steps,
            )
            step_alerts = await self.quality_tracker.check_quality_alerts()
            alerts_seen.extend(step_alerts)
            self._quality_failures = 0
            if self.stop_on_early_stop and self.quality_tracker.should_stop_early():
                return True, "Stopped early due to sustained low execution quality."
            return False, None
        except Exception as exc:
            if not self.enable_graceful_degradation:
                raise
            self._quality_failures += 1
            self._record_degradation(degradation_events, "quality_tracker", exc)
            if self._quality_failures >= self.quality_tracker.max_consecutive_failures:
                self.quality_tracker.disabled = True
            return False, None

    async def _maybe_save_checkpoint(
        self,
        *,
        active_task: str,
        step_number: int,
        outcome: StepOutcome,
        state: dict[str, Any],
        history: list[dict[str, Any]],
        unmanaged_messages: list[dict[str, Any]],
        last_output: Any,
        last_cp_mono: float,
        checkpoint_ids: list[str],
        degradation_events: list[str],
    ) -> float:
        """Persist a checkpoint when trigger policy matches; return updated monotonic timestamp."""
        if self.checkpoint_manager is None:
            return last_cp_mono
        elapsed_since_cp = time.perf_counter() - last_cp_mono
        if not self.checkpoint_manager.should_checkpoint(
            elapsed_time=elapsed_since_cp,
            step_number=step_number,
            event=outcome.event,
        ):
            return last_cp_mono

        envelope = self._build_checkpoint_envelope(
            task=active_task,
            step_number=step_number,
            state=state,
            history=history,
            unmanaged_messages=unmanaged_messages,
            last_output=last_output,
        )
        try:
            cp_id = await self.checkpoint_manager.save_checkpoint(
                envelope,
                {
                    "agent_type": self.agent_type,
                    "step_number": step_number,
                    "success": outcome.success,
                },
            )
            checkpoint_ids.append(cp_id)
            return time.perf_counter()
        except Exception as exc:
            if not self.enable_graceful_degradation:
                raise
            self._record_degradation(degradation_events, "checkpoint", exc)
            return last_cp_mono

    def _finalize_execution_result(
        self,
        *,
        started_mono: float,
        last_output: Any,
        overall_success: bool,
        stopped_early: bool,
        steps_executed: int,
        checkpoint_ids: list[str],
        initial_prunes: int,
        alerts_seen: list[QualityAlert],
        degradation_events: list[str],
        resume_from: str | None,
        state: dict[str, Any],
        unmanaged_messages: list[dict[str, Any]],
        error_message: str | None,
    ) -> EnhancedExecutionResult:
        """Assemble the final ``EnhancedExecutionResult`` with quality and memory stats."""
        elapsed = time.perf_counter() - started_mono
        final_quality = (
            self.quality_tracker.get_current_metrics()
            if self.quality_tracker is not None
            else QualityTracker().get_current_metrics()
        )
        if self.memory_manager is not None:
            stats = self.memory_manager.get_stats()
            prunes_delta = max(0, stats.prune_count - initial_prunes)
            context_tokens = stats.total_tokens
        else:
            prunes_delta = 0
            context_tokens = sum(max(1, (len(m["content"]) + 3) // 4) for m in unmanaged_messages)

        final_state = copy.deepcopy(state)
        if unmanaged_messages:
            final_state["_unmanaged_messages"] = unmanaged_messages

        return EnhancedExecutionResult(
            output=last_output,
            success=overall_success and not stopped_early,
            total_steps=steps_executed,
            checkpoints_created=len(checkpoint_ids),
            memory_prunes=prunes_delta,
            quality_alerts=alerts_seen,
            final_quality=final_quality,
            execution_time=elapsed,
            degradation_events=degradation_events,
            checkpoint_ids=checkpoint_ids,
            stopped_early=stopped_early,
            resumed_from=resume_from,
            final_state=final_state,
            context_tokens=context_tokens,
            error_message=error_message,
        )

    async def _init_execution_state(
        self,
        task: str,
        context: dict[str, Any] | None,
        resume_from: str | None,
        degradation_events: list[str],
    ) -> tuple[str, int, int, dict[str, Any], list[dict[str, Any]], Any, list[dict[str, Any]], int]:
        """Initialize fresh or checkpoint-restored run state."""
        if resume_from is not None:
            return await self._restore_from_checkpoint(task, context, resume_from)

        state = copy.deepcopy(context) if context else {}
        target_steps = self._resolve_target_steps(task, state)
        state.setdefault("target_steps", target_steps)
        unmanaged_messages: list[dict[str, Any]] = []
        initial_prunes = self.memory_manager.get_stats().prune_count if self.memory_manager else 0
        if self.memory_manager is not None or state.get("track_unmanaged_messages"):
            await self._ingest_message(
                "user",
                task,
                {"importance": "high"},
                task,
                unmanaged_messages,
                degradation_events,
            )
        return task, 0, target_steps, state, [], None, unmanaged_messages, initial_prunes

    async def _run_step_body(
        self,
        *,
        active_task: str,
        step_number: int,
        state: dict[str, Any],
        history: list[dict[str, Any]],
        unmanaged_messages: list[dict[str, Any]],
        degradation_events: list[str],
    ) -> StepOutcome:
        """Execute a single step, patch state, update history, and ingest step output."""
        ctx_snapshot = await self._fetch_step_context(
            active_task, unmanaged_messages, degradation_events
        )
        raw_outcome = self.step_executor(active_task, step_number, state, ctx_snapshot)
        if inspect.isawaitable(raw_outcome):
            raw_outcome = await raw_outcome
        outcome = StepOutcome.coerce(raw_outcome)

        if outcome.state_patch:
            state.update(copy.deepcopy(outcome.state_patch))
        history.append({"step": step_number, "action": outcome.action, "success": outcome.success})

        msg_text = outcome.message if outcome.message is not None else str(outcome.result or "")
        if msg_text and (
            self.memory_manager is not None or state.get("track_unmanaged_messages")
        ):
            await self._ingest_message(
                outcome.role,
                msg_text,
                outcome.message_metadata,
                active_task,
                unmanaged_messages,
                degradation_events,
            )
        return outcome

    async def run(
        self,
        task: str,
        context: dict[str, Any] | None = None,
        resume_from: str | None = None,
    ) -> EnhancedExecutionResult:
        """Execute (or resume) a stateful agent workflow with optional enhanced controls."""
        started_mono = time.perf_counter()
        last_cp_mono = started_mono
        degradation_events: list[str] = []
        checkpoint_ids: list[str] = []
        alerts_seen: list[QualityAlert] = []

        (
            active_task,
            start_step,
            target_steps,
            state,
            history,
            last_output,
            unmanaged_messages,
            initial_prunes,
        ) = await self._init_execution_state(task, context, resume_from, degradation_events)

        if self.quality_tracker is not None:
            self.quality_tracker.expected_total_steps = max(1, target_steps)

        steps_executed = 0
        overall_success = True
        stopped_early = False
        error_message: str | None = None

        for step_number in range(start_step + 1, target_steps + 1):
            outcome = await self._run_step_body(
                active_task=active_task,
                step_number=step_number,
                state=state,
                history=history,
                unmanaged_messages=unmanaged_messages,
                degradation_events=degradation_events,
            )
            steps_executed += 1
            last_output = outcome.result
            overall_success = overall_success and outcome.success

            step_stop, step_err = await self._evaluate_step_quality(
                step_number, outcome, target_steps, alerts_seen, degradation_events
            )
            if step_stop:
                stopped_early = True
                error_message = step_err

            last_cp_mono = await self._maybe_save_checkpoint(
                active_task=active_task,
                step_number=step_number,
                outcome=outcome,
                state=state,
                history=history,
                unmanaged_messages=unmanaged_messages,
                last_output=last_output,
                last_cp_mono=last_cp_mono,
                checkpoint_ids=checkpoint_ids,
                degradation_events=degradation_events,
            )
            if outcome.done or stopped_early:
                break

        return self._finalize_execution_result(
            started_mono=started_mono,
            last_output=last_output,
            overall_success=overall_success,
            stopped_early=stopped_early,
            steps_executed=steps_executed,
            checkpoint_ids=checkpoint_ids,
            initial_prunes=initial_prunes,
            alerts_seen=alerts_seen,
            degradation_events=degradation_events,
            resume_from=resume_from,
            state=state,
            unmanaged_messages=unmanaged_messages,
            error_message=error_message,
        )

    async def resume(
        self,
        checkpoint_id: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> EnhancedExecutionResult:
        """Convenience wrapper resuming execution from ``checkpoint_id``."""
        return await self.run(task="", context=context, resume_from=checkpoint_id)

    @classmethod
    def from_config(
        cls,
        config_path: str | Path = "config/enhanced_harness.yaml",
        *,
        agent_type: str = "agent",
        step_executor: StepExecutor | None = None,
        summarizer: SummarizerFn | None = None,
        telemetry_client: Any | None = None,
        redis_client: Any | None = None,
        max_steps: int = 10,
    ) -> EnhancedAgentLoop:
        """Construct an :class:`EnhancedAgentLoop` validated strictly by Pydantic config schema."""
        from product_value_system.contracts.config_schemas import (
            EnhancedHarnessConfigFile,
            validate_config_file,
        )

        validated = validate_config_file(config_path, EnhancedHarnessConfigFile)
        root = _as_mapping(validated).get("enhanced_harness", {})
        if not root.get("enabled", True):
            return cls(agent_type=agent_type, step_executor=step_executor, max_steps=max_steps)

        sink = telemetry_client
        q_cfg = _as_mapping(root.get("quality"))
        if sink is None and q_cfg.get("telemetry_enabled", True):
            sink = PVSMetricsTelemetryAdapter()

        cp_manager: CheckpointManager | None = None
        cp_cfg = _as_mapping(root.get("checkpoint"))
        if cp_cfg.get("enabled", True):
            storage = _build_storage(_as_mapping(cp_cfg.get("storage")), redis_client=redis_client)
            strategy = _build_strategy(_as_mapping(cp_cfg.get("strategy")))
            cleanup = _build_cleanup(_as_mapping(cp_cfg.get("cleanup")))
            ser_cfg = _as_mapping(cp_cfg.get("serialization"))
            fmt = cast(Literal["messagepack", "json"], str(ser_cfg.get("format", "messagepack")))
            comp = cast(Literal["auto", "always", "never"], str(ser_cfg.get("compression", "auto")))
            serializer = StateSerializer(fmt=fmt, compression=comp)
            cp_manager = CheckpointManager(
                storage=storage,
                strategy=strategy,
                cleanup_policy=cleanup,
                serializer=serializer,
                enable_incremental=bool(ser_cfg.get("incremental", False)),
                telemetry_client=sink,
            )

        mem_manager: MemoryManager | None = None
        mem_cfg = _as_mapping(root.get("memory"))
        if mem_cfg.get("enabled", True):
            b_cfg = _as_mapping(mem_cfg.get("budget"))
            p_cfg = _as_mapping(mem_cfg.get("pruning"))
            budget = MemoryBudget(
                max_working_tokens=int(b_cfg.get("max_working_tokens", 4000)),
                max_semantic_tokens=int(b_cfg.get("max_semantic_tokens", 2000)),
                max_system_tokens=int(b_cfg.get("max_system_tokens", 2000)),
                total_max_tokens=int(b_cfg.get("total_max_tokens", 8000)),
                max_working_messages=int(b_cfg.get("max_working_messages", 20)),
            )
            mem_manager = MemoryManager(
                budget=budget,
                pruning_strategy=build_pruning_strategy(
                    str(p_cfg.get("strategy", "relevance_and_recency"))
                ),
                tokenizer=get_tokenizer(str(mem_cfg.get("tokenizer", "simple_char_estimate"))),
                prune_threshold=float(p_cfg.get("prune_threshold", 0.9)),
                summarization_enabled=bool(p_cfg.get("summarization_enabled", True)),
                summarizer=summarizer,
            )

        q_tracker: QualityTracker | None = None
        check_interval = 1
        if q_cfg.get("enabled", True):
            t_cfg = _as_mapping(q_cfg.get("thresholds"))
            thresholds = QualityThresholds(
                acceptable_task_progress=float(t_cfg.get("acceptable_task_progress", 20.0)),
                acceptable_reasoning_quality=float(t_cfg.get("acceptable_reasoning_quality", 50.0)),
                acceptable_action_success_rate=float(
                    t_cfg.get("acceptable_action_success_rate", 0.5)
                ),
                degradation_window=int(t_cfg.get("degradation_window", 5)),
                degradation_drop_percent=float(t_cfg.get("degradation_drop_percent", 20.0)),
                early_stop_quality=float(t_cfg.get("early_stop_quality", 30.0)),
                early_stop_consecutive_steps=int(t_cfg.get("early_stop_consecutive_steps", 10)),
            )
            q_tracker = QualityTracker(
                thresholds=thresholds,
                window_size=int(q_cfg.get("window_size", 5)),
                telemetry_client=sink if q_cfg.get("telemetry_enabled", True) else None,
                expected_total_steps=max_steps,
                agent_type=agent_type,
            )
            check_interval = int(q_cfg.get("check_interval_steps", 1))

        return cls(
            agent_type=agent_type,
            checkpoint_manager=cp_manager,
            memory_manager=mem_manager,
            quality_tracker=q_tracker,
            enable_graceful_degradation=bool(root.get("graceful_degradation", True)),
            step_executor=step_executor,
            max_steps=max_steps,
            check_interval_steps=check_interval,
            stop_on_early_stop=bool(q_cfg.get("stop_on_early_stop", False)),
            telemetry_client=sink,
        )

    async def execute_with_saga(
        self,
        saga_id: str,
        steps: Any,
        *,
        coordinator: Any | None = None,
        timeout_per_step: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        """Optionally execute a sequence of workflow steps under a managed saga (W5-01)."""
        from product_value_system.core.saga_hook import get_saga_runner

        merged_metadata = {"agent_type": self.agent_type, **dict(metadata or {})}
        runner = get_saga_runner()
        if runner is not None:
            return await runner(
                saga_id,
                steps,
                coordinator=coordinator,
                telemetry_client=self.telemetry_client,
                timeout_per_step=timeout_per_step,
                metadata=merged_metadata,
            )
        if coordinator is not None and hasattr(coordinator, "execute_saga"):
            return await coordinator.execute_saga(
                saga_id,
                steps,
                timeout_per_step=timeout_per_step,
                metadata=merged_metadata,
            )
        raise RuntimeError(
            "No SagaCoordinator registered. Import product_value_system.orchestrator."
            "saga_coordinator or pass an explicit coordinator instance."
        )

    async def execute_conditional_workflow(
        self,
        input_data: dict[str, Any] | None = None,
        *,
        state_machine: Any | None = None,
        variables: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a :class:`ConditionalStateMachine` workflow from this agent loop (W8-06).

        Args:
            input_data: Initial input payload passed to :class:`WorkflowContext`.
            state_machine: Explicit :class:`ConditionalStateMachine` instance;
                defaults to ``self.conditional_state_machine``.
            variables: Optional initial workflow variables.

        Returns:
            WorkflowResult: Execution result including executed/skipped traces.

        Raises:
            ValueError: If neither ``state_machine`` nor
                ``self.conditional_state_machine`` is configured.
        """
        from product_value_system.core.workflow_context import WorkflowContext

        machine = state_machine or self.conditional_state_machine
        if machine is None:
            raise ValueError(
                "No ConditionalStateMachine configured; pass state_machine=... or set "
                "conditional_state_machine on EnhancedAgentLoop."
            )
        ctx = WorkflowContext(
            input_data=dict(input_data or {}),
            variables=dict(variables or {}),
            metadata={"agent_type": self.agent_type},
        )
        return await machine.execute(ctx)


EnhancedHarness = EnhancedAgentLoop

__all__ = [
    "EnhancedAgentLoop",
    "EnhancedExecutionResult",
    "EnhancedHarness",
    "StepExecutor",
    "StepOutcome",
]
