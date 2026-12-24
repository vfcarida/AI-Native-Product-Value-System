"""Advanced model routing orchestrator combining complexity, quality, Pareto cost, and TS bandit."""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import random
import threading
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.routing.bandit_router import ThompsonSamplingRouter
from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer
from product_value_system.routing.config_loader import load_routing_bundle
from product_value_system.routing.cost_optimizer import CostOptimizer
from product_value_system.routing.model_registry import ModelRegistry
from product_value_system.routing.quality_predictor import QualityPredictor
from product_value_system.routing.types import (
    AdvancedRoutingDecision,
    BanditContext,
    ComplexityAnalysis,
    ComplexityTier,
    ModelMetadata,
    NoEligibleModelError,
    QualityPrediction,
    RoutingConfigError,
    RoutingDecision,
    RoutingOutcome,
    RoutingStrategy,
)

logger = logging.getLogger(__name__)

ModelExecutor = Callable[[str, str], Awaitable[Any] | Any]


class AdvancedRouter:
    """
    Production model routing orchestrator (W6-04 / PERF-002 / COST-001).

    Coordinates :class:`TaskComplexityAnalyzer`, :class:`QualityPredictor`,
    :class:`CostOptimizer`, :class:`ThompsonSamplingRouter`, and :class:`ModelRegistry`
    across five strategies (``complexity``, ``cost_optimized``, ``bandit``, ``cascade``,
    ``pareto``) with automatic fallback chains, circuit breaking, A/B experimentation,
    YAML hot-reload, and observability hooks.
    """

    def __init__(
        self,
        strategy: RoutingStrategy | str = RoutingStrategy.COST_OPTIMIZED,
        complexity_analyzer: TaskComplexityAnalyzer | None = None,
        quality_predictor: QualityPredictor | None = None,
        cost_optimizer: CostOptimizer | None = None,
        bandit_router: ThompsonSamplingRouter | None = None,
        model_registry: ModelRegistry | None = None,
        config: Mapping[str, Any] | None = None,
        *,
        metrics_sink: Any | None = None,
        seed: int | None = None,
        config_path: str | Path | None = None,
    ) -> None:
        self.strategy: RoutingStrategy = (
            strategy if isinstance(strategy, RoutingStrategy) else RoutingStrategy(str(strategy))
        )
        self.config: dict[str, Any] = dict(config or {})
        self._config_path: Path | None = Path(config_path) if config_path else None
        self.metrics_sink = metrics_sink

        routing_cfg = self._routing_cfg()
        cb_cfg = routing_cfg.get("circuit_breaker", {})
        fb_cfg = routing_cfg.get("fallback", {})
        ab_cfg = routing_cfg.get("ab_testing", {})
        constraints_cfg = routing_cfg.get("constraints", {})

        self.enabled: bool = bool(routing_cfg.get("enabled", True))
        self.disabled_domains: set[str] = {
            str(d).lower() for d in routing_cfg.get("disabled_domains", [])
        }
        self.default_fallback_model: str = str(
            routing_cfg.get("default_fallback_model", "gpt-4-turbo")
        )

        # Fallback & retry settings (FR-7)
        self.fallback_enabled: bool = bool(fb_cfg.get("enabled", True))
        self.max_retries: int = max(0, int(fb_cfg.get("max_retries", 2)))
        self.backoff_seconds: list[float] = [
            float(x) for x in fb_cfg.get("backoff_seconds", [1.0, 2.0])
        ]

        # Circuit breaker settings (FR-7.5)
        self.circuit_breaker_enabled: bool = bool(cb_cfg.get("enabled", True))
        cb_threshold = float(cb_cfg.get("failure_rate_threshold", 0.50))
        cb_window_s = float(cb_cfg.get("window_minutes", 60)) * 60.0
        cb_min_samples = int(cb_cfg.get("min_sample_size", 10))

        # A/B testing settings (FR-5.3)
        self.ab_enabled: bool = bool(ab_cfg.get("enabled", False))
        raw_exp_strat = str(ab_cfg.get("experiment_strategy", RoutingStrategy.BANDIT.value))
        self.ab_experiment_strategy: RoutingStrategy = RoutingStrategy(raw_exp_strat)
        self.ab_traffic_percent: float = max(
            0.0, min(100.0, float(ab_cfg.get("experiment_traffic_percent", 10.0)))
        )

        # Default constraints
        self.default_min_quality: float = float(constraints_cfg.get("default_min_quality", 0.80))
        self.default_max_cost: float | None = (
            float(constraints_cfg["default_max_cost"])
            if constraints_cfg.get("default_max_cost") is not None
            else None
        )
        self.default_max_latency: float | None = (
            float(constraints_cfg["default_max_latency"])
            if constraints_cfg.get("default_max_latency") is not None
            else None
        )

        # Core routing components
        self.model_registry: ModelRegistry = model_registry or ModelRegistry(
            circuit_breaker_threshold=cb_threshold,
            health_window_seconds=cb_window_s,
            min_health_samples=cb_min_samples,
        )
        self.complexity_analyzer: TaskComplexityAnalyzer = (
            complexity_analyzer or TaskComplexityAnalyzer()
        )
        self.quality_predictor: QualityPredictor = quality_predictor or QualityPredictor(
            model_registry=self.model_registry,
            default_min_quality=self.default_min_quality,
        )
        self.cost_optimizer: CostOptimizer = cost_optimizer or CostOptimizer(
            model_registry=self.model_registry
        )
        self.bandit_router: ThompsonSamplingRouter = bandit_router or ThompsonSamplingRouter(
            default_models=[m.name for m in self.model_registry.get_all_enabled_models()],
            seed=seed,
        )

        try:
            import numpy as np

            self._rng: Any = np.random.default_rng(seed)
        except ImportError:
            self._rng = random.Random(seed)
        self._lock = threading.RLock()
        self._decision_log: deque[dict[str, Any]] = deque(maxlen=5000)
        self._model_counts: Counter[str] = Counter()
        self._strategy_counts: Counter[str] = Counter()
        self._ab_outcomes: dict[str, dict[str, float]] = {
            "control": {"count": 0.0, "successes": 0.0, "total_cost": 0.0, "total_quality": 0.0},
            "experiment": {
                "count": 0.0,
                "successes": 0.0,
                "total_cost": 0.0,
                "total_quality": 0.0,
            },
        }
        self._total_cost_saved_usd: float = 0.0

    def _routing_cfg(self) -> Mapping[str, Any]:
        raw = self.config.get("routing")
        if isinstance(raw, Mapping):
            return raw
        return self.config

    @classmethod
    def from_config(
        cls,
        config_path: str | Path,
        *,
        environment: str | None = None,
        metrics_sink: Any | None = None,
        seed: int | None = None,
    ) -> AdvancedRouter:
        """Create a fully validated ``AdvancedRouter`` from YAML policy files (FR-8)."""
        bundle = load_routing_bundle(config_path, environment=environment)
        routing_cfg = bundle["routing"]
        cb_cfg = routing_cfg["circuit_breaker"]

        registry = ModelRegistry(
            models=bundle["models"],
            load_defaults=bundle["models"] is None,
            circuit_breaker_threshold=float(cb_cfg["failure_rate_threshold"]),
            health_window_seconds=float(cb_cfg["window_minutes"]) * 60.0,
            min_health_samples=int(cb_cfg["min_sample_size"]),
            fallback_chains=bundle["fallback_chains"],
        )

        analyzer = TaskComplexityAnalyzer(config=bundle["complexity"])

        qual_cfg = bundle["quality"] or {}
        by_domain = {
            k: float(v["min_quality"]) for k, v in qual_cfg.get("by_domain", {}).items()
        }
        by_complexity = {
            k: float(v["min_quality"]) for k, v in qual_cfg.get("by_complexity", {}).items()
        }
        predictor = QualityPredictor(
            model_registry=registry,
            domain_requirements=by_domain or None,
            complexity_requirements=by_complexity or None,
            default_min_quality=float(
                qual_cfg.get(
                    "default_min_quality",
                    routing_cfg["constraints"]["default_min_quality"],
                )
            ),
        )

        optimizer = CostOptimizer(model_registry=registry)

        ts_cfg = bundle["thompson_sampling"] or {}
        priors = ts_cfg.get("priors", {})
        expl = ts_cfg.get("exploration", {})
        crit = ts_cfg.get("success_criteria", {})
        pers = ts_cfg.get("persistence", {})
        met = ts_cfg.get("metrics", {})
        ctx_feats = ts_cfg.get("context_features", [])
        state_file = pers.get("state_file") if pers.get("save_state", False) else None

        bandit = ThompsonSamplingRouter(
            alpha_prior=float(priors.get("alpha", 1.0)),
            beta_prior=float(priors.get("beta", 1.0)),
            quality_threshold=float(crit.get("quality_threshold", 0.80)),
            min_samples_per_model=int(expl.get("min_samples_per_model", 0)),
            epsilon_greedy_fallback=float(expl.get("epsilon_greedy_fallback", 0.05)),
            include_hour_in_context="hour_of_day" in ctx_feats,
            default_models=[m.name for m in registry.get_all_enabled_models()],
            state_file=state_file,
            regret_window_requests=int(met.get("regret_window_requests", 1000)),
            seed=seed,
        )

        return cls(
            strategy=RoutingStrategy(routing_cfg["default_strategy"]),
            complexity_analyzer=analyzer,
            quality_predictor=predictor,
            cost_optimizer=optimizer,
            bandit_router=bandit,
            model_registry=registry,
            config={"routing": routing_cfg},
            metrics_sink=metrics_sink,
            seed=seed,
            config_path=bundle["config_path"],
        )

    def reload(self, *, environment: str | None = None) -> None:
        """Hot-reload YAML routing configuration without restarting the router (FR-8.2)."""
        if self._config_path is None:
            raise RoutingConfigError("Cannot reload AdvancedRouter without a config_path")
        fresh = AdvancedRouter.from_config(
            self._config_path,
            environment=environment,
            metrics_sink=self.metrics_sink,
        )
        with self._lock:
            self.strategy = fresh.strategy
            self.config = fresh.config
            self.enabled = fresh.enabled
            self.disabled_domains = fresh.disabled_domains
            self.default_fallback_model = fresh.default_fallback_model
            self.fallback_enabled = fresh.fallback_enabled
            self.max_retries = fresh.max_retries
            self.backoff_seconds = fresh.backoff_seconds
            self.circuit_breaker_enabled = fresh.circuit_breaker_enabled
            self.ab_enabled = fresh.ab_enabled
            self.ab_experiment_strategy = fresh.ab_experiment_strategy
            self.ab_traffic_percent = fresh.ab_traffic_percent
            self.default_min_quality = fresh.default_min_quality
            self.default_max_cost = fresh.default_max_cost
            self.default_max_latency = fresh.default_max_latency
            self.model_registry = fresh.model_registry
            self.complexity_analyzer = fresh.complexity_analyzer
            self.quality_predictor = fresh.quality_predictor
            self.cost_optimizer = fresh.cost_optimizer

    def _safe_analyze(
        self,
        prompt: str,
        context: Mapping[str, Any] | None,
    ) -> ComplexityAnalysis:
        """Analyze complexity with EH-1.1 fail-safe fallback to COMPLEX tier."""
        try:
            return self.complexity_analyzer.analyze(prompt, context=context)
        except Exception as exc:
            logger.error("routing.complexity.failed error=%s defaulting_to_complex", exc)
            return ComplexityAnalysis(
                score=85.0,
                tier=ComplexityTier.COMPLEX,
                features={"fallback_error": 1.0},
                domain="general",
                confidence=0.5,
            )

    def _safe_predict_batch(
        self,
        model_names: list[str],
        complexity: ComplexityAnalysis,
        min_quality: float,
    ) -> dict[str, QualityPrediction]:
        """Predict quality with EH-1.2 conservative fallback if predictor fails."""
        try:
            return self.quality_predictor.predict_batch(
                model_names, complexity, min_quality=min_quality
            )
        except Exception as exc:
            logger.error("routing.quality.failed error=%s using_conservative_priors", exc)
            fallback: dict[str, QualityPrediction] = {}
            for m in model_names:
                meta = self.model_registry.get_model(m)
                q = meta.quality_for_domain(complexity.domain) if meta is not None else 0.75
                fallback[m] = QualityPrediction(
                    model=m,
                    predicted_quality=round(q, 4),
                    confidence_interval=(max(0.0, q - 0.15), min(1.0, q + 0.15)),
                    sample_size=0,
                    meets_threshold=q >= min_quality,
                )
            return fallback

    def _select_active_strategy(
        self,
        strategy_override: RoutingStrategy | None = None,
    ) -> tuple[RoutingStrategy, str]:
        if strategy_override is not None:
            return strategy_override, "override"
        if self.ab_enabled and self.ab_traffic_percent > 0.0:
            if float(self._rng.random()) * 100.0 < self.ab_traffic_percent:
                return self.ab_experiment_strategy, "experiment"
        return self.strategy, "control"

    def _filter_by_budget(
        self,
        models: Sequence[ModelMetadata],
        prompt: str,
        complexity: ComplexityAnalysis,
        max_cost: float | None,
        max_latency: float | None,
    ) -> list[ModelMetadata]:
        """Filter candidate models by optional cost and p95 latency constraints."""
        filtered: list[ModelMetadata] = []
        for meta in models:
            est = self.cost_optimizer.estimate_cost(meta.name, prompt, complexity=complexity)
            if max_cost is not None and est.estimated_cost > max_cost:
                continue
            if max_latency is not None and meta.latency_p95_ms > max_latency:
                continue
            filtered.append(meta)
        return filtered

    def _select_by_complexity(
        self,
        complexity: ComplexityAnalysis,
        enabled_names: list[str],
        max_cost: float | None,
        max_latency: float | None,
        prompt: str,
    ) -> tuple[str, list[str], str]:
        tier_models = (
            self.model_registry.get_models_by_tier(complexity.tier)
            or self.model_registry.get_all_enabled_models()
        )
        filtered = self._filter_by_budget(tier_models, prompt, complexity, max_cost, max_latency)

        if not filtered:
            enabled_models = [
                meta
                for name in enabled_names
                if (meta := self.model_registry.get_model(name)) is not None
            ]
            filtered = self._filter_by_budget(
                enabled_models, prompt, complexity, max_cost, max_latency
            )

        if not filtered:
            raise NoEligibleModelError(
                f"No model satisfies complexity routing constraints: max_cost={max_cost}, "
                f"max_latency={max_latency}"
            )

        selected = filtered[0].name
        alternatives = [m.name for m in filtered[1:]] or [
            m for m in enabled_names if m != selected
        ]
        rationale = (
            f"Complexity-based routing classified task as {complexity.tier.value} "
            f"(score={complexity.score:.1f}, domain={complexity.domain}); selected {selected}."
        )
        return selected, alternatives, rationale

    def _build_bandit_context(
        self,
        complexity: ComplexityAnalysis,
        context: Mapping[str, Any] | None,
    ) -> BanditContext:
        hour = datetime.now(UTC).hour
        if context and isinstance(context.get("hour_of_day"), int):
            hour = max(0, min(23, int(context["hour_of_day"])))
        return BanditContext(
            complexity_tier=complexity.tier,
            domain=complexity.domain,
            hour_of_day=hour,
        )

    def _build_degraded_no_models_decision(
        self,
        complexity: Any,
        prompt: str,
        started: float,
    ) -> AdvancedRoutingDecision:
        """Build safe fallback decision when all registry models are disabled."""
        fallback_name = self.default_fallback_model
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return AdvancedRoutingDecision(
            selected_model=fallback_name,
            strategy=self.strategy,
            complexity=complexity,
            quality_prediction=QualityPrediction(fallback_name, 0.85, (0.75, 0.95), 0, True),
            cost_estimate=self.cost_optimizer.estimate_cost(
                fallback_name, prompt, complexity=complexity
            ),
            alternatives=[],
            rationale="All registry models disabled; fell back to default_fallback_model.",
            routing_latency_ms=round(elapsed_ms, 4),
        )

    def _build_bypass_decision(
        self,
        complexity: Any,
        enabled_names: list[str],
        eff_min_quality: float,
        prompt: str,
        started: float,
    ) -> AdvancedRoutingDecision:
        """Build bypass decision when routing is disabled globally or for the current domain."""
        chosen = (
            self.default_fallback_model
            if self.model_registry.get_model(self.default_fallback_model) is not None
            else enabled_names[-1]
        )
        q_pred = self.quality_predictor.predict(chosen, complexity, min_quality=eff_min_quality)
        c_est = self.cost_optimizer.estimate_cost(chosen, prompt, complexity=complexity)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return AdvancedRoutingDecision(
            selected_model=chosen,
            strategy=self.strategy,
            complexity=complexity,
            quality_prediction=q_pred,
            cost_estimate=c_est,
            alternatives=[m for m in enabled_names if m != chosen],
            rationale=f"Routing disabled for domain={complexity.domain}; using {chosen}.",
            routing_latency_ms=round(elapsed_ms, 4),
        )

    def _select_cost_optimized(
        self,
        enabled_names: list[str],
        quality_preds: dict[str, QualityPrediction],
        complexity: Any,
        prompt: str,
        eff_min_quality: float,
        eff_max_cost: float | None,
        eff_max_latency: float | None,
    ) -> tuple[str, list[str], str]:
        """Select cheapest Pareto-frontier model meeting quality/latency/cost constraints."""
        try:
            pareto = self.cost_optimizer.compute_pareto_frontier(
                enabled_names, quality_preds, complexity, prompt=prompt
            )
            selected = self.cost_optimizer.select_cheapest(
                pareto,
                min_quality=eff_min_quality,
                max_latency=eff_max_latency,
                max_cost=eff_max_cost,
            )
            alternatives = [p.model for p in pareto if p.model != selected]
            rationale = (
                f"Cost-optimized Pareto selection chose {selected} "
                f"(pred_quality={quality_preds[selected].predicted_quality:.2f} >= "
                f"{eff_min_quality:.2f}, tier={complexity.tier.value})."
            )
            return selected, alternatives, rationale
        except NoEligibleModelError:
            raise
        except Exception as exc:  # EH-1.3 fallback to complexity-based routing
            logger.warning("routing.cost_optimizer.failed error=%s fallback=complexity", exc)
            return self._select_by_complexity(
                complexity, enabled_names, eff_max_cost, eff_max_latency, prompt
            )

    def _select_pareto_optimal(
        self,
        enabled_names: list[str],
        quality_preds: dict[str, QualityPrediction],
        complexity: Any,
        prompt: str,
        eff_min_quality: float,
        eff_max_cost: float | None,
        eff_max_latency: float | None,
        context: Mapping[str, Any] | None,
    ) -> tuple[str, list[str], str]:
        """Select weighted multi-objective Pareto-optimal model."""
        pareto = self.cost_optimizer.compute_pareto_frontier(
            enabled_names, quality_preds, complexity, prompt=prompt
        )
        ctx = context or {}
        selected = self.cost_optimizer.select_weighted(
            pareto,
            min_quality=eff_min_quality,
            max_latency=eff_max_latency,
            max_cost=eff_max_cost,
            quality_weight=float(ctx["quality_weight"]) if "quality_weight" in ctx else None,
            cost_weight=float(ctx["cost_weight"]) if "cost_weight" in ctx else None,
            latency_weight=float(ctx["latency_weight"]) if "latency_weight" in ctx else None,
        )
        alternatives = [p.model for p in pareto if p.model != selected]
        rationale = (
            f"Pareto-optimal multi-objective selection chose {selected} "
            f"(pred_quality={quality_preds[selected].predicted_quality:.2f}, "
            f"tier={complexity.tier.value})."
        )
        return selected, alternatives, rationale

    def _select_bandit(
        self,
        enabled_models: list[Any],
        enabled_names: list[str],
        quality_preds: dict[str, QualityPrediction],
        complexity: Any,
        prompt: str,
        eff_min_quality: float,
        eff_max_cost: float | None,
        eff_max_latency: float | None,
        context: Mapping[str, Any] | None,
    ) -> tuple[str, list[str], str]:
        """Select model via Thompson Sampling over constraint-eligible candidates."""
        eligible: list[str] = []
        for model_name in enabled_names:
            if quality_preds[model_name].predicted_quality < eff_min_quality:
                continue
            if eff_max_cost is not None:
                est_cost = self.cost_optimizer.estimate_cost(
                    model_name, prompt, complexity=complexity
                ).estimated_cost
                if est_cost > eff_max_cost:
                    continue
            if eff_max_latency is not None:
                meta = self.model_registry.get_model(model_name) or enabled_models[0]
                if meta.latency_p95_ms > eff_max_latency:
                    continue
            eligible.append(model_name)

        pool = eligible or enabled_names
        b_ctx = self._build_bandit_context(complexity, context)
        selected = self.bandit_router.select_model(pool, b_ctx)
        alternatives = [m for m in pool if m != selected]
        rationale = (
            f"Thompson Sampling bandit selected {selected} for context "
            f"({complexity.tier.value}/{complexity.domain}) from {len(pool)} candidates."
        )
        return selected, alternatives, rationale

    def _select_cascade(
        self,
        enabled_names: list[str],
        complexity: Any,
        prompt: str,
        eff_max_cost: float | None,
        eff_max_latency: float | None,
    ) -> tuple[str, list[str], str]:
        """Select cheapest tier first with ordered escalation fallback chain (FR-5.2)."""
        chain = self.model_registry.get_fallback_chain("simple_to_complex")
        filtered_chain: list[str] = []
        for model_name in chain:
            meta = self.model_registry.get_model(model_name)
            if meta is None or not meta.enabled:
                continue
            if eff_max_cost is not None:
                est = self.cost_optimizer.estimate_cost(model_name, prompt, complexity=complexity)
                if est.estimated_cost > eff_max_cost:
                    continue
            if eff_max_latency is not None and meta.latency_p95_ms > eff_max_latency:
                continue
            filtered_chain.append(model_name)

        effective_chain = filtered_chain or list(enabled_names)
        selected = effective_chain[0]
        alternatives = effective_chain[1:]
        if len(alternatives) < 2:
            alternatives.extend(
                m for m in enabled_names if m != selected and m not in alternatives
            )
        rationale = (
            f"Cascade routing starts with cheapest tier {selected} with fallback chain "
            f"{alternatives[: self.max_retries]}."
        )
        return selected, alternatives, rationale

    def _dispatch_strategy(
        self,
        active_strategy: RoutingStrategy,
        enabled_models: list[Any],
        enabled_names: list[str],
        quality_preds: dict[str, QualityPrediction],
        complexity: Any,
        prompt: str,
        eff_min_quality: float,
        eff_max_cost: float | None,
        eff_max_latency: float | None,
        context: Mapping[str, Any] | None,
    ) -> tuple[str, list[str], str]:
        """Dispatch selection to the active ``RoutingStrategy`` implementation."""
        if active_strategy == RoutingStrategy.COST_OPTIMIZED:
            return self._select_cost_optimized(
                enabled_names,
                quality_preds,
                complexity,
                prompt,
                eff_min_quality,
                eff_max_cost,
                eff_max_latency,
            )
        if active_strategy == RoutingStrategy.PARETO_OPTIMAL:
            return self._select_pareto_optimal(
                enabled_names,
                quality_preds,
                complexity,
                prompt,
                eff_min_quality,
                eff_max_cost,
                eff_max_latency,
                context,
            )
        if active_strategy == RoutingStrategy.BANDIT:
            return self._select_bandit(
                enabled_models,
                enabled_names,
                quality_preds,
                complexity,
                prompt,
                eff_min_quality,
                eff_max_cost,
                eff_max_latency,
                context,
            )
        if active_strategy == RoutingStrategy.CASCADE:
            return self._select_cascade(
                enabled_names, complexity, prompt, eff_max_cost, eff_max_latency
            )
        return self._select_by_complexity(
            complexity, enabled_names, eff_max_cost, eff_max_latency, prompt
        )

    def _route_sync(
        self,
        prompt: str,
        *,
        min_quality: float | None = None,
        max_cost: float | None = None,
        max_latency: float | None = None,
        context: Mapping[str, Any] | None = None,
        strategy_override: RoutingStrategy | None = None,
    ) -> AdvancedRoutingDecision:
        """Synchronously execute model selection, savings accounting, and metrics emission."""
        started = time.perf_counter()
        complexity = self._safe_analyze(prompt, context)
        eff_min_quality = (
            float(min_quality) if min_quality is not None else self.default_min_quality
        )
        eff_max_cost = max_cost if max_cost is not None else self.default_max_cost
        eff_max_latency = max_latency if max_latency is not None else self.default_max_latency

        enabled_models = self.model_registry.get_all_enabled_models()
        if not enabled_models:
            return self._build_degraded_no_models_decision(complexity, prompt, started)

        enabled_names = [m.name for m in enabled_models]
        if not self.enabled or complexity.domain.lower() in self.disabled_domains:
            return self._build_bypass_decision(
                complexity, enabled_names, eff_min_quality, prompt, started
            )

        active_strategy, ab_variant = self._select_active_strategy(strategy_override)
        quality_preds = self._safe_predict_batch(enabled_names, complexity, eff_min_quality)
        selected, alternatives, rationale = self._dispatch_strategy(
            active_strategy,
            enabled_models,
            enabled_names,
            quality_preds,
            complexity,
            prompt,
            eff_min_quality,
            eff_max_cost,
            eff_max_latency,
            context,
        )

        q_pred = quality_preds.get(selected) or self.quality_predictor.predict(
            selected, complexity, min_quality=eff_min_quality
        )
        c_est = self.cost_optimizer.estimate_cost(selected, prompt, complexity=complexity)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        decision = AdvancedRoutingDecision(
            selected_model=selected,
            strategy=active_strategy,
            complexity=complexity,
            quality_prediction=q_pred,
            cost_estimate=c_est,
            alternatives=alternatives,
            rationale=rationale,
            routing_latency_ms=round(elapsed_ms, 4),
            fallback_used=False,
            ab_variant=ab_variant,
        )

        most_expensive = max(enabled_models, key=lambda m: m.cost_per_1k_tokens)
        baseline_est = self.cost_optimizer.estimate_cost(
            most_expensive.name, prompt, complexity=complexity
        )
        cost_saved = max(0.0, baseline_est.estimated_cost - c_est.estimated_cost)

        with self._lock:
            self._model_counts[selected] += 1
            self._strategy_counts[active_strategy.value] += 1
            self._total_cost_saved_usd += cost_saved
            self._decision_log.append(decision.to_dict())

        self._emit_metrics(decision, cost_saved=cost_saved, quality_delta=0.0)
        return decision

    async def route(
        self,
        prompt: str,
        min_quality: float | None = None,
        max_cost: float | None = None,
        max_latency: float | None = None,
        context: Mapping[str, Any] | None = None,
        strategy_override: RoutingStrategy | None = None,
    ) -> AdvancedRoutingDecision:
        """Make an async routing decision based on configured strategy and constraints."""
        return self._route_sync(
            prompt,
            min_quality=min_quality,
            max_cost=max_cost,
            max_latency=max_latency,
            context=context,
            strategy_override=strategy_override,
        )

    def _build_escalation_chain(self, decision: AdvancedRoutingDecision) -> list[str]:
        chain: list[str] = [decision.selected_model]
        for cand in decision.alternatives:
            if cand not in chain:
                meta = self.model_registry.get_model(cand)
                if meta is not None and meta.enabled:
                    chain.append(cand)
        for stronger in self.model_registry.get_stronger_models(decision.selected_model):
            if stronger.name not in chain:
                chain.append(stronger.name)
        return chain[: 1 + self.max_retries]

    @staticmethod
    def _classify_fallback_error(exc: Exception) -> tuple[str, bool]:
        """Classify an executor failure into an error tag and rate-limit indicator."""
        err_name = type(exc).__name__.lower()
        is_rate_limit = "ratelimit" in err_name or "429" in str(exc)
        if is_rate_limit:
            return "rate_limit", True
        is_timeout = isinstance(exc, TimeoutError) or "timeout" in err_name
        return ("timeout" if is_timeout else "error"), False

    async def _sleep_backoff(self, idx: int) -> None:
        """Apply configured backoff delay before retry/escalation attempts."""
        if idx <= 0 or not self.backoff_seconds:
            return
        delay = self.backoff_seconds[min(idx - 1, len(self.backoff_seconds) - 1)]
        if delay > 0.0:
            await asyncio.sleep(delay)

    async def _execute_attempt(
        self,
        decision: AdvancedRoutingDecision,
        model_name: str,
        prompt: str,
        executor: ModelExecutor,
        *,
        idx: int,
        total_attempts: int,
        eff_min_q: float,
        quality_evaluator: Callable[[Any], float] | None,
    ) -> bool:
        """Execute a single attempt, recording its outcome; returns True if accepted."""
        started = time.perf_counter()
        raw = executor(model_name, prompt)
        result = await raw if inspect.isawaitable(raw) else raw
        latency_ms = (time.perf_counter() - started) * 1000.0

        q_score: float | None = None
        if quality_evaluator is not None:
            q_score = max(0.0, min(1.0, float(quality_evaluator(result))))
            if q_score < eff_min_q and idx < total_attempts - 1:
                self.record_outcome(
                    RoutingOutcome(
                        decision=decision,
                        actual_cost=self.cost_optimizer.estimate_cost(
                            model_name, prompt, complexity=decision.complexity
                        ).estimated_cost,
                        actual_latency_ms=latency_ms,
                        success=False,
                        quality_score=q_score,
                        fallback_used=idx > 0,
                        error_type="quality_error",
                    ),
                    override_model=model_name,
                )
                return False

        decision.selected_model = model_name
        decision.fallback_used = idx > 0
        decision.cost_estimate = self.cost_optimizer.estimate_cost(
            model_name, prompt, complexity=decision.complexity
        )
        self.record_outcome(
            RoutingOutcome(
                decision=decision,
                actual_cost=decision.cost_estimate.estimated_cost,
                actual_latency_ms=latency_ms,
                success=True,
                quality_score=q_score,
                fallback_used=idx > 0,
            ),
            override_model=model_name,
        )
        return True

    async def _maybe_retry_rate_limit(
        self,
        decision: AdvancedRoutingDecision,
        model_name: str,
        prompt: str,
        executor: ModelExecutor,
        started: float,
    ) -> tuple[bool, Exception | None]:
        """Retry the primary model once after backoff on a rate-limit error (EH-2.1)."""
        retry_delay = self.backoff_seconds[0] if self.backoff_seconds else 0.0
        if retry_delay > 0.0:
            await asyncio.sleep(retry_delay)
        try:
            raw_retry = executor(model_name, prompt)
            _ = await raw_retry if inspect.isawaitable(raw_retry) else raw_retry
            decision.selected_model = model_name
            decision.fallback_used = False
            self.record_outcome(
                RoutingOutcome(
                    decision=decision,
                    actual_cost=decision.cost_estimate.estimated_cost,
                    actual_latency_ms=(time.perf_counter() - started) * 1000.0,
                    success=True,
                    fallback_used=False,
                ),
                override_model=model_name,
            )
            return True, None
        except Exception as retry_exc:
            return False, retry_exc

    async def route_with_fallback(
        self,
        prompt: str,
        *,
        executor: ModelExecutor | None = None,
        min_quality: float | None = None,
        max_cost: float | None = None,
        max_latency: float | None = None,
        context: Mapping[str, Any] | None = None,
        quality_evaluator: Callable[[Any], float] | None = None,
    ) -> tuple[AdvancedRoutingDecision, str]:
        """
        Route and execute with automatic fallback up to ``max_retries`` (default 2) (FR-7).

        Handles rate-limit backoff retries, timeouts, quality failures, and unknown errors,
        recording outcomes to the bandit and circuit-breaker registry.
        Returns ``(decision, successful_model_name)``.
        """
        decision = await self.route(
            prompt,
            min_quality=min_quality,
            max_cost=max_cost,
            max_latency=max_latency,
            context=context,
        )
        if executor is None:
            return decision, decision.selected_model

        attempts = (
            self._build_escalation_chain(decision)
            if self.fallback_enabled
            else [decision.selected_model]
        )
        eff_min_q = float(min_quality) if min_quality is not None else self.default_min_quality
        last_exc: Exception | None = None

        for idx, model_name in enumerate(attempts):
            started = time.perf_counter()
            await self._sleep_backoff(idx)
            try:
                accepted = await self._execute_attempt(
                    decision,
                    model_name,
                    prompt,
                    executor,
                    idx=idx,
                    total_attempts=len(attempts),
                    eff_min_q=eff_min_q,
                    quality_evaluator=quality_evaluator,
                )
                if accepted:
                    return decision, model_name
            except Exception as exc:
                last_exc = exc
                err_tag, is_rate_limit = self._classify_fallback_error(exc)
                self.record_outcome(
                    RoutingOutcome(
                        decision=decision,
                        actual_cost=0.0,
                        actual_latency_ms=(time.perf_counter() - started) * 1000.0,
                        success=False,
                        quality_score=0.0,
                        fallback_used=idx > 0,
                        error_type=err_tag,
                    ),
                    override_model=model_name,
                )
                if is_rate_limit and idx == 0 and self.fallback_enabled:
                    succeeded, retry_exc = await self._maybe_retry_rate_limit(
                        decision, model_name, prompt, executor, started
                    )
                    if succeeded:
                        return decision, model_name
                    if retry_exc is not None:
                        last_exc = retry_exc
                logger.warning(
                    "routing.fallback.attempt_failed model=%s attempt=%d/%d error=%s",
                    model_name,
                    idx + 1,
                    len(attempts),
                    exc,
                )

        raise RuntimeError(
            f"All {len(attempts)} routing fallback attempts failed ({attempts}): {last_exc}"
        ) from last_exc

    def record_outcome(
        self,
        outcome: RoutingOutcome,
        *,
        override_model: str | None = None,
    ) -> None:
        """Feed execution outcome back to bandit, quality predictor, registry, and metrics."""
        model = override_model or outcome.decision.selected_model
        comp = outcome.decision.complexity

        # 1. Update QualityPredictor online history
        if outcome.quality_score is not None:
            self.quality_predictor.update_history(
                model, comp.tier, comp.domain, outcome.quality_score
            )

        # 2. Update Thompson Sampling posterior
        b_ctx = BanditContext(
            complexity_tier=comp.tier,
            domain=comp.domain,
            hour_of_day=outcome.decision.timestamp.hour,
        )
        self.bandit_router.update(
            model,
            b_ctx,
            success=outcome.success,
            quality_score=outcome.quality_score,
        )

        # 3. Update ModelRegistry health / circuit breaker & running performance
        if self.circuit_breaker_enabled:
            self.model_registry.record_health_outcome(
                model,
                success=outcome.success,
                use_circuit_breaker_only=True,
            )
        self.model_registry.update_performance(
            model,
            cost=outcome.actual_cost,
            latency=outcome.actual_latency_ms,
            quality=outcome.quality_score,
            domain=comp.domain,
        )

        # 4. Track A/B experiment outcome metrics
        variant = outcome.decision.ab_variant
        if variant in self._ab_outcomes:
            with self._lock:
                stats = self._ab_outcomes[variant]
                stats["count"] += 1.0
                if outcome.success:
                    stats["successes"] += 1.0
                stats["total_cost"] += max(0.0, float(outcome.actual_cost))
                if outcome.quality_score is not None:
                    stats["total_quality"] += float(outcome.quality_score)

        # 5. Emit outcome delta to metrics sink
        quality_delta = 0.0
        if outcome.quality_score is not None:
            pred_q = outcome.decision.quality_prediction.predicted_quality
            quality_delta = outcome.quality_score - pred_q
        self._emit_metrics(
            outcome.decision,
            cost_saved=0.0,
            quality_delta=quality_delta,
            fallback_used=outcome.fallback_used,
        )

    def _emit_metrics(
        self,
        decision: AdvancedRoutingDecision,
        *,
        cost_saved: float,
        quality_delta: float,
        fallback_used: bool = False,
    ) -> None:
        if self.metrics_sink is None:
            return
        try:
            if hasattr(self.metrics_sink, "record_routing_decision"):
                self.metrics_sink.record_routing_decision(
                    model=decision.selected_model,
                    strategy=decision.strategy.value,
                    tier=decision.complexity.tier.value,
                    latency_ms=decision.routing_latency_ms,
                    cost_saved_usd=cost_saved,
                    quality_delta=quality_delta,
                    fallback_used=fallback_used,
                )
        except Exception as exc:  # pragma: no cover - never disrupt routing on metrics errors
            logger.debug("routing.metrics.emit_failed error=%s", exc)

    def get_decision_log(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return most recent structured routing decisions for observability and debugging."""
        with self._lock:
            items = list(self._decision_log)
        return items[-max(1, int(limit)) :]

    def get_ab_report(self) -> dict[str, Any]:
        """Compare control vs. experiment routing strategy with two-proportion z-test."""
        with self._lock:
            c = dict(self._ab_outcomes["control"])
            e = dict(self._ab_outcomes["experiment"])

        nc = max(0.0, c["count"])
        ne = max(0.0, e["count"])
        pc = c["successes"] / nc if nc > 0 else 0.0
        pe = e["successes"] / ne if ne > 0 else 0.0

        p_value = 1.0
        if nc >= 5 and ne >= 5:
            pooled = (c["successes"] + e["successes"]) / (nc + ne)
            se = math.sqrt(max(1e-12, pooled * (1.0 - pooled) * (1.0 / nc + 1.0 / ne)))
            z = abs(pe - pc) / se
            p_value = math.erfc(z / math.sqrt(2.0))

        return {
            "control": {
                "count": int(nc),
                "success_rate": round(pc, 4),
                "avg_cost_usd": round(c["total_cost"] / nc, 6) if nc > 0 else 0.0,
                "avg_quality": round(c["total_quality"] / nc, 4) if nc > 0 else 0.0,
            },
            "experiment": {
                "count": int(ne),
                "success_rate": round(pe, 4),
                "avg_cost_usd": round(e["total_cost"] / ne, 6) if ne > 0 else 0.0,
                "avg_quality": round(e["total_quality"] / ne, 4) if ne > 0 else 0.0,
            },
            "p_value": round(p_value, 4),
            "statistically_significant": p_value < 0.05,
        }

    def get_metrics(self) -> dict[str, Any]:
        """Return aggregated routing distribution, savings, and bandit telemetry."""
        with self._lock:
            return {
                "total_decisions": sum(self._model_counts.values()),
                "model_distribution": dict(self._model_counts),
                "strategy_distribution": dict(self._strategy_counts),
                "estimated_cost_saved_usd": round(self._total_cost_saved_usd, 6),
                "bandit": self.bandit_router.get_metrics(),
            }


__all__ = [
    "AdvancedRouter",
    "ModelExecutor",
    "RoutingDecision",
    "RoutingOutcome",
    "RoutingStrategy",
]
