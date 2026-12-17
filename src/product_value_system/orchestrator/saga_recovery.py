"""Startup and manual crash-recovery manager for incomplete and zombie sagas (W5-01)."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from product_value_system.orchestrator.saga_coordinator import SagaCoordinator
from product_value_system.orchestrator.saga_persistence import SagaHistory, SagaPersistence
from product_value_system.orchestrator.saga_state_machine import (
    RecoveryStrategy,
    SagaState,
    SagaStep,
    StepStatus,
)

logger = logging.getLogger(__name__)

_PERMANENT_ERROR_TOKENS = (
    "valueerror",
    "typeerror",
    "keyerror",
    "permissionerror",
    "unauthorized",
    "forbidden",
    "invalid",
    "validation",
    "permanent",
)


@dataclass(slots=True)
class RecoveryResult:
    """Outcome summary returned for each recovered or intervened saga."""

    saga_id: str
    strategy: RecoveryStrategy
    status: SagaState
    recovered: bool
    action_taken: str
    compensated_steps: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True, slots=True)
class RecoveryMetrics:
    """Immutable counters capturing automated and manual saga recovery behavior."""

    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    zombies_detected: int = 0
    forward_recoveries: int = 0
    backward_recoveries: int = 0
    manual_interventions: int = 0

    @property
    def failure_rate(self) -> float:
        """Return the failure rate attribute for ``RecoveryMetrics``.

        Returns:
            float: Computed result of ``failure_rate``.
        """
        return (self.failed / self.attempted) if self.attempted > 0 else 0.0


class SagaRecovery:
    """Discovers incomplete sagas after crashes and executes bounded recovery actions."""

    def __init__(
        self,
        coordinator: SagaCoordinator,
        persistence: SagaPersistence | None = None,
        *,
        zombie_timeout_hours: float = 24.0,
        concurrency: int = 10,
        default_strategy: RecoveryStrategy = RecoveryStrategy.MIXED,
    ) -> None:
        if zombie_timeout_hours <= 0:
            raise ValueError("zombie_timeout_hours must be > 0")
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.coordinator = coordinator
        self.persistence = persistence or coordinator.persistence
        self.zombie_timeout_hours = float(zombie_timeout_hours)
        self.concurrency = int(concurrency)
        self.default_strategy = default_strategy
        self._lock = threading.RLock()
        self._counters: dict[str, int] = {
            "attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "zombies_detected": 0,
            "forward_recoveries": 0,
            "backward_recoveries": 0,
            "manual_interventions": 0,
        }

    def _inc(self, key: str, delta: int = 1) -> None:
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + delta

    def get_metrics(self) -> RecoveryMetrics:
        """Return a thread-safe snapshot of recovery counters."""
        with self._lock:
            return RecoveryMetrics(**self._counters)

    async def discover_incomplete_sagas(
        self,
        started_before: datetime | None = None,
    ) -> list[str]:
        """List saga IDs persisted in ``RUNNING`` or ``COMPENSATING`` states."""
        return await self.persistence.find_incomplete_sagas(started_before=started_before)

    async def discover_zombie_sagas(self, *, now: datetime | None = None) -> list[str]:
        """List incomplete sagas older than ``zombie_timeout_hours``."""
        ref = datetime.now(UTC) if now is None else now
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=UTC)
        cutoff = ref - timedelta(hours=self.zombie_timeout_hours)
        zombies = await self.persistence.find_incomplete_sagas(started_before=cutoff)
        if zombies:
            self._inc("zombies_detected", len(zombies))
            logger.warning(
                "saga.recovery.zombies_detected count=%d cutoff=%s ids=%s",
                len(zombies),
                cutoff.isoformat(),
                zombies,
            )
        return zombies

    def decide_strategy(self, history: SagaHistory) -> RecoveryStrategy:
        """Choose ``FORWARD`` vs ``BACKWARD`` recovery from persisted saga state and errors."""
        if history.saga.status == SagaState.COMPENSATING:
            return RecoveryStrategy.BACKWARD
        if history.saga.status in {SagaState.FAILED, SagaState.ABANDONED}:
            return RecoveryStrategy.BACKWARD

        error_text = (history.saga.error or "").lower()
        for step in reversed(history.steps):
            if step.status in {StepStatus.FAILED, StepStatus.COMPENSATION_FAILED} and step.error:
                error_text = f"{error_text} {step.error.lower()}"
                break
        if any(token in error_text for token in _PERMANENT_ERROR_TOKENS):
            return RecoveryStrategy.BACKWARD
        return RecoveryStrategy.FORWARD

    async def recover_saga(
        self,
        saga_id: str,
        strategy: RecoveryStrategy | None = None,
        *,
        steps: Sequence[SagaStep] | None = None,
    ) -> RecoveryResult:
        """Recover a single saga forward (resume) or backward (compensate)."""
        self._inc("attempted")
        requested = strategy or self.default_strategy
        history = await self.persistence.get_saga_history(saga_id)
        if history.saga.status == SagaState.COMPLETED:
            self._inc("succeeded")
            return RecoveryResult(
                saga_id=saga_id,
                strategy=requested,
                status=SagaState.COMPLETED,
                recovered=True,
                action_taken="noop_already_completed",
            )
        if history.saga.status == SagaState.COMPENSATED:
            self._inc("succeeded")
            return RecoveryResult(
                saga_id=saga_id,
                strategy=requested,
                status=SagaState.COMPENSATED,
                recovered=True,
                action_taken="noop_already_compensated",
            )

        effective = (
            self.decide_strategy(history) if requested == RecoveryStrategy.MIXED else requested
        )
        try:
            if effective == RecoveryStrategy.FORWARD:
                step_defs = (
                    list(steps)
                    if steps is not None
                    else self.coordinator.get_registered_steps(saga_id)
                )
                if step_defs is None:
                    raise ValueError(
                        f"Cannot forward-resume saga '{saga_id}' without registered step callables"
                    )
                outcome = await self.coordinator.execute_saga(
                    saga_id,
                    step_defs,
                    resume=True,
                    recovery_strategy=requested,
                )
                self._inc("succeeded")
                self._inc("forward_recoveries")
                return RecoveryResult(
                    saga_id=saga_id,
                    strategy=effective,
                    status=outcome.status,
                    recovered=True,
                    action_taken="resumed_forward",
                )

            compensated = await self.coordinator.compensate_saga(
                saga_id,
                steps=steps,
                reason=f"recovery:{effective.value}",
            )
            self._inc("succeeded")
            self._inc("backward_recoveries")
            return RecoveryResult(
                saga_id=saga_id,
                strategy=effective,
                status=SagaState.COMPENSATED,
                recovered=True,
                action_taken="compensated_backward",
                compensated_steps=compensated,
            )
        except Exception as exc:
            self._inc("failed")
            err_msg = f"Recovery ({effective.value}) failed for saga '{saga_id}': {exc}"
            logger.critical("saga.recovery.failed saga_id=%s error=%s", saga_id, err_msg)
            current = await self.persistence.get_saga(saga_id)
            if current.status != SagaState.COMPENSATED:
                await self.persistence.update_saga_status(
                    saga_id,
                    SagaState.ABANDONED,
                    error=err_msg,
                )
            return RecoveryResult(
                saga_id=saga_id,
                strategy=effective,
                status=SagaState.ABANDONED
                if current.status != SagaState.COMPENSATED
                else SagaState.COMPENSATED,
                recovered=False,
                action_taken="abandoned_on_recovery_failure",
                error=err_msg,
            )

    async def recover_all(
        self,
        *,
        steps_by_saga: Mapping[str, Sequence[SagaStep]] | None = None,
        default_strategy: RecoveryStrategy | None = None,
        now: datetime | None = None,
    ) -> dict[str, RecoveryResult]:
        """Discover and recover all incomplete sagas with bounded concurrency."""
        incomplete = await self.discover_incomplete_sagas()
        if not incomplete:
            return {}
        zombies = set(await self.discover_zombie_sagas(now=now))
        semaphore = asyncio.Semaphore(self.concurrency)
        results: dict[str, RecoveryResult] = {}

        async def _worker(sid: str) -> None:
            async with semaphore:
                strat = (
                    RecoveryStrategy.BACKWARD
                    if sid in zombies
                    else (default_strategy or self.default_strategy)
                )
                step_defs = steps_by_saga.get(sid) if steps_by_saga else None
                res = await self.recover_saga(sid, strategy=strat, steps=step_defs)
                if sid in zombies and res.recovered:
                    res.action_taken = "zombie_compensated"
                results[sid] = res

        await asyncio.gather(*(_worker(sid) for sid in incomplete))
        return results

    async def force_compensate(
        self,
        saga_id: str,
        *,
        steps: Sequence[SagaStep] | None = None,
        reason: str = "manual_force_compensate",
    ) -> RecoveryResult:
        """Operator override forcing LIFO compensation even from ``FAILED`` or ``ABANDONED``."""
        self._inc("manual_interventions")
        self._inc("attempted")
        try:
            compensated = await self.coordinator.compensate_saga(
                saga_id,
                steps=steps,
                reason=reason,
                force=True,
            )
            self._inc("succeeded")
            self._inc("backward_recoveries")
            return RecoveryResult(
                saga_id=saga_id,
                strategy=RecoveryStrategy.BACKWARD,
                status=SagaState.COMPENSATED,
                recovered=True,
                action_taken="manual_force_compensated",
                compensated_steps=compensated,
            )
        except Exception as exc:
            self._inc("failed")
            err_msg = f"Manual force_compensate failed for saga '{saga_id}': {exc}"
            logger.critical("saga.recovery.force_compensate_failed saga_id=%s err=%s", saga_id, exc)
            return RecoveryResult(
                saga_id=saga_id,
                strategy=RecoveryStrategy.BACKWARD,
                status=SagaState.ABANDONED,
                recovered=False,
                action_taken="manual_force_compensate_failed",
                error=err_msg,
            )

    async def force_complete(
        self,
        saga_id: str,
        *,
        reason: str = "manual_force_complete",
    ) -> RecoveryResult:
        """Operator override transitioning a stuck or abandoned saga directly to ``COMPLETED``."""
        self._inc("manual_interventions")
        self._inc("attempted")
        await self.persistence.get_saga(saga_id)
        await self.persistence.update_saga_status(
            saga_id,
            SagaState.COMPLETED,
            error=reason,
        )
        self._inc("succeeded")
        self._inc("forward_recoveries")
        logger.warning("saga.recovery.force_completed saga_id=%s reason=%s", saga_id, reason)
        return RecoveryResult(
            saga_id=saga_id,
            strategy=RecoveryStrategy.FORWARD,
            status=SagaState.COMPLETED,
            recovered=True,
            action_taken="manual_force_completed",
        )


__all__ = [
    "RecoveryMetrics",
    "RecoveryResult",
    "SagaRecovery",
]
