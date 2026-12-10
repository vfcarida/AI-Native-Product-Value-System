"""
Async-safe ``ContextVar`` trajectory capture middleware (W4-01).

Opt-in via ``ENABLE_TRAJECTORY_CAPTURE=true`` (default: OFF for zero overhead when
disabled). Supports concurrent agent executions sharing one recorder instance without
cross-talk, partial trajectory recovery on interruption, lightweight regex secret
redaction, and optional compact JSONL persistence with graceful error degradation.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Self
from uuid import uuid4

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

logger = logging.getLogger(__name__)

_SECRET_REDACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(bearer\s+)[a-z0-9._\-]{12,}"),
    re.compile(r"\b(sk-[a-zA-Z0-9_\-]{16,})\b"),
    re.compile(r"\b(ghp_[a-zA-Z0-9]{20,})\b"),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(
        r"(?i)((?:api[_-]?key|password|passwd|secret|token)\s*[:=]\s*['\"]?)([^\s'\",;]{8,})"
    ),
)
_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def is_trajectory_capture_enabled(explicit: bool | None = None) -> bool:
    """Return capture toggle state, defaulting to ``False`` (``ENABLE_TRAJECTORY_CAPTURE``)."""
    if explicit is not None:
        return bool(explicit)
    raw = os.getenv("ENABLE_TRAJECTORY_CAPTURE", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _redact_text(text: str) -> str:
    masked = text
    for pattern in _SECRET_REDACTION_PATTERNS:
        if pattern.groups >= 2:
            masked = pattern.sub(r"\1[REDACTED]", masked)
        else:
            masked = pattern.sub("[REDACTED]", masked)
    return masked


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    return value


@dataclass
class _CaptureState:
    trajectory_id: str
    task: str
    agent_type: str
    started_at: datetime
    started_mono: float
    metadata: dict[str, Any] = field(default_factory=dict)
    steps: list[TrajectoryStep] = field(default_factory=list)
    capture_errors: list[str] = field(default_factory=list)
    finalized: bool = False


_active_recorder: ContextVar[TrajectoryRecorder | None] = ContextVar(
    "pvs_active_trajectory_recorder",
    default=None,
)


def get_active_recorder() -> TrajectoryRecorder | None:
    """Return the active ``TrajectoryRecorder`` bound to the current async context, if any."""
    return _active_recorder.get()


class TrajectoryRecorder:
    """Context-local middleware capturing observation -> thought -> action -> result traces."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        storage_type: Literal["memory", "file"] = "memory",
        storage_path: Path | str = Path("data/trajectories"),
        max_size_mb: float = 1000.0,
        max_history: int = 500,
        redact_secrets: bool = True,
    ) -> None:
        self._explicit_enabled = enabled
        self.storage_type = storage_type
        self.storage_path = Path(storage_path)
        self.max_size_bytes = max(1, int(max_size_mb * 1024 * 1024))
        self.redact_secrets = redact_secrets
        self._state_var: ContextVar[_CaptureState | None] = ContextVar(
            f"pvs_traj_state_{id(self)}",
            default=None,
        )
        self._lock = threading.Lock()
        self.completed_trajectories: deque[Trajectory] = deque(maxlen=max(1, int(max_history)))
        self.last_trajectory: Trajectory | None = None

    @property
    def enabled(self) -> bool:
        """Effective opt-in capture status (explicit flag overrides env variable)."""
        return is_trajectory_capture_enabled(self._explicit_enabled)

    def _new_state(
        self,
        task: str,
        agent_type: str,
        metadata: dict[str, Any] | None,
    ) -> _CaptureState:
        safe_task = _redact_text(task) if self.redact_secrets else task
        extra = dict(metadata) if metadata else {}
        return _CaptureState(
            trajectory_id=str(extra.pop("trajectory_id", uuid4())),
            task=safe_task,
            agent_type=agent_type,
            started_at=datetime.now(UTC),
            started_mono=time.perf_counter(),
            metadata=extra,
        )

    def record_step_sync(
        self,
        observation: str,
        thought: str,
        action: str,
        action_input: dict[str, Any] | None = None,
        result: Any = None,
        *,
        duration_ms: float = 0.0,
        error: Exception | str | None = None,
    ) -> TrajectoryStep | None:
        """Record one ReAct cycle synchronously; swallows internal errors to protect agents."""
        state = self._state_var.get()
        if state is None or state.finalized:
            return None
        try:
            obs = _redact_text(observation) if self.redact_secrets else observation
            tht = _redact_text(thought) if self.redact_secrets else thought
            raw_in = dict(action_input) if action_input is not None else {}
            safe_in = _redact_value(raw_in) if self.redact_secrets else raw_in
            safe_res = _redact_value(result) if self.redact_secrets else result
            err_str: str | None = None
            if error is not None:
                raw_err = (
                    f"{type(error).__name__}: {error}"
                    if isinstance(error, Exception)
                    else str(error)
                )
                err_str = _redact_text(raw_err) if self.redact_secrets else raw_err
            step = TrajectoryStep(
                timestamp=datetime.now(UTC),
                step_number=len(state.steps) + 1,
                observation=obs,
                thought=tht,
                action=action,
                action_input=safe_in,
                result=safe_res,
                duration_ms=max(0.0, float(duration_ms)),
                error=err_str,
            )
            state.steps.append(step)
            return step
        except Exception as exc:
            msg = f"Failed to record trajectory step: {exc}"
            logger.warning(msg)
            state.capture_errors.append(msg)
            return None

    async def record_step(
        self,
        observation: str,
        thought: str,
        action: str,
        action_input: dict[str, Any] | None = None,
        result: Any = None,
        *,
        duration_ms: float = 0.0,
        error: Exception | str | None = None,
    ) -> TrajectoryStep | None:
        """Async wrapper recording a single ReAct step into the active async context."""
        return self.record_step_sync(
            observation=observation,
            thought=thought,
            action=action,
            action_input=action_input,
            result=result,
            duration_ms=duration_ms,
            error=error,
        )

    def _persist_if_configured(self, trajectory: Trajectory) -> None:
        if self.storage_type != "file":
            return
        try:
            self.storage_path.mkdir(parents=True, exist_ok=True)
            current_bytes = sum(
                f.stat().st_size for f in self.storage_path.glob("*.jsonl") if f.is_file()
            )
            encoded = (trajectory.to_jsonl() + "\n").encode("utf-8")
            if current_bytes + len(encoded) > self.max_size_bytes:
                msg = (
                    f"Trajectory storage cap ({self.max_size_bytes} bytes) reached; "
                    "skipping disk persistence."
                )
                logger.error(msg)
                trajectory.capture_errors.append(msg)
                return
            safe_agent = _SAFE_SEGMENT_RE.sub("_", trajectory.agent_type).strip("_") or "agent"
            safe_id = _SAFE_SEGMENT_RE.sub("_", trajectory.trajectory_id).strip("_") or "trace"
            target = self.storage_path / f"{safe_agent}-{safe_id}.jsonl"
            target.write_bytes(encoded)
        except OSError as exc:
            msg = f"Trajectory persistence failed: {exc}"
            logger.error(msg)
            trajectory.capture_errors.append(msg)

    def finalize_sync(
        self,
        success: bool = True,
        error_message: str | None = None,
    ) -> Trajectory:
        """Close the active capture state, optionally persist to disk, and return ``Trajectory``."""
        state = self._state_var.get()
        if state is None:
            return Trajectory(
                steps=[],
                metadata={"task": "", "agent_type": "unknown", "success": success},
            )
        state.finalized = True
        ended_at = datetime.now(UTC)
        elapsed_ms = round((time.perf_counter() - state.started_mono) * 1000.0, 3)
        safe_err = (
            _redact_text(error_message)
            if (error_message is not None and self.redact_secrets)
            else error_message
        )
        metadata: dict[str, Any] = {
            **state.metadata,
            "trajectory_id": state.trajectory_id,
            "task": state.task,
            "agent_type": state.agent_type,
            "start_time": state.started_at,
            "end_time": ended_at,
            "total_duration": elapsed_ms,
            "success": bool(success),
            "error_message": safe_err,
        }
        trajectory = Trajectory(
            steps=list(state.steps),
            metadata=metadata,
            capture_errors=list(state.capture_errors),
        )
        self._persist_if_configured(trajectory)
        with self._lock:
            self.completed_trajectories.append(trajectory)
            self.last_trajectory = trajectory
        return trajectory

    async def finalize(
        self,
        success: bool = True,
        error_message: str | None = None,
    ) -> Trajectory:
        """Async wrapper finalizing the active context trajectory."""
        return self.finalize_sync(success=success, error_message=error_message)

    @asynccontextmanager
    async def capture_trajectory(
        self,
        task: str,
        agent_type: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> AsyncIterator[Self]:
        """Bind an isolated trajectory context for the duration of an async agent run."""
        if not self.enabled:
            yield self
            return
        state = self._new_state(task, agent_type, metadata)
        state_token = self._state_var.set(state)
        rec_token = _active_recorder.set(self)
        try:
            yield self
        except BaseException as exc:
            if not state.finalized:
                state.capture_errors.append(f"Capture interrupted by {type(exc).__name__}: {exc}")
                self.finalize_sync(success=False, error_message=str(exc))
            raise
        finally:
            if not state.finalized:
                self.finalize_sync(success=True)
            _active_recorder.reset(rec_token)
            self._state_var.reset(state_token)

    @contextmanager
    def capture_trajectory_sync(
        self,
        task: str,
        agent_type: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[Self]:
        """Synchronous counterpart to ``capture_trajectory``."""
        if not self.enabled:
            yield self
            return
        state = self._new_state(task, agent_type, metadata)
        state_token = self._state_var.set(state)
        rec_token = _active_recorder.set(self)
        try:
            yield self
        except BaseException as exc:
            if not state.finalized:
                state.capture_errors.append(f"Capture interrupted by {type(exc).__name__}: {exc}")
                self.finalize_sync(success=False, error_message=str(exc))
            raise
        finally:
            if not state.finalized:
                self.finalize_sync(success=True)
            _active_recorder.reset(rec_token)
            self._state_var.reset(state_token)


__all__ = ["TrajectoryRecorder", "get_active_recorder", "is_trajectory_capture_enabled"]
