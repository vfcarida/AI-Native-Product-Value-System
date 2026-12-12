# TinyTroupe Synthetic Customer Simulation Integration (W6-01)

This guide documents the **W6-01** synthetic customer simulation layer built on top of the repository's existing EVO-009 simulation foundation (`src/product_value_system/simulation/`).

> **Important Epistemic Disclaimer:** Synthetic customer simulation accelerates early hypothesis exploration and edge-case discovery, **not** final product-market fit sign-off. Every `ScenarioSimulationResult` and `ProductValidationReport` carries an explicit synthetic disclaimer and should be corroborated with real user interviews prior to major build investments.

## Architecture Overview

```mermaid
flowchart LR
    PM["PersonaManager\n(50 JSON templates)"] --> TI["TinyTroupeIntegration\n(optional tinytroupe + LLM adapter + offline fallback)"]
    SC["Scenario Library\n(50 YAMLs / 6 categories)"] --> SR["ScenarioRunner\n(single + bounded parallel batch)"]
    TI --> SR
    SR --> RE["RealismEvaluator\n(4 metrics + KL baseline)"]
    SR --> TR["W4-01 TrajectoryRecorder\n(opt-in trace capture)"]
    RE --> PV["ProductValidator & ValidationAgent"]
    SR --> DA["DiscoveryAgent.get_synthetic_insights()"]
```

### Backward Compatibility with EVO-009

All pre-existing EVO-009 interfaces remain 100% intact:

- `TinyTroupeAdapter`, `PersonaFactory`, `PopulationGenerator`, `SimulationValidator`, and `ScenarioRunner(adapter, factory).run_scenario(yaml_path)` / `run_hypothesis_validation(...)`.
- W6-01 extends `src/product_value_system/simulation/` with:
  - `persona_manager.py` — `Persona`, `PersonaManager`, 50 diverse JSON persona templates (`src/product_value_system/simulation/personas/`).
  - `tinytroupe_integration.py` — `TinyTroupeIntegration`, `SimulatedPersonaAgent`, retries, timeouts, and deterministic persona-grounded offline fallback.
  - `scenario_runner.py` — `Scenario`, `ScenarioSimulationResult`, `load_scenario()`, `list_scenarios()`, `run_batch()`, and overloaded `run_scenario()`.
  - `realism_evaluator.py` — `RealismEvaluator`, `RealismScore`, hallucination/inconsistency detectors, and KL-divergence baseline comparison.
  - `src/product_value_system/validation/product_validator.py` — `ProductValidator` (`validate()`, `compare_concepts()`).
  - `src/product_value_system/agents/validation_agent.py` — `ValidationAgent` (`simulate_customer_feedback()`, `test_with_personas()`, `validate_with_simulation()`).
  - `DiscoveryAgent.get_synthetic_insights()` in `src/product_value_system/agents/discovery_agent.py`.

## Configuration & Safe Opt-In Rollout

Simulation settings are validated strictly against `SimulationConfigFile` in `config/simulation.yaml`.

- **Production Safety Default:** `simulation.tinytroupe.enabled` defaults to **`false`** so deployments incur `$0` unexpected LLM spend until explicitly enabled.
- **Optional External Dependency:** `tinytroupe>=0.2.0` is declared in `pyproject.toml` under the `[simulation]` optional extra (`pip install -e ".[simulation]"`). When absent or when no `llm_adapter` is injected, `TinyTroupeIntegration` executes deterministically in offline persona-grounded mode (`$0` cost, zero network calls) unless `require_external=True` is explicitly passed.

## Quickstart Example

```python
import asyncio
from product_value_system.agents import ValidationAgent

async def main() -> None:
    agent = ValidationAgent()
    result = await agent.validate_with_simulation(
        product_concept="AI-assisted release notes summarizer with audit trail",
        num_personas=10,
        scenario_categories=["feature_validation", "value_proposition"],
    )
    print("Realism:", result["simulation_feedback"]["realism_score"])
    print("Recommendations:", result["simulation_feedback"]["recommendations"])

asyncio.run(main())
```

## Error Handling & Graceful Degradation

| Failure Mode | System Behavior |
| --- | --- |
| `tinytroupe` absent with `require_external=True` | Raises `TinyTroupeUnavailableError` with installed/missing version diagnostic |
| Transient LLM API error | Retries up to `max_retries` (default 3) with exponential backoff |
| Persistent LLM failure for one persona | Marks `agent.unavailable = True`; falls back to offline persona reply (when `fallback_on_failure=True`) or skips without crashing scenario |
| Scenario timeout | Returns partial transcript (`success=False`, `partial_failure=True`) |
| Missing real-user baseline | Evaluates core 4 realism metrics and appends a clear warning |

## Rollback Procedure

1. Set `simulation.tinytroupe.enabled: false` in `config/simulation.yaml` (or toggle the corresponding W3-03 feature flag).
2. Existing EVO-009 `DiscoveryAgent.execute()` workflows and non-simulation validators continue running unaffected with zero downtime.

## Related Guides

- [Persona Creation Guide](persona-creation-guide.md)
- [Scenario Design Guide](scenario-design-guide.md)
- [Realism Validation Methodology](realism-validation.md)
