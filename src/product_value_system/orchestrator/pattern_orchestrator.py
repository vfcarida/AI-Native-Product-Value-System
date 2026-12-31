"""Unified orchestrator coordinating cognitive reasoning patterns with fallback (W4-02)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
)
from product_value_system.agents.patterns.pattern_selector import (
    PatternRecommendation,
    PatternSelector,
    normalize_pattern_name,
)
from product_value_system.agents.patterns.react_pattern import ReActPattern
from product_value_system.agents.patterns.reflexion_pattern import (
    AttemptVerifier,
    ReflexionPattern,
)
from product_value_system.agents.patterns.tree_of_thoughts import TreeOfThoughtsPattern
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

logger = logging.getLogger(__name__)


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"Expected mapping or config model, got {type(value).__name__}")


def _build_pattern_config(section: Mapping[str, Any], default_timeout: float) -> PatternConfig:
    data = dict(section)
    data.pop("enabled", None)
    data.setdefault("timeout_seconds", default_timeout)
    if "no_progress_steps" in data and "stop_on_no_progress_steps" not in data:
        data["stop_on_no_progress_steps"] = data.pop("no_progress_steps")
    allowed = set(PatternConfig.__dataclass_fields__.keys())
    filtered = {k: v for k, v in data.items() if k in allowed and v is not None}
    return PatternConfig(**filtered)


def _error_result(
    *,
    task: str,
    pattern_name: str,
    error_message: str,
    started_at: datetime,
    elapsed_ms: float,
    metadata: dict[str, Any],
) -> PatternResult:
    step = TrajectoryStep(
        timestamp=datetime.now(UTC),
        step_number=1,
        observation=f"Executing pattern '{pattern_name}' for task.",
        thought="Pattern execution aborted due to runtime error or timeout.",
        action="orchestrator_error",
        action_input={"pattern": pattern_name},
        result=None,
        duration_ms=round(elapsed_ms, 3),
        error=error_message,
        is_tool_call=False,
    )
    trajectory = Trajectory(
        steps=[step],
        metadata={
            "task": task,
            "agent_type": f"pattern:{pattern_name}",
            "pattern_name": pattern_name,
            "start_time": started_at,
            "end_time": datetime.now(UTC),
            "total_duration": round(elapsed_ms, 3),
            "success": False,
            "error_message": error_message,
        },
    )
    merged_meta = {
        "steps_taken": 1,
        "tokens_used": 0,
        "latency_ms": round(elapsed_ms, 3),
        "pattern_name": pattern_name,
        **metadata,
    }
    return PatternResult(
        output="",
        success=False,
        trajectory=trajectory,
        metadata=merged_meta,
        pattern_name=pattern_name,
        error_message=error_message,
    )


class PatternOrchestrator:
    """Routes tasks across registered reasoning patterns with timeout and fallback protection."""

    def __init__(
        self,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config: Mapping[str, Any] | Any | None = None,
        *,
        selector: PatternSelector | None = None,
        recorder: Any | None = None,
        verifier: AttemptVerifier | None = None,
    ) -> None:
        self.llm_adapter = llm_adapter
        self.tool_adapter = tool_adapter
        self.recorder = recorder
        self.verifier = verifier

        raw_cfg = _as_dict(config)
        orch_cfg = _as_dict(raw_cfg.get("orchestrator"))
        selector_cfg = _as_dict(raw_cfg.get("pattern_selector"))
        patterns_cfg = _as_dict(raw_cfg.get("patterns"))

        self.default_timeout_seconds = float(orch_cfg.get("timeout_seconds", 300.0))
        self.enable_fallback = bool(orch_cfg.get("enable_fallback", True))
        self.fallback_pattern = normalize_pattern_name(
            str(orch_cfg.get("fallback_pattern", "react"))
        )
        self.enable_trajectory_recording = bool(orch_cfg.get("enable_trajectory_recording", True))

        self.selector = selector or PatternSelector(
            default_pattern=str(selector_cfg.get("default_pattern", "react")),
            confidence_threshold=float(selector_cfg.get("confidence_threshold", 0.5)),
            low_confidence_warn_threshold=float(
                selector_cfg.get("low_confidence_warn_threshold", 0.3)
            ),
        )

        self.patterns: dict[str, BasePattern] = {}
        self.enabled_patterns: dict[str, bool] = {}
        self._register_patterns(patterns_cfg)

    @classmethod
    def from_config(
        cls,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config_path: str | Path = "config/patterns.yaml",
        *,
        recorder: Any | None = None,
        verifier: AttemptVerifier | None = None,
    ) -> PatternOrchestrator:
        """Instantiate an orchestrator validated strictly against ``PatternsConfigFile``."""
        from product_value_system.contracts.config_schemas import (
            PatternsConfigFile,
            validate_config_file,
        )

        validated = validate_config_file(config_path, PatternsConfigFile)
        return cls(
            llm_adapter=llm_adapter,
            tool_adapter=tool_adapter,
            config=validated,
            recorder=recorder,
            verifier=verifier,
        )

    def _register_patterns(self, patterns_cfg: Mapping[str, Any]) -> None:
        react_raw = _as_dict(patterns_cfg.get("react"))
        reflexion_raw = _as_dict(patterns_cfg.get("reflexion"))
        tot_raw = _as_dict(patterns_cfg.get("tree_of_thoughts"))

        react_cfg = _build_pattern_config(react_raw, self.default_timeout_seconds)
        reflexion_cfg = _build_pattern_config(reflexion_raw, self.default_timeout_seconds)
        tot_cfg = _build_pattern_config(tot_raw, self.default_timeout_seconds)

        self.register_pattern(
            "react",
            ReActPattern(
                self.llm_adapter,
                self.tool_adapter,
                react_cfg,
                recorder=self.recorder,
            ),
            enabled=bool(react_raw.get("enabled", True)),
        )
        self.register_pattern(
            "reflexion",
            ReflexionPattern(
                self.llm_adapter,
                self.tool_adapter,
                reflexion_cfg,
                recorder=self.recorder,
                verifier=self.verifier,
            ),
            enabled=bool(reflexion_raw.get("enabled", True)),
        )
        self.register_pattern(
            "tree_of_thoughts",
            TreeOfThoughtsPattern(
                self.llm_adapter,
                self.tool_adapter,
                tot_cfg,
                search_strategy=tot_cfg.search_strategy,
                recorder=self.recorder,
            ),
            enabled=bool(tot_raw.get("enabled", True)),
        )

    def register_pattern(
        self,
        name: str,
        pattern: BasePattern,
        *,
        enabled: bool = True,
    ) -> None:
        """Register or replace a reasoning pattern implementation at runtime."""
        canonical = normalize_pattern_name(name)
        if not canonical:
            raise ValueError("Pattern name must be non-empty")
        self.patterns[canonical] = pattern
        self.enabled_patterns[canonical] = enabled

    def list_patterns(self, *, include_disabled: bool = False) -> list[str]:
        """Return sorted canonical names of registered patterns."""
        if include_disabled:
            return sorted(self.patterns.keys())
        return sorted(name for name in self.patterns if self.enabled_patterns.get(name, True))

    async def _run_with_timeout(
        self,
        pattern_name: str,
        pattern_impl: BasePattern,
        task: str,
        context: dict[str, Any],
        timeout_seconds: float,
    ) -> PatternResult:
        cm: Any = nullcontext()
        if self.enable_trajectory_recording:
            from product_value_system.orchestrator.trajectory_recorder import (
                TrajectoryRecorder,
                get_active_recorder,
            )

            active = self.recorder or get_active_recorder()
            if active is None:
                recorder = TrajectoryRecorder(enabled=True)
                cm = recorder.capture_trajectory(task, f"pattern:{pattern_name}")
            elif self.recorder is not None and not getattr(self.recorder, "is_recording", False):
                cm = self.recorder.capture_trajectory(task, f"pattern:{pattern_name}")

        async with cm:
            return await asyncio.wait_for(
                pattern_impl.execute(task, context),
                timeout=timeout_seconds,
            )

    async def _resolve_target_pattern(
        self, task: str, requested: str, exec_ctx: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        recommendation: PatternRecommendation | None = None
        selection_latency_ms = 0.0
        auto_selected = requested == "auto"

        if auto_selected:
            sel_t0 = time.perf_counter()
            try:
                recommendation = await self.selector.select(task, exec_ctx)
                resolved = normalize_pattern_name(recommendation.pattern_name)
            except Exception as exc:
                logger.warning(
                    "pattern_orchestrator.selector_failed error=%s fallback=%s",
                    exc,
                    self.fallback_pattern,
                )
                resolved = self.fallback_pattern
                recommendation = PatternRecommendation(
                    pattern_name=resolved,
                    confidence=0.0,
                    reasoning=(
                        f"Selector raised {type(exc).__name__}: {exc}; fell back to {resolved}."
                    ),
                    defaulted=True,
                )
            selection_latency_ms = (time.perf_counter() - sel_t0) * 1000.0
            if not self.enabled_patterns.get(resolved, True) and self.enable_fallback:
                logger.info(
                    "pattern_orchestrator.disabled_selection selected=%s fallback=%s",
                    resolved,
                    self.fallback_pattern,
                )
                resolved = self.fallback_pattern
        else:
            resolved = normalize_pattern_name(requested)
            if resolved not in self.patterns:
                available = ", ".join(self.list_patterns(include_disabled=True))
                raise ValueError(
                    f"Unknown reasoning pattern {requested!r}. Registered patterns: {available}."
                )
            if not self.enabled_patterns.get(resolved, True):
                raise ValueError(f"Reasoning pattern {resolved!r} is disabled in configuration.")

        if resolved not in self.patterns:
            raise ValueError(f"Resolved reasoning pattern {resolved!r} is not registered.")

        routing_meta: dict[str, Any] = {
            "requested_pattern": requested,
            "selected_pattern": resolved,
            "auto_selected": auto_selected,
            "selector_confidence": recommendation.confidence if recommendation else 1.0,
            "selector_reasoning": (
                recommendation.reasoning
                if recommendation
                else f"Explicitly requested pattern '{resolved}'."
            ),
            "selection_latency_ms": round(selection_latency_ms, 3),
            "fallback_used": False,
        }
        return resolved, routing_meta

    async def _run_fallback_pattern(
        self,
        *,
        task: str,
        resolved: str,
        primary_error: str,
        exec_ctx: dict[str, Any],
        timeout_override: Any,
        routing_meta: dict[str, Any],
        started_at: datetime,
        started_mono: float,
    ) -> PatternResult:
        can_fallback = (
            self.enable_fallback
            and resolved != self.fallback_pattern
            and self.fallback_pattern in self.patterns
            and self.enabled_patterns.get(self.fallback_pattern, True)
        )
        if not can_fallback:
            return _error_result(
                task=task,
                pattern_name=resolved,
                error_message=primary_error,
                started_at=started_at,
                elapsed_ms=(time.perf_counter() - started_mono) * 1000.0,
                metadata=routing_meta,
            )

        fallback_impl = self.patterns[self.fallback_pattern]
        fb_timeout = (
            float(timeout_override)
            if timeout_override is not None
            else min(self.default_timeout_seconds, fallback_impl.config.timeout_seconds)
        )
        fallback_meta = {
            **routing_meta,
            "fallback_used": True,
            "fallback_pattern": self.fallback_pattern,
            "primary_pattern": resolved,
            "primary_error": primary_error,
        }
        try:
            fb_result = await self._run_with_timeout(
                self.fallback_pattern, fallback_impl, task, exec_ctx, fb_timeout
            )
            fb_result.metadata.update(fallback_meta)
            fb_result.trajectory.metadata["fallback_used"] = True
            fb_result.trajectory.metadata["primary_error"] = primary_error
            return fb_result
        except Exception as fb_exc:
            combined_err = (
                f"{primary_error}; fallback '{self.fallback_pattern}' also failed "
                f"({type(fb_exc).__name__}: {fb_exc})"
            )
            return _error_result(
                task=task,
                pattern_name=self.fallback_pattern,
                error_message=combined_err,
                started_at=started_at,
                elapsed_ms=(time.perf_counter() - started_mono) * 1000.0,
                metadata=fallback_meta,
            )

    async def execute(
        self,
        task: str,
        pattern: str = "auto",
        context: dict[str, Any] | None = None,
    ) -> PatternResult:
        """Execute ``task`` using either automatic pattern selection or an explicit pattern."""
        exec_ctx = dict(context or {})
        requested = pattern.strip().lower()
        started_at = datetime.now(UTC)
        started_mono = time.perf_counter()

        resolved, routing_meta = await self._resolve_target_pattern(task, requested, exec_ctx)
        primary_impl = self.patterns[resolved]
        timeout_override = exec_ctx.get("timeout_seconds")
        timeout_seconds = (
            float(timeout_override)
            if timeout_override is not None
            else min(self.default_timeout_seconds, primary_impl.config.timeout_seconds)
        )

        try:
            result = await self._run_with_timeout(
                resolved, primary_impl, task, exec_ctx, timeout_seconds
            )
            result.metadata.update(routing_meta)
            result.trajectory.metadata.setdefault("selected_pattern", resolved)
            result.trajectory.metadata["fallback_used"] = False
            return result
        except Exception as exc:
            err_kind = "TimeoutError" if isinstance(exc, TimeoutError) else type(exc).__name__
            primary_error = (
                f"Pattern '{resolved}' timed out after {timeout_seconds:.2f}s"
                if isinstance(exc, TimeoutError)
                else f"Pattern '{resolved}' raised {err_kind}: {exc}"
            )
            logger.warning("pattern_orchestrator.execution_failed %s", primary_error)
            return await self._run_fallback_pattern(
                task=task,
                resolved=resolved,
                primary_error=primary_error,
                exec_ctx=exec_ctx,
                timeout_override=timeout_override,
                routing_meta=routing_meta,
                started_at=started_at,
                started_mono=started_mono,
            )


__all__ = ["PatternOrchestrator"]
