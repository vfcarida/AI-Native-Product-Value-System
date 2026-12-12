# Scenario Design Guide (W6-01)

`ScenarioRunner` loads declarative YAML (or JSON) scenarios from `src/product_value_system/simulation/scenarios/` covering **50 pre-built product validation scenarios across 6 categories**.

## Scenario Library Coverage

| Category | Directory | Count | Typical Use Case |
| --- | --- | --- | --- |
| Feature Validation | `scenarios/feature_validation/` | 10 | Concept appeal, adoption blockers, trust & workflow fit |
| Usability Testing | `scenarios/usability_testing/` | 10 | Onboarding clarity, IA navigation, error recovery, mobile tables |
| Value Proposition | `scenarios/value_proposition/` | 10 | Pricing tiers, switching costs, ROI credibility, privacy positioning |
| Edge Cases | `scenarios/edge_cases/` | 10 | Slow 3G drops, accidental deletion, quota limits, AI inaccuracies |
| Group Decision | `scenarios/group_decision/` | 5 | Multi-persona buying committees, team migrations, board votes |
| Accessibility | `scenarios/accessibility/` | 5 | Screen readers, keyboard-only, 200% zoom, cognitive load, motor targets |
| **Total** | | **50** | |

## YAML Schema

```yaml
id: feature_feedback_ai_assistant
name: AI Writing Assistant Feature Feedback
category: feature_validation
description: "W6-01 feature validation simulation scenario: AI Writing Assistant Feature Feedback."
task: >-
  Evaluate an AI writing assistant integrated inside the product workspace,
  discussing perceived productivity gains, tone control, trust in suggestions,
  and willingness to adopt.
required_personas: 1
expected_duration_minutes: 5
complexity: medium
max_turns: 4
expected_outcomes:
  - Persona-grounded reaction reflecting demographic and psychographic constraints
  - Explicit articulation of perceived value, friction, or adoption blockers
  - Actionable improvement suggestion usable by product discovery teams
success_criteria:
  - Realism score >= 70.0 across diversity, consistency, plausibility, and coherence
  - Zero hallucinated impossible product capabilities
  - Clear synthesis of sentiment and concrete product recommendations
metadata:
  wave: W6-01
  synthetic_disclaimer: true
```

## 10 Example Scenarios Across All 6 Categories

1. **`feature_feedback_ai_assistant`** (`feature_validation`, medium) — AI writing assistant productivity, tone control, and adoption trust.
2. **`feature_offline_sync_mode`** (`feature_validation`, high) — Offline-first editing with conflict resolution under intermittent connectivity.
3. **`usability_first_run_onboarding`** (`usability_testing`, low) — First 5 minutes from sign-up to first completed task without docs.
4. **`usability_bulk_import_wizard`** (`usability_testing`, high) — 500-row CSV import with mismatched headers, warnings, and undo safety.
5. **`value_prop_freemium_vs_pro`** (`value_proposition`, medium) — Evaluating what genuinely justifies upgrading from free to paid Pro.
6. **`value_prop_privacy_first_positioning`** (`value_proposition`, medium) — Impact of zero-data-retention guarantees on enterprise trust.
7. **`edge_slow_3g_connectivity`** (`edge_cases`, high) — Repeated network drops during critical submission and draft preservation.
8. **`edge_ambiguous_ai_hallucination`** (`edge_cases`, high) — Detecting subtle AI metric errors and measuring citation expectations.
9. **`group_b2b_buying_committee`** (`group_decision`, high, 4 personas) — Engineering, security, finance, and end-user pilot approval debate.
10. **`accessibility_screen_reader_flow`** (`accessibility`, high) — ARIA labels, landmark navigation, live toast announcements, and form error narration.

## Executing Single & Parallel Batch Scenarios

```python
from product_value_system.simulation import PersonaManager, ScenarioRunner

pm = PersonaManager()
runner = ScenarioRunner(parallel_limit=5, timeout_seconds=300.0)

personas = (await pm.list_personas())[:6]
scenario = runner.load_scenario("feature_feedback_ai_assistant")
single_result = await runner.run_scenario(scenario, personas)

# Concurrent batch execution with bounded semaphore
batch_scenarios = runner.list_scenarios(category="edge_cases")[:5]
batch_results = await runner.run_batch(batch_scenarios, personas, max_concurrency=5)
```

## Result Size & Timeout Guardrails

- Every `ScenarioSimulationResult` stays under **100 KB** (`MAX_RESULT_BYTES`) when serialized via `result.serialized_size_bytes()`.
- Exceeding `timeout_seconds` cleanly stops further turns and returns the partial transcript (`success=False`, `partial_failure=True`) rather than discarding work.
