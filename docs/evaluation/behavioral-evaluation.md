# Behavioral Agent Evaluation Guide (W4-04 / ADR-008)

The Behavioral Agent Evaluation Framework complements single-trajectory rubric grading ([W4-01](trajectory-evaluation.md)) with **cross-trajectory behavioral intelligence**: tool usage efficiency and redundancy detection, reasoning style classification and anti-pattern discovery, error recovery resilience, decision consistency checking, and non-parametric statistical regression gating.

> [!NOTE]
> **Repository Adaptation**: Because `evaluation/evaluator.py`, `utils/config.py`, and `ci/eval_gate.py` do not exist in this repository, W4-04 integrates natively via:
> - Stateless analyzers and public exports in `product_value_system.evaluation` (without breaking any prior W2-01/W4-01 exports).
> - Opt-in YAML contract [behavioral_evaluation.yaml](../../config/behavioral_evaluation.yaml) (`enabled: false` default for Wave 4; env override `ENABLE_BEHAVIORAL_EVALUATION=true`) validated strictly by `BehavioralEvaluationConfigFile` in [config_schemas.py](../../src/product_value_system/contracts/config_schemas.py).
> - CI/CD CLI gate [behavioral_eval_gate.py](../../scripts/behavioral_eval_gate.py) wired into [.github/workflows/eval-gate.yml](../../.github/workflows/eval-gate.yml).

---

## 1. Architecture Overview

```mermaid
flowchart LR
    Traj["W4-01 Trajectories\n(JSON / JSONL)"] --> Eval["BehavioralEvaluator\n(>=60% analyzer fault tolerance)"]
    Eval --> TU["ToolUsageAnalyzer\n(weight 0.30)"]
    Eval --> RP["ReasoningPatternDetector\n(weight 0.25)"]
    Eval --> ER["ErrorRecoveryEvaluator\n(weight 0.25)"]
    Eval --> DC["DecisionConsistencyChecker\n(weight 0.20)"]
    TU --> Prof["BehavioralProfile\n(<50 KiB JSON + top-5 optimizations)"]
    RP --> Prof
    ER --> Prof
    DC --> Prof
    Base["Baseline Profile JSON\n(max age 30 days)"] --> Reg["BehavioralRegressionDetector\n(Mann-Whitney U / KS)"]
    Prof --> Reg
    Reg --> Gate["scripts/behavioral_eval_gate.py\n(CI exit 0 / 1)"]
```

Related docs: [Optimization Playbook](optimization-playbook.md) · [Trajectory Evaluation Guide](trajectory-evaluation.md) (W4-01) · [Pattern Library Guide](../agents/pattern-library.md) (W4-02) · [Enhanced Harness Guide](../orchestration/enhanced-harness.md) (W4-03).

---

## 2. Behavioral Metrics Reference (20+ Tracked Metrics)

### Tool Usage (`ToolUsageMetrics` — [tool_usage_analyzer.py](../../src/product_value_system/evaluation/tool_usage_analyzer.py))
| Metric | Range / Unit | Interpretation |
| --- | --- | --- |
| `total_calls` / `calls_by_tool` | integer count | Total and per-tool call volume across analyzed trajectories |
| `success_rate_by_tool` / `overall_success_rate` | `0.0–1.0` | Fraction of tool invocations without error or `result.success == false` |
| `success_rate_by_context` | `0.0–1.0` | Success rate bucketed by `tool(sorted_arg_keys)` schema signature |
| `redundant_calls` / `redundant_by_tool` | integer count | Repeated identical `(action, action_input)` occurring within `redundancy_threshold_seconds` after a successful prior call (failed-call retries are excluded) |
| `redundancy_rate` | `0.0–1.0` | `redundant_calls / total_calls` (target `< 0.10`) |
| `avg_latency_by_tool` / `latency_percentiles_by_tool` | `ms` | `mean`, `p50`, `p95`, and `p99` duration per tool |
| `optimal_sequences` | ranked list | Consecutive non-redundant `tool_a -> tool_b` transitions ranked by trajectory success rate |
| `optimal_selection_score` | `0.0–1.0` | `0.55 * overall_success_rate + 0.45 * (1 - redundancy_rate)` |

### Reasoning Patterns (`ReasoningPatternMetrics` — [reasoning_pattern_detector.py](../../src/product_value_system/evaluation/reasoning_pattern_detector.py))
| Metric | Range / Unit | Interpretation |
| --- | --- | --- |
| `primary_pattern` | enum | Dominant style: `exploratory`, `exploitative`, or `hybrid` |
| `pattern_distribution` / `pattern_frequency` | `0.0–1.0` / count | Proportion and volume per reasoning class |
| `pattern_stability_score` | `0.0–1.0` | `1 - normalized_shannon_entropy` (`1.0` = single consistent style) |
| `success_by_pattern` | `0.0–1.0` | Trajectory success rate broken down by reasoning class |
| `success_correlation` | `-1.0..1.0` | Point-biserial correlation between each style indicator and trajectory success |
| `reasoning_structures` | count map | Thought tags: `hypothesis_testing`, `decomposition`, `verification`, `comparison`, `reflection`, `direct_execution` |
| `detected_antipatterns` / `antipattern_counts` | labels / counts | Detects `hasty_generalization`, `circular_reasoning`, `analysis_paralysis`, `blind_retry`, and `ungrounded_conclusion` |

### Error Recovery (`ErrorRecoveryMetrics` — [error_recovery_evaluator.py](../../src/product_value_system/evaluation/error_recovery_evaluator.py))
| Metric | Range / Unit | Interpretation |
| --- | --- | --- |
| `total_errors` / `error_rate` | count / ratio | Total failed steps and mean errors per trajectory |
| `recovered_errors` / `recovery_rate` | count / `0.0–1.0` | Share of errors followed by a non-error recovery step (prior to abort) |
| `recovery_time_ms` / `avg_recovery_steps` | `ms` / steps | Mean elapsed time and step span between error and recovery |
| `strategy_distribution` | `0.0–1.0` | Mix of immediate responses: `retry`, `adapt`, `degrade`, `fail` |
| `resilience_score` | `0.0–1.0` | Rewards adaptation (`1.0`), retry (`0.90`), and graceful degradation (`0.80`) over aborts (`0.0`) |
| `recovery_trend` | `-1.0..1.0` | Second-half minus first-half recovery rate across ordered errors (`> 0` improving) |

### Decision Consistency (`ConsistencyMetrics` — [decision_consistency_checker.py](../../src/product_value_system/evaluation/decision_consistency_checker.py))
| Metric | Range / Unit | Interpretation |
| --- | --- | --- |
| `decision_consistency_score` | `0.0–1.0` | Weighted majority-action share across comparable similar-state clusters (`size >= 2`) |
| `state_consistency_score` | `0.0–1.0` | Share of similar-state clusters with 100% unanimous actions |
| `similar_state_groups` | integer count | Number of normalized canonical clusters with `>= 2` decisions |
| `contradictions_count` / `contradictions` | count / samples | Opposite action pairs taken in equivalent states (e.g., `approve`/`reject`, `allow`/`deny`, `promote`/`rollback`) |
| `temperature_sensitivity` / `consistency_by_temperature` | `0.0–1.0` | Range (`max - min`) of consistency scores across distinct `metadata.temperature` values |

---

## 3. Configuration & Feature Flag

Edit [behavioral_evaluation.yaml](../../config/behavioral_evaluation.yaml). Wave 4 ships opt-in (`behavioral_evaluation.enabled: false`):

```bash
export ENABLE_BEHAVIORAL_EVALUATION=true
```

Key sections:
- `behavioral_evaluation`: `enabled`, `min_trajectories` (default `10`; profiles below `max(5, min_trajectories)` are flagged `insufficient_data: true`), per-analyzer toggles, `redundancy_threshold_seconds` (`5.0`), `similarity_threshold` (`0.85`), and composite weights (`0.30 / 0.25 / 0.25 / 0.20`).
- `regression_detection`: `statistical_test` (`mann_whitney` or `kolmogorov_smirnov`), `significance_level` (`0.05`), directional adverse thresholds (`tool_usage_redundancy_increase: 0.15`, `tool_success_rate_decrease: 0.10`, `consistency_score_decrease: 0.10`, `error_recovery_rate_decrease: 0.20`, `resilience_score_decrease: 0.15`, `pattern_stability_decrease: 0.25`, `overall_score_decrease: 10.0`), and blocking severities (`["critical"]`).
- `baselines`: `storage_path`, `max_age_days` (`30`, emits `stale_baseline: true` warning beyond threshold), and `auto_update`.

---

## 4. CI/CD Regression Gate Setup

Run locally or in CI via [behavioral_eval_gate.py](../../scripts/behavioral_eval_gate.py):

```bash
python scripts/behavioral_eval_gate.py \
  --trajectories tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl \
  --baseline tests/fixtures/behavioral_baselines/discovery_agent_baseline.json \
  --agent-type discovery \
  --output behavioral_eval_results.json
```

- **Bootstrap mode**: If `--baseline` does not exist yet, `BehavioralRegressionDetector` records `bootstrapped=True`, writes the initial baseline JSON, and exits `0`.
- **Blocking behavior**: Exits `1` only when `regression.detected` is `True`, `blocking.enabled` is `True`, and `regression.severity` appears in `blocking.severity_to_block`.
- **Refreshing a baseline**: Pass `--update-baseline` after a verified release (only writes when the gate passes), or call `detector.reset_baseline(new_profile, save_path=...)`.
- **Committed workflow**: [.github/workflows/eval-gate.yml](../../.github/workflows/eval-gate.yml) runs the deterministic behavioral integration/validation tests and executes the CLI gate against [discovery_agent_trajectories.jsonl](../../tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl) and [discovery_agent_baseline.json](../../tests/fixtures/behavioral_baselines/discovery_agent_baseline.json).

> [!IMPORTANT]
> **Synthetic Fixtures Disclosure**: Baseline fixtures ([discovery_agent_baseline.json](../../tests/fixtures/behavioral_baselines/discovery_agent_baseline.json), [validation_agent_baseline.json](../../tests/fixtures/behavioral_baselines/validation_agent_baseline.json)) and synthetic regressions ([tool_usage_regression.json](../../tests/fixtures/synthetic_regressions/tool_usage_regression.json), [consistency_regression.json](../../tests/fixtures/synthetic_regressions/consistency_regression.json)) are zero-PII deterministic fixtures derived from synthetic reference trajectories. Re-bootstrap production baselines from real captured W4-01 agent logs once `ENABLE_TRAJECTORY_CAPTURE=true` and `ENABLE_BEHAVIORAL_EVALUATION=true` are enabled in staging/production.

---

## 5. Python API Quickstart

```python
from product_value_system.evaluation.behavioral_evaluator import (
    BehavioralEvaluator,
    load_trajectories_from_jsonl,
)
from product_value_system.evaluation.behavioral_metrics import BehavioralProfile

trajectories = load_trajectories_from_jsonl(
    "tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl"
)
evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")
profile = await evaluator.analyze(trajectories, agent_type="discovery")
print(BehavioralEvaluator.format_report(profile))

baseline = BehavioralProfile.load(
    "tests/fixtures/behavioral_baselines/discovery_agent_baseline.json"
)
comparison = await evaluator.compare_profiles(baseline, profile)
print(comparison.summary)
```

Custom analyzers can be plugged into `BehavioralEvaluator(..., extra_analyzers={"my_check": fn})` without altering the core class. If an analyzer raises, evaluation continues and reports `failed_analyzers` as long as `>= 60%` of enabled analyzers succeed.

See source definitions for full typed signatures: [behavioral_metrics.py](../../src/product_value_system/evaluation/behavioral_metrics.py), [behavioral_regression_detector.py](../../src/product_value_system/evaluation/behavioral_regression_detector.py), and [behavioral_evaluator.py](../../src/product_value_system/evaluation/behavioral_evaluator.py).
