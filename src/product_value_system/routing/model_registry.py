"""Central model metadata registry with health checks and circuit breaking (W6-04 / FR-6)."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from product_value_system.routing.types import ComplexityTier, ModelMetadata

logger = logging.getLogger(__name__)

_TIER_ORDER: dict[ComplexityTier, int] = {
    ComplexityTier.SIMPLE: 0,
    ComplexityTier.MEDIUM: 1,
    ComplexityTier.COMPLEX: 2,
}


@dataclass
class _PerformanceTracker:
    samples: int = 0
    total_cost: float = 0.0
    total_latency_ms: float = 0.0
    total_quality: float = 0.0
    quality_samples: int = 0


def default_model_catalog() -> list[ModelMetadata]:
    """Return built-in multi-provider catalog matching ``config/routing/model_mappings.yaml``."""
    return [
        ModelMetadata(
            name="claude-haiku-4",
            provider="anthropic",
            complexity_tier=ComplexityTier.SIMPLE,
            cost_per_1k_tokens=0.0008,
            latency_p95_ms=500.0,
            quality_benchmarks={
                "coding": 0.70,
                "math": 0.65,
                "reasoning": 0.68,
                "creative": 0.75,
                "extraction": 0.90,
            },
            enabled=True,
            max_tokens=200_000,
            supports_streaming=True,
            version="4.0",
        ),
        ModelMetadata(
            name="gpt-3.5-turbo",
            provider="openai",
            complexity_tier=ComplexityTier.SIMPLE,
            cost_per_1k_tokens=0.0015,
            latency_p95_ms=800.0,
            quality_benchmarks={
                "coding": 0.75,
                "math": 0.70,
                "reasoning": 0.72,
                "creative": 0.80,
                "extraction": 0.85,
            },
            enabled=True,
            max_tokens=16_000,
            supports_streaming=True,
            version="0125",
        ),
        ModelMetadata(
            name="claude-sonnet-4",
            provider="anthropic",
            complexity_tier=ComplexityTier.MEDIUM,
            cost_per_1k_tokens=0.003,
            latency_p95_ms=1500.0,
            quality_benchmarks={
                "coding": 0.88,
                "math": 0.85,
                "reasoning": 0.87,
                "creative": 0.86,
                "extraction": 0.90,
            },
            enabled=True,
            max_tokens=200_000,
            supports_streaming=True,
            version="4.0",
        ),
        ModelMetadata(
            name="gpt-4-turbo",
            provider="openai",
            complexity_tier=ComplexityTier.COMPLEX,
            cost_per_1k_tokens=0.01,
            latency_p95_ms=3000.0,
            quality_benchmarks={
                "coding": 0.95,
                "math": 0.92,
                "reasoning": 0.93,
                "creative": 0.90,
                "extraction": 0.88,
            },
            enabled=True,
            max_tokens=128_000,
            supports_streaming=True,
            version="2024-04-09",
        ),
        ModelMetadata(
            name="claude-opus-4",
            provider="anthropic",
            complexity_tier=ComplexityTier.COMPLEX,
            cost_per_1k_tokens=0.015,
            latency_p95_ms=3500.0,
            quality_benchmarks={
                "coding": 0.96,
                "math": 0.94,
                "reasoning": 0.95,
                "creative": 0.92,
                "extraction": 0.90,
            },
            enabled=True,
            max_tokens=200_000,
            supports_streaming=True,
            version="4.0",
        ),
    ]


class ModelRegistry:
    """
    Thread-safe central store for routable LLM metadata, runtime enable/disable,
    sliding-window health checks, circuit breaking, and running performance telemetry.
    """

    def __init__(
        self,
        models: Iterable[ModelMetadata] | None = None,
        *,
        load_defaults: bool = True,
        health_failure_threshold: float = 0.10,
        circuit_breaker_threshold: float = 0.50,
        health_window_seconds: float = 3600.0,
        min_health_samples: int = 10,
        fallback_chains: Mapping[str, list[str]] | None = None,
    ) -> None:
        if not (0.0 < health_failure_threshold <= 1.0):
            raise ValueError("health_failure_threshold must be in (0, 1]")
        if not (0.0 < circuit_breaker_threshold <= 1.0):
            raise ValueError("circuit_breaker_threshold must be in (0, 1]")
        if health_window_seconds <= 0.0:
            raise ValueError("health_window_seconds must be > 0")
        if min_health_samples < 1:
            raise ValueError("min_health_samples must be >= 1")

        self.health_failure_threshold = float(health_failure_threshold)
        self.circuit_breaker_threshold = float(circuit_breaker_threshold)
        self.health_window_seconds = float(health_window_seconds)
        self.min_health_samples = int(min_health_samples)

        self._lock = threading.RLock()
        self._models: dict[str, ModelMetadata] = {}
        self._outcomes: dict[str, deque[tuple[float, bool]]] = {}
        self._perf: dict[str, _PerformanceTracker] = {}
        self._fallback_chains: dict[str, list[str]] = (
            {k: list(v) for k, v in fallback_chains.items()}
            if fallback_chains is not None
            else {
                "simple_to_complex": ["claude-haiku-4", "claude-sonnet-4", "claude-opus-4"],
                "cost_optimized": ["gpt-3.5-turbo", "claude-sonnet-4", "gpt-4-turbo"],
                "openai_only": ["gpt-3.5-turbo", "gpt-4-turbo"],
            }
        )

        if models is not None:
            for meta in models:
                self.register_model(meta)
        elif load_defaults:
            for meta in default_model_catalog():
                self.register_model(meta)

    def register_model(self, metadata: ModelMetadata) -> None:
        """Add or update a model's metadata in the registry (supports multiple versions)."""
        if not metadata.name or not metadata.name.strip():
            raise ValueError("ModelMetadata.name must be non-empty")
        if metadata.cost_per_1k_tokens < 0.0:
            raise ValueError("cost_per_1k_tokens must be >= 0")
        if metadata.latency_p95_ms <= 0.0:
            raise ValueError("latency_p95_ms must be > 0")
        with self._lock:
            self._models[metadata.name] = metadata
            self._outcomes.setdefault(metadata.name, deque())
            self._perf.setdefault(metadata.name, _PerformanceTracker())

    def get_model(self, name: str) -> ModelMetadata | None:
        """Look up a single model by name (returns ``None`` if unregistered)."""
        with self._lock:
            return self._models.get(name)

    def get_models_by_tier(self, tier: ComplexityTier) -> list[ModelMetadata]:
        """Return all enabled models matching ``tier``, ordered by ascending cost."""
        with self._lock:
            matched = [
                m for m in self._models.values() if m.enabled and m.complexity_tier == tier
            ]
            return sorted(matched, key=lambda m: (m.cost_per_1k_tokens, m.latency_p95_ms, m.name))

    def get_all_enabled_models(self) -> list[ModelMetadata]:
        """Return all currently enabled models sorted by ascending cost."""
        with self._lock:
            enabled = [m for m in self._models.values() if m.enabled]
            return sorted(enabled, key=lambda m: (m.cost_per_1k_tokens, m.latency_p95_ms, m.name))

    def get_all_models(self) -> list[ModelMetadata]:
        """Return all registered models (enabled and disabled)."""
        with self._lock:
            return sorted(
                self._models.values(),
                key=lambda m: (m.cost_per_1k_tokens, m.latency_p95_ms, m.name),
            )

    def enable_model(self, model: str) -> None:
        """Enable a registered model for routing and clear any previous disable reason."""
        with self._lock:
            meta = self._models.get(model)
            if meta is None:
                raise KeyError(f"Unknown model: {model!r}")
            meta.enabled = True
            meta.disabled_reason = None
            self._outcomes[model] = deque()

    def disable_model(self, model: str, reason: str) -> None:
        """Disable a registered model (e.g. health check or circuit breaker trip)."""
        with self._lock:
            meta = self._models.get(model)
            if meta is None:
                raise KeyError(f"Unknown model: {model!r}")
            meta.enabled = False
            meta.disabled_reason = reason
            logger.warning("routing.registry.model_disabled model=%s reason=%s", model, reason)

    def get_stronger_models(self, model: str) -> list[ModelMetadata]:
        """Return enabled stronger/higher-tier models ordered by escalation cost."""
        with self._lock:
            current = self._models.get(model)
            cur_tier = _TIER_ORDER[current.complexity_tier] if current is not None else -1
            cur_cost = current.cost_per_1k_tokens if current is not None else -1.0
            candidates = [
                m
                for m in self._models.values()
                if m.enabled
                and m.name != model
                and (
                    _TIER_ORDER[m.complexity_tier] > cur_tier
                    or (
                        _TIER_ORDER[m.complexity_tier] == cur_tier
                        and m.cost_per_1k_tokens > cur_cost
                    )
                )
            ]
            return sorted(
                candidates,
                key=lambda m: (_TIER_ORDER[m.complexity_tier], m.cost_per_1k_tokens, m.name),
            )

    def get_fallback_chain(self, name: str | None = None) -> list[str]:
        """Return enabled models in a named fallback chain or default simple->complex chain."""
        with self._lock:
            if name and name in self._fallback_chains:
                chain = [
                    m
                    for m in self._fallback_chains[name]
                    if m in self._models and self._models[m].enabled
                ]
                if chain:
                    return chain
            ordered = sorted(
                (m for m in self._models.values() if m.enabled),
                key=lambda m: (_TIER_ORDER[m.complexity_tier], m.cost_per_1k_tokens, m.name),
            )
            return [m.name for m in ordered]

    def set_fallback_chains(self, chains: Mapping[str, list[str]]) -> None:
        """Execute set fallback chains for ``ModelRegistry``.

        Args:
            chains: Input value for chains.
        """
        with self._lock:
            self._fallback_chains = {k: list(v) for k, v in chains.items()}

    def record_health_outcome(
        self,
        model: str,
        *,
        success: bool,
        timestamp: float | None = None,
        use_circuit_breaker_only: bool = False,
    ) -> float:
        """
        Record a call outcome in the 1-hour sliding window and return current failure rate.

        Automatically disables the model when failure rate exceeds the configured threshold
        once ``min_health_samples`` have been observed (FR-6.3 / FR-7.5).
        """
        now = time.monotonic() if timestamp is None else float(timestamp)
        with self._lock:
            meta = self._models.get(model)
            if meta is None:
                return 0.0
            window = self._outcomes.setdefault(model, deque())
            window.append((now, bool(success)))
            cutoff = now - self.health_window_seconds
            while window and window[0][0] < cutoff:
                window.popleft()

            total = len(window)
            failures = sum(1 for _, ok in window if not ok)
            failure_rate = failures / total if total > 0 else 0.0

            if total >= self.min_health_samples:
                if failure_rate > self.circuit_breaker_threshold:
                    if meta.enabled:
                        self.disable_model(
                            model,
                            f"circuit_breaker: failure_rate={failure_rate:.2%} "
                            f"exceeded {self.circuit_breaker_threshold:.0%}",
                        )
                elif not use_circuit_breaker_only and failure_rate > self.health_failure_threshold:
                    if meta.enabled:
                        self.disable_model(
                            model,
                            f"health_check: failure_rate={failure_rate:.2%} "
                            f"exceeded {self.health_failure_threshold:.0%}",
                        )
            return failure_rate

    def get_failure_rate(self, model: str, *, timestamp: float | None = None) -> float:
        """Compute failure rate over the active sliding window for ``model``."""
        now = time.monotonic() if timestamp is None else float(timestamp)
        with self._lock:
            window = self._outcomes.get(model)
            if not window:
                return 0.0
            cutoff = now - self.health_window_seconds
            while window and window[0][0] < cutoff:
                window.popleft()
            if not window:
                return 0.0
            failures = sum(1 for _, ok in window if not ok)
            return failures / len(window)

    def update_performance(
        self,
        model: str,
        cost: float | None = None,
        latency: float | None = None,
        quality: float | None = None,
        domain: str | None = None,
    ) -> None:
        """Update running averages for cost, latency, and domain quality benchmarks (FR-6.4)."""
        with self._lock:
            meta = self._models.get(model)
            if meta is None:
                return
            tracker = self._perf.setdefault(model, _PerformanceTracker())
            tracker.samples += 1
            if cost is not None and cost >= 0.0:
                tracker.total_cost += float(cost)
            if latency is not None and latency > 0.0:
                tracker.total_latency_ms += float(latency)
                # Exponential moving average blend to smooth latency_p95_ms updates
                meta.latency_p95_ms = round(0.85 * meta.latency_p95_ms + 0.15 * float(latency), 2)
            if quality is not None:
                q = max(0.0, min(1.0, float(quality)))
                tracker.total_quality += q
                tracker.quality_samples += 1
                if domain:
                    dkey = domain.strip().lower()
                    prev = meta.quality_benchmarks.get(dkey, q)
                    meta.quality_benchmarks[dkey] = round(0.80 * prev + 0.20 * q, 4)

    def get_performance_summary(self, model: str) -> dict[str, Any]:
        """Return observed performance averages and health status for ``model``."""
        with self._lock:
            meta = self._models.get(model)
            tracker = self._perf.get(model, _PerformanceTracker())
            return {
                "model": model,
                "enabled": meta.enabled if meta is not None else False,
                "samples": tracker.samples,
                "avg_cost_usd": (
                    round(tracker.total_cost / tracker.samples, 6) if tracker.samples else 0.0
                ),
                "avg_latency_ms": (
                    round(tracker.total_latency_ms / tracker.samples, 2)
                    if tracker.samples
                    else (meta.latency_p95_ms if meta is not None else 0.0)
                ),
                "avg_quality": (
                    round(tracker.total_quality / tracker.quality_samples, 4)
                    if tracker.quality_samples
                    else 0.0
                ),
                "failure_rate": round(self.get_failure_rate(model), 4),
            }


__all__ = [
    "ModelRegistry",
    "default_model_catalog",
]
