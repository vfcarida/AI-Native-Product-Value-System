# Advanced Model Routing Guide (W6-04)

> **Module**: `product_value_system.routing` (`PERF-002`, `COST-001`)  
> **Release**: `v4.24.0` (backward-compatible extension of EVO-026 `ModelRouter`)  
> **Opt-in Feature Flag**: `ENABLE_ADVANCED_ROUTING=true` (default: `false` / OFF)

---

## 1. Architecture Overview

The **Advanced Model Routing Framework** sits between the execution harness / `LLMAdapter` and LLM providers, selecting the lowest-cost model that satisfies predicted quality and latency constraints while learning continuously from production feedback:

```mermaid
flowchart LR
    Prompt["Incoming Prompt + Constraints"] --> CA["TaskComplexityAnalyzer\n(0-100 score, tier, domain)"]
    CA --> QP["QualityPredictor\n(Bayesian priors + CI)"]
    QP --> CO["CostOptimizer\n(3D Pareto Frontier)"]
    CA --> TS["ThompsonSamplingRouter\n(Contextual Beta Bandit)"]
    MR["ModelRegistry\n(Metadata + Circuit Breaker)"] --> QP
    MR --> CO
    CO --> AR["AdvancedRouter\n(5 Strategies + A/B + Fallback)"]
    TS --> AR
    AR --> Exec["LLMAdapter / Harness\n(Max 2 Fallbacks)"]
    Exec --> Feedback["record_outcome() -> Bandit, QualityPredictor, Registry, PVSMetrics"]
```

### Key Components

| Component | Module | Responsibility | Target Latency |
| :--- | :--- | :--- | :---: |
| `TaskComplexityAnalyzer` | `routing/complexity_analyzer.py` | Heuristic 0–100 score (`SIMPLE` / `MEDIUM` / `COMPLEX`), domain tag, optional LLM fallback | `< 5 ms` p95 |
| `QualityPredictor` | `routing/quality_predictor.py` | Calibrated quality `[0, 1]` + 95% confidence interval with Bayesian shrinkage | `< 3 ms` |
| `CostOptimizer` | `routing/cost_optimizer.py` | Token cost estimation, 3D Pareto frontier `(quality, cost, latency)`, constrained selection | `< 1 ms` |
| `ThompsonSamplingRouter` | `routing/bandit_router.py` | Contextual Beta-Bernoulli Thompson Sampling with cold-start exploration, persistence, regret | `< 1 ms` |
| `ModelRegistry` | `routing/model_registry.py` | Multi-provider catalog, versioning, runtime enable/disable, 1-hour sliding-window circuit breaker | `< 0.5 ms` |
| `AdvancedRouter` | `routing/advanced_router.py` | Orchestrates 5 strategies, escalation fallbacks (max 2 retries), A/B testing, hot-reload | `< 10 ms` p95 |

---

## 2. Quick Start

### Standalone Routing

```python
import asyncio
from product_value_system.routing import AdvancedRouter, RoutingOutcome

async def main() -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")

    decision = await router.route(
        "Extract customer email addresses from this support ticket.",
        min_quality=0.85,
    )
    print(decision.selected_model, decision.cost_estimate.estimated_cost, decision.rationale)

    # Feed production outcome back into online learning & circuit breaker
    router.record_outcome(
        RoutingOutcome(
            decision=decision,
            actual_cost=decision.cost_estimate.estimated_cost,
            actual_latency_ms=420.0,
            success=True,
            quality_score=0.91,
        )
    )

asyncio.run(main())
```

### Opt-In Integration with `LLMAdapter` and `Harness`

Routing is **disabled by default** (`ENABLE_ADVANCED_ROUTING=false`) for safe gradual rollout:

```python
from product_value_system.adapters.llm_adapter import LLMAdapter
from product_value_system.routing import AdvancedRouter

router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
adapter = LLMAdapter(
    client=my_default_client,
    provider_clients={"anthropic": anthropic_client, "openai": openai_client},
    router=router,
    enable_routing=True,  # Or set env var ENABLE_ADVANCED_ROUTING=true
)
reply = await adapter.generate("Summarize this changelog in 3 sentences.")
```

---

## 3. Configuration Reference (`config/routing/*.yaml`)

All 5 YAML policy files are strictly validated with Pydantic v2 on startup (`RoutingConfigError` fail-fast on typos or out-of-range values) and support hot-reload via `router.reload()`:

| File | Purpose | Key Tuning Knobs |
| :--- | :--- | :--- |
| `config/routing/routing_config.yaml` | Global strategy, fallbacks, circuit breaker, A/B testing, env overrides (`dev`/`staging`/`prod`) | `default_strategy`, `fallback.max_retries`, `circuit_breaker.failure_rate_threshold`, `ab_testing.experiment_traffic_percent` |
| `config/routing/complexity_thresholds.yaml` | Score boundaries (`simple: [0,33]`, `medium: [34,66]`, `complex: [67,100]`), feature weights, domain keywords | `thresholds`, `features.*.weight`, `domains.*.keywords` |
| `config/routing/quality_requirements.yaml` | Minimum predicted quality by domain (`math: 0.90`, `coding: 0.85`, `extraction: 0.90`) and complexity tier | `by_domain`, `by_complexity` |
| `config/routing/model_mappings.yaml` | Routable model catalog (`provider`, `complexity_tier`, `cost_per_1k_tokens`, `latency_p95_ms`, `quality_benchmarks`) and escalation chains | `models`, `fallback_chains` |
| `config/routing/bandit_config.yaml` | Thompson Sampling priors, exploration minimums, persistence file, regret window | `priors`, `exploration.min_samples_per_model`, `exploration.epsilon_greedy_fallback`, `persistence.save_state` |

---

## 4. Routing Strategies & Fallback Chains

- **`complexity`**: Routes to the cheapest enabled model registered in the classified `ComplexityTier`.
- **`cost_optimized`** *(default)*: Computes the 3D Pareto frontier and selects the cheapest model satisfying `min_quality`, `max_cost`, and `max_latency`.
- **`pareto`**: Scores Pareto-optimal candidates using user preference weights (`quality_weight`, `cost_weight`, `latency_weight`).
- **`bandit`**: Contextual Beta-Bernoulli Thompson Sampling over eligible models; learns optimal routing from production feedback.
- **`cascade`**: FrugalGPT-style escalation starting with the cheapest model (`claude-haiku-4`) and escalating via `route_with_fallback()` (max 2 fallbacks, exponential backoff) on errors, timeouts, or low-quality evaluations.

---

## 5. Operations, Rollout & Rollback

1. **Gradual Rollout**: Keep `ENABLE_ADVANCED_ROUTING=false` in production initially; enable `ab_testing.enabled: true` with `experiment_traffic_percent: 10.0` (10% -> 50% -> 100%) and inspect `router.get_ab_report()`.
2. **Observability**: Pass `PVSMetrics` as `metrics_sink` to emit `total_decisions`, `fallbacks`, `model_selected`, `cost_saved_usd`, `avg_routing_latency_ms`, and `avg_quality_delta` via `pvs.get_routing_metrics_snapshot()`.
3. **Instant Rollback**: Set `ENABLE_ADVANCED_ROUTING=false` or `routing.enabled: false` and call `router.reload()` to route all traffic immediately to `default_fallback_model`.
4. **Compatibility Note**: All EVO-026 APIs (`ModelRouter`, `ComplexityClassifier`, `ContextualBanditRouter`, `FallbackHandler`) remain preserved and unaffected.
