"""Async checkpoint manager with pluggable storage, scheduling, and cleanup (W4-03 / ADR-008)."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from product_value_system.harness.serialization import (
    SerializationError,
    StateSerializer,
)
from product_value_system.harness.storage.base import (
    BaseStorage,
    StorageKeyNotFoundError,
    StoragePermissionError,
    StorageUnavailableError,
    retry_storage_op,
)

logger = logging.getLogger(__name__)

MAX_CHECKPOINT_BYTES_DEFAULT = 50 * 1024 * 1024  # 50 MiB (NFR-1.6)
TARGET_CHECKPOINT_BYTES_DEFAULT = 10 * 1024 * 1024  # 10 MiB warning threshold


class CheckpointError(Exception):
    """Base error raised by :class:`CheckpointManager`."""


class CheckpointNotFoundError(CheckpointError):
    """Raised when a requested checkpoint ID cannot be located in storage."""


class CheckpointCorruptedError(CheckpointError):
    """Raised when deserialization or SHA-256 integrity verification fails."""


@dataclass(slots=True)
class CheckpointMetadata:
    """Queryable metadata persisted alongside every serialized checkpoint blob."""

    checkpoint_id: str
    timestamp: datetime
    agent_type: str
    step_number: int
    state_hash: str
    success: bool
    size_bytes: int
    version: int = 1
    incremental: bool = False
    base_checkpoint_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CheckpointMetadata`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "checkpoint_id": self.checkpoint_id,
            "timestamp": self.timestamp.isoformat(),
            "agent_type": self.agent_type,
            "step_number": self.step_number,
            "state_hash": self.state_hash,
            "success": self.success,
            "size_bytes": self.size_bytes,
            "version": self.version,
            "incremental": self.incremental,
            "base_checkpoint_id": self.base_checkpoint_id,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, checkpoint_id: str, raw: Mapping[str, Any]) -> CheckpointMetadata:
        """Construct a ``CheckpointMetadata`` instance from a serialized dictionary.

        Args:
            checkpoint_id: Input value for checkpoint id.
            raw: Input value for raw.

        Returns:
            CheckpointMetadata: Computed result of ``from_dict``.
        """
        ts_raw = raw.get("timestamp")
        if isinstance(ts_raw, datetime):
            ts = ts_raw if ts_raw.tzinfo is not None else ts_raw.replace(tzinfo=UTC)
        elif isinstance(ts_raw, str):
            parsed = datetime.fromisoformat(ts_raw)
            ts = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        else:
            ts = datetime.now(UTC)
        extra_raw = raw.get("extra")
        return cls(
            checkpoint_id=str(raw.get("checkpoint_id") or checkpoint_id),
            timestamp=ts,
            agent_type=str(raw.get("agent_type", "unknown")),
            step_number=int(raw.get("step_number", 0)),
            state_hash=str(raw.get("state_hash", "")),
            success=bool(raw.get("success", True)),
            size_bytes=int(raw.get("size_bytes", 0)),
            version=int(raw.get("version", 1)),
            incremental=bool(raw.get("incremental", False)),
            base_checkpoint_id=(
                str(raw["base_checkpoint_id"]) if raw.get("base_checkpoint_id") else None
            ),
            extra=dict(extra_raw) if isinstance(extra_raw, Mapping) else {},
        )


class CheckpointStrategy(ABC):
    """Determines whether a checkpoint should be taken at a given execution point."""

    @abstractmethod
    def should_checkpoint(
        self,
        elapsed: float,
        step: int,
        event: str | None = None,
    ) -> bool:
        """Return ``True`` when a checkpoint trigger condition is satisfied."""


class TimeBasedStrategy(CheckpointStrategy):
    """Triggers a checkpoint once ``elapsed`` seconds reach ``interval_seconds``."""

    def __init__(self, interval_seconds: float = 300.0) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be > 0")
        self.interval_seconds = float(interval_seconds)

    def should_checkpoint(
        self,
        elapsed: float,
        step: int,
        event: str | None = None,
    ) -> bool:
        """Execute should checkpoint for ``TimeBasedStrategy``.

        Args:
            elapsed: Input value for elapsed.
            step: Input value for step.
            event: Input value for event.

        Returns:
            bool: Computed result of ``should_checkpoint``.
        """
        return elapsed >= self.interval_seconds


class StepBasedStrategy(CheckpointStrategy):
    """Triggers a checkpoint every ``step_interval`` positive steps."""

    def __init__(self, step_interval: int = 10) -> None:
        if step_interval < 1:
            raise ValueError("step_interval must be >= 1")
        self.step_interval = int(step_interval)

    def should_checkpoint(
        self,
        elapsed: float,
        step: int,
        event: str | None = None,
    ) -> bool:
        """Execute should checkpoint for ``StepBasedStrategy``.

        Args:
            elapsed: Input value for elapsed.
            step: Input value for step.
            event: Input value for event.

        Returns:
            bool: Computed result of ``should_checkpoint``.
        """
        return step > 0 and (step % self.step_interval == 0)


class EventBasedStrategy(CheckpointStrategy):
    """Triggers a checkpoint when a named lifecycle event occurs."""

    def __init__(self, events: Iterable[str] = ("tool_call_complete", "phase_transition")) -> None:
        self.events = frozenset(e.strip().lower() for e in events if e.strip())

    def should_checkpoint(
        self,
        elapsed: float,
        step: int,
        event: str | None = None,
    ) -> bool:
        """Execute should checkpoint for ``EventBasedStrategy``.

        Args:
            elapsed: Input value for elapsed.
            step: Input value for step.
            event: Input value for event.

        Returns:
            bool: Computed result of ``should_checkpoint``.
        """
        return event is not None and event.strip().lower() in self.events


class HybridStrategy(CheckpointStrategy):
    """Combines time, step, and optional lifecycle-event triggers (logical OR)."""

    def __init__(
        self,
        time_interval: float = 300.0,
        step_interval: int = 10,
        events: Iterable[str] | None = ("tool_call_complete", "phase_transition"),
    ) -> None:
        self.time_strategy = TimeBasedStrategy(time_interval)
        self.step_strategy = StepBasedStrategy(step_interval)
        self.event_strategy = EventBasedStrategy(events) if events is not None else None

    def should_checkpoint(
        self,
        elapsed: float,
        step: int,
        event: str | None = None,
    ) -> bool:
        """Execute should checkpoint for ``HybridStrategy``.

        Args:
            elapsed: Input value for elapsed.
            step: Input value for step.
            event: Input value for event.

        Returns:
            bool: Computed result of ``should_checkpoint``.
        """
        return (
            self.time_strategy.should_checkpoint(elapsed, step, event)
            or self.step_strategy.should_checkpoint(elapsed, step, event)
            or (
                self.event_strategy is not None
                and self.event_strategy.should_checkpoint(elapsed, step, event)
            )
        )


class CleanupPolicy(ABC):
    """Selects stale checkpoint IDs eligible for deletion during :meth:`cleanup`."""

    @abstractmethod
    def select_for_deletion(
        self,
        checkpoints: list[CheckpointMetadata],
        *,
        now: datetime | None = None,
    ) -> set[str]:
        """Return checkpoint IDs to remove given metadata sorted newest-first."""


class KeepRecentPolicy(CleanupPolicy):
    """Retains the ``keep`` most recent checkpoints and flags older entries."""

    def __init__(self, keep: int = 10) -> None:
        if keep < 0:
            raise ValueError("keep must be >= 0")
        self.keep = int(keep)

    def select_for_deletion(
        self,
        checkpoints: list[CheckpointMetadata],
        *,
        now: datetime | None = None,
    ) -> set[str]:
        """Execute select for deletion for ``KeepRecentPolicy``.

        Args:
            checkpoints: Input value for checkpoints.
            now: Input value for now.

        Returns:
            set[str]: Computed result of ``select_for_deletion``.
        """
        ordered = sorted(checkpoints, key=lambda c: (c.timestamp, c.version), reverse=True)
        return {cp.checkpoint_id for cp in ordered[self.keep :]}


class TTLPolicy(CleanupPolicy):
    """Flags checkpoints older than ``ttl_days`` (or explicit ``ttl_seconds``)."""

    def __init__(self, ttl_days: float = 7.0, *, ttl_seconds: float | None = None) -> None:
        if ttl_seconds is not None:
            if ttl_seconds <= 0:
                raise ValueError("ttl_seconds must be > 0")
            self.ttl = timedelta(seconds=float(ttl_seconds))
        else:
            if ttl_days <= 0:
                raise ValueError("ttl_days must be > 0")
            self.ttl = timedelta(days=float(ttl_days))

    def select_for_deletion(
        self,
        checkpoints: list[CheckpointMetadata],
        *,
        now: datetime | None = None,
    ) -> set[str]:
        """Execute select for deletion for ``TTLPolicy``.

        Args:
            checkpoints: Input value for checkpoints.
            now: Input value for now.

        Returns:
            set[str]: Computed result of ``select_for_deletion``.
        """
        ref = now or datetime.now(UTC)
        cutoff = ref - self.ttl
        return {cp.checkpoint_id for cp in checkpoints if cp.timestamp < cutoff}


class StorageQuotaPolicy(CleanupPolicy):
    """Evicts oldest checkpoints until cumulative stored size fits within ``max_storage_mb``."""

    def __init__(
        self,
        max_storage_mb: float = 1000.0,
        *,
        max_bytes: int | None = None,
    ) -> None:
        if max_bytes is not None:
            if max_bytes < 0:
                raise ValueError("max_bytes must be >= 0")
            self.max_bytes = int(max_bytes)
        else:
            if max_storage_mb < 0:
                raise ValueError("max_storage_mb must be >= 0")
            self.max_bytes = int(max_storage_mb * 1024 * 1024)

    def select_for_deletion(
        self,
        checkpoints: list[CheckpointMetadata],
        *,
        now: datetime | None = None,
    ) -> set[str]:
        """Execute select for deletion for ``StorageQuotaPolicy``.

        Args:
            checkpoints: Input value for checkpoints.
            now: Input value for now.

        Returns:
            set[str]: Computed result of ``select_for_deletion``.
        """
        ordered = sorted(checkpoints, key=lambda c: (c.timestamp, c.version), reverse=True)
        running = 0
        to_delete: set[str] = set()
        for cp in ordered:
            if running + cp.size_bytes <= self.max_bytes:
                running += cp.size_bytes
            else:
                to_delete.add(cp.checkpoint_id)
        return to_delete


class CompositeCleanupPolicy(CleanupPolicy):
    """Unions deletion candidates emitted by multiple child cleanup policies."""

    def __init__(self, policies: Iterable[CleanupPolicy]) -> None:
        self.policies = list(policies)

    def select_for_deletion(
        self,
        checkpoints: list[CheckpointMetadata],
        *,
        now: datetime | None = None,
    ) -> set[str]:
        """Execute select for deletion for ``CompositeCleanupPolicy``.

        Args:
            checkpoints: Input value for checkpoints.
            now: Input value for now.

        Returns:
            set[str]: Computed result of ``select_for_deletion``.
        """
        victims: set[str] = set()
        for policy in self.policies:
            victims.update(policy.select_for_deletion(checkpoints, now=now))
        return victims


class CheckpointManager:
    """Manages versioned, hash-verified agent checkpoints across pluggable storage backends."""

    def __init__(
        self,
        storage: BaseStorage,
        strategy: CheckpointStrategy | None = None,
        cleanup_policy: CleanupPolicy | None = None,
        *,
        serializer: StateSerializer | None = None,
        max_checkpoint_bytes: int = MAX_CHECKPOINT_BYTES_DEFAULT,
        enable_incremental: bool = False,
        max_retries: int = 3,
        retry_base_delay_seconds: float = 0.02,
        telemetry_client: Any | None = None,
    ) -> None:
        self.storage = storage
        self.strategy: CheckpointStrategy = strategy or HybridStrategy()
        self.cleanup_policy: CleanupPolicy = cleanup_policy or KeepRecentPolicy(keep=10)
        self.serializer = serializer or StateSerializer()
        self.max_checkpoint_bytes = int(max_checkpoint_bytes)
        self.enable_incremental = enable_incremental
        self.max_retries = max_retries
        self.retry_base_delay_seconds = retry_base_delay_seconds
        self.telemetry_client = telemetry_client

        self._lock = threading.RLock()
        self._version_counter = 0
        self._last_base_id_by_agent: dict[str, str] = {}
        self._last_base_state_by_agent: dict[str, dict[str, Any]] = {}

    def _emit_telemetry(self, name: str, value: float, extra: dict[str, Any]) -> None:
        if self.telemetry_client is None:
            return
        try:
            record_metric = getattr(self.telemetry_client, "record_metric", None)
            if callable(record_metric):
                record_metric(name, value, extra)
        except Exception as exc:
            logger.debug("checkpoint.telemetry_error name=%s error=%s", name, exc)

    def _next_version(self) -> int:
        with self._lock:
            self._version_counter += 1
            return self._version_counter

    async def save_checkpoint(
        self,
        state: dict[str, Any],
        metadata: Mapping[str, Any] | None = None,
        *,
        checkpoint_id: str | None = None,
    ) -> str:
        """Serialize and atomically persist ``state`` with integrity metadata."""
        meta_in = dict(metadata or {})
        agent_type = str(meta_in.get("agent_type", "agent"))
        step_number = int(meta_in.get("step_number", state.get("step", 0)))
        success = bool(meta_in.get("success", True))
        version = self._next_version()
        cp_id = checkpoint_id or f"cp_{agent_type}_s{step_number}_v{version}_{uuid4().hex[:8]}"

        base_id: str | None = None
        base_state: dict[str, Any] | None = None
        if self.enable_incremental:
            with self._lock:
                base_id = self._last_base_id_by_agent.get(agent_type)
                base_state = self._last_base_state_by_agent.get(agent_type)

        try:
            payload, state_hash = self.serializer.serialize(state, base_state=base_state)
        except SerializationError as exc:
            raise CheckpointError(f"Failed to serialize checkpoint '{cp_id}': {exc}") from exc

        size_bytes = len(payload)
        if size_bytes > self.max_checkpoint_bytes:
            raise CheckpointError(
                f"Checkpoint '{cp_id}' size ({size_bytes} bytes) exceeds "
                f"max_checkpoint_bytes ({self.max_checkpoint_bytes})."
            )
        if size_bytes > TARGET_CHECKPOINT_BYTES_DEFAULT:
            logger.warning(
                "checkpoint.large_payload checkpoint_id=%s size_bytes=%d",
                cp_id,
                size_bytes,
            )

        known_keys = {"agent_type", "step_number", "success", "timestamp", "version", "state_hash"}
        extra = {k: v for k, v in meta_in.items() if k not in known_keys}
        ts = meta_in.get("timestamp")
        timestamp = ts if isinstance(ts, datetime) else datetime.now(UTC)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)

        cp_meta = CheckpointMetadata(
            checkpoint_id=cp_id,
            timestamp=timestamp,
            agent_type=agent_type,
            step_number=step_number,
            state_hash=state_hash,
            success=success,
            size_bytes=size_bytes,
            version=version,
            incremental=base_id is not None,
            base_checkpoint_id=base_id,
            extra=extra,
        )

        try:
            await retry_storage_op(
                lambda: self.storage.save(cp_id, payload, cp_meta.to_dict()),
                storage_type=self.storage.storage_type,
                operation="save_checkpoint",
                max_retries=self.max_retries,
                base_delay_seconds=self.retry_base_delay_seconds,
            )
        except (StorageUnavailableError, StoragePermissionError) as exc:
            self._emit_telemetry(
                "harness.checkpoint.save_error",
                1.0,
                {"checkpoint_id": cp_id, "agent_type": agent_type, "error": str(exc)},
            )
            try:
                await self.storage.delete(cp_id)
            except Exception:
                pass
            raise CheckpointError(f"Failed to persist checkpoint '{cp_id}': {exc}") from exc

        if self.enable_incremental and base_id is None:
            # Snapshot decoded clean copy as anchor for subsequent incremental checkpoints.
            anchor = self.serializer.deserialize(payload, expected_hash=state_hash)
            with self._lock:
                self._last_base_id_by_agent[agent_type] = cp_id
                self._last_base_state_by_agent[agent_type] = anchor

        self._emit_telemetry(
            "harness.checkpoint.saved",
            float(size_bytes),
            {"checkpoint_id": cp_id, "agent_type": agent_type, "step": step_number},
        )
        return cp_id

    async def load_checkpoint_with_metadata(
        self,
        checkpoint_id: str,
    ) -> tuple[dict[str, Any], CheckpointMetadata]:
        """Restore checkpoint state and parsed metadata after SHA-256 verification."""
        try:
            payload, raw_meta = await self.storage.load(checkpoint_id)
        except StorageKeyNotFoundError as exc:
            raise CheckpointNotFoundError(f"Checkpoint not found: {checkpoint_id!r}") from exc
        except Exception as exc:
            raise CheckpointError(f"Failed to load checkpoint '{checkpoint_id}': {exc}") from exc

        if not isinstance(raw_meta, Mapping):
            raise CheckpointCorruptedError(
                f"Checkpoint '{checkpoint_id}' has malformed metadata payload."
            )

        meta = CheckpointMetadata.from_dict(checkpoint_id, raw_meta)
        base_state: dict[str, Any] | None = None
        if meta.incremental:
            if not meta.base_checkpoint_id:
                raise CheckpointCorruptedError(
                    f"Incremental checkpoint '{checkpoint_id}' lacks base_checkpoint_id."
                )
            if meta.base_checkpoint_id == checkpoint_id:
                raise CheckpointCorruptedError(
                    f"Incremental checkpoint '{checkpoint_id}' references itself."
                )
            try:
                base_state, _ = await self.load_checkpoint_with_metadata(meta.base_checkpoint_id)
            except CheckpointNotFoundError as exc:
                raise CheckpointCorruptedError(
                    f"Base checkpoint '{meta.base_checkpoint_id}' missing for '{checkpoint_id}'."
                ) from exc

        try:
            state = self.serializer.deserialize(
                payload,
                expected_hash=meta.state_hash or None,
                base_state=base_state,
            )
        except SerializationError as exc:
            self._emit_telemetry(
                "harness.checkpoint.corrupted",
                1.0,
                {"checkpoint_id": checkpoint_id, "error": str(exc)},
            )
            raise CheckpointCorruptedError(
                f"Checkpoint '{checkpoint_id}' failed integrity check: {exc}"
            ) from exc

        return state, meta

    async def load_checkpoint(self, checkpoint_id: str) -> dict[str, Any]:
        """Restore and return the verified state dict for ``checkpoint_id``."""
        state, _ = await self.load_checkpoint_with_metadata(checkpoint_id)
        return state

    async def list_checkpoints(
        self,
        agent_type: str | None = None,
        since: datetime | None = None,
        status: bool | None = None,
    ) -> list[CheckpointMetadata]:
        """List stored checkpoints filtered optionally by agent type, timestamp, and status."""
        keys = await self.storage.list()
        since_norm = since
        if since_norm is not None and since_norm.tzinfo is None:
            since_norm = since_norm.replace(tzinfo=UTC)

        items: list[CheckpointMetadata] = []
        for key in keys:
            try:
                data, raw_meta = await self.storage.load(key)
            except StorageKeyNotFoundError:
                continue
            meta = CheckpointMetadata.from_dict(key, raw_meta)
            if meta.size_bytes == 0 and data:
                meta.size_bytes = len(data)
            if agent_type is not None and meta.agent_type != agent_type:
                continue
            if since_norm is not None and meta.timestamp < since_norm:
                continue
            if status is not None and meta.success is not status:
                continue
            items.append(meta)

        items.sort(key=lambda c: (c.timestamp, c.version), reverse=True)
        return items

    async def delete_checkpoint(self, checkpoint_id: str) -> bool:
        """Delete a single checkpoint by ID, returning ``True`` when it existed."""
        removed = await self.storage.delete(checkpoint_id)
        if removed:
            with self._lock:
                for agent, base_id in list(self._last_base_id_by_agent.items()):
                    if base_id == checkpoint_id:
                        self._last_base_id_by_agent.pop(agent, None)
                        self._last_base_state_by_agent.pop(agent, None)
        return removed

    async def cleanup(self, *, now: datetime | None = None) -> int:
        """Apply ``cleanup_policy`` while protecting active incremental base checkpoints."""
        checkpoints = await self.list_checkpoints()
        victims = self.cleanup_policy.select_for_deletion(checkpoints, now=now)
        if not victims:
            return 0

        retained = [cp for cp in checkpoints if cp.checkpoint_id not in victims]
        protected_bases = {cp.base_checkpoint_id for cp in retained if cp.base_checkpoint_id}
        victims.difference_update(protected_bases)

        deleted = 0
        for cp_id in sorted(victims):
            if await self.delete_checkpoint(cp_id):
                deleted += 1
        return deleted

    def should_checkpoint(
        self,
        elapsed_time: float,
        step_number: int,
        event: str | None = None,
    ) -> bool:
        """Return ``True`` if the configured strategy triggers at this point."""
        return self.strategy.should_checkpoint(elapsed_time, step_number, event)

    async def health_check(self) -> bool:
        """Delegate liveness check to the underlying storage backend."""
        return await self.storage.health_check()


EnhancedCheckpointManager = CheckpointManager

__all__ = [
    "CheckpointCorruptedError",
    "CheckpointError",
    "CheckpointManager",
    "CheckpointMetadata",
    "CheckpointNotFoundError",
    "CheckpointStrategy",
    "CleanupPolicy",
    "CompositeCleanupPolicy",
    "EnhancedCheckpointManager",
    "EventBasedStrategy",
    "HybridStrategy",
    "KeepRecentPolicy",
    "MAX_CHECKPOINT_BYTES_DEFAULT",
    "StepBasedStrategy",
    "StorageQuotaPolicy",
    "TTLPolicy",
    "TimeBasedStrategy",
]
