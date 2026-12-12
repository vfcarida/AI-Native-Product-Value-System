# Experiment Design Framework Guide (W6-02 / CAP-004)

This guide covers the **W6-02 Experiment Design Framework** (`src/product_value_system/experiment/`), extending the existing EVO-016 `ABTest` and `PowerAnalyzer` foundation with rigorous power analysis, vectorized stratified sampling, frequentist and Bayesian inference, multi-armed bandit allocation, design validation, and Databricks MLflow experiment tracking.

---

## 1. Architecture & Backward Compatibility

```mermaid
flowchart LR
    PA["PowerAnalysis\n(Exact nct / norm / ncx2)"] --> FW["ExperimentDesignFramework\n(Design, Validate, YAML/JSON)"]
    SS["StratifiedSampler\n(Proportional, Neyman, Holdout)"] --> FW
    BA["BanditAllocator\n(Thompson, UCB1, Epsilon-Greedy)"] --> FW
    FW --> ST["StatisticalTests\n(Frequentist + Bayesian + Sequential)"]
    FW --> ML["MLflowExperimentTracker\n(Databricks MLflow + Async Local Fallback)"]
    SLO["W3-01 SLO Definitions\n(config/slo/slo_definitions.yaml)"] -.-> FW
```

All pre-existing EVO-016 exports (`ABTest`, `PowerAnalyzer`, `models.ExperimentDesign`, `ExperimentHypothesis`, `GuardrailMetric`, `StatisticalTestType`, `Variant`) remain 100% preserved. W6-02 adds:

| Module | Primary Classes / Functions | Responsibility |
| --- | --- | --- |
| `power_analysis.py` | `PowerAnalysis`, `PowerAnalysisResult`, `cohen_h`, `interpret_effect_size` | Exact non-central t, two-proportion z, and non-central chi-square power calculations matching R `pwr` |
| `stratified_sampler.py` | `StratifiedSampler`, `StratumDefinition`, `SamplingPlan` | Vectorized proportional & Neyman optimal sampling, holdout splits, chi-square/t-test balance diagnostics |
| `statistical_tests.py` | `StatisticalTests`, `TestResult`, `BayesianTestResult` | Welch/Student t-test, proportion z-test, chi-square, Bonferroni/BH, Lan-DeMets alpha spending, Bayesian Beta-Binomial & NIG t-test + async wrappers |
| `bandit_allocator.py` | `BanditAllocator`, `ArmState`, `BanditState` | Sub-millisecond Thompson Sampling (binary + Gaussian), UCB1, Epsilon-Greedy (decay schedules), delayed rewards, regret diagnostics |
| `design_framework.py` | `ExperimentDesignFramework`, `ExperimentDesign`, `DesignValidation` | End-to-end orchestration, pitfall validation, YAML/JSON export, SLO guardrail bridge |
| `mlflow_tracker.py` | `MLflowExperimentTracker`, `MLFLOW_AVAILABLE` | Databricks/OSS MLflow logging, background async queue, HTML report generator, automatic local JSONL fallback |

---

## 2. Power Analysis Tutorial (5+ Copy-Paste Examples)

Cohen's (1988) effect-size conventions:
- **Continuous metrics (Cohen's `d`)**: Small = `0.20`, Medium = `0.50`, Large = `0.80`.
- **Two proportions (Cohen's `h`)**: Small = `0.20`, Medium = `0.50`, Large = `0.80` (or pass `baseline_rate` + absolute lift).
- **Chi-square (Cohen's `w`)**: Small = `0.10`, Medium = `0.30`, Large = `0.50`.

### Example 1 — Small Continuous Effect (`d = 0.20`, Two-Sample t-test)
```python
from product_value_system.experiment import PowerAnalysis

pa = PowerAnalysis()
res = pa.calculate_sample_size(effect_size=0.20, alpha=0.05, power=0.80, test_type="t_test")
print(res.sample_size_per_group)  # 394 per group (788 total) — matches R pwr.t.test (393.41)
print(res.interpretation)
```

### Example 2 — Medium Continuous Effect (`d = 0.50`, Two-Sample t-test)
```python
res = pa.calculate_sample_size(effect_size=0.50, alpha=0.05, power=0.80, test_type="t_test")
print(res.sample_size_per_group)  # 64 per group (128 total) — matches R pwr.t.test (63.77)
```

### Example 3 — Large Paired Effect (`d = 0.80`, Before/After Paired t-test)
```python
res = pa.calculate_sample_size(effect_size=0.80, alpha=0.05, power=0.80, test_type="paired_t_test")
print(res.sample_size_per_group)  # 15 paired subjects — matches R pwr.t.test(..., type="paired")
```

### Example 4 — Conversion Rate Lift (`20% -> 25%`, 5pp Lift)
```python
res = pa.calculate_sample_size(
    effect_size=0.05,
    baseline_rate=0.20,
    alpha=0.05,
    power=0.80,
    test_type="z_test_proportions",
)
print(res.sample_size_per_group)  # 1,092 per group (~2,184 total)
```

### Example 5 — Multi-Category Chi-Square Test (`w = 0.30`, `df = 2`)
```python
res = pa.calculate_sample_size(effect_size=0.30, alpha=0.05, power=0.80, test_type="chi_square", df=2)
print(res.total_sample_size)  # 108 total samples — matches R pwr.chisq.test
```

### Example 6 — Minimum Detectable Effect & Achieved Power for Fixed Traffic
```python
mde = pa.calculate_detectable_effect(sample_size_per_group=500, alpha=0.05, power=0.80, test_type="t_test")
achieved = pa.calculate_power(sample_size_per_group=500, effect_size=0.20, alpha=0.05, test_type="t_test")
print(f"MDE d={mde.effect_size:.3f} | Power at d=0.20: {achieved.power * 100:.1f}%")
```

---

## 3. Stratified Sampling Guide

Stratified sampling reduces treatment-effect variance by ensuring every user segment or historical spend tier appears in equal proportion across treatment and control.

```python
import pandas as pd
from product_value_system.experiment import StratifiedSampler, StratumDefinition

sampler = StratifiedSampler()
strata = [
    StratumDefinition(name="segment", column="segment"),
    StratumDefinition(name="spend_tier", column="prior_spend", bins=4),
]

# Proportional split (50/50) with reproducible seed
treatment, control, plan = sampler.sample(
    data=users_df,
    strata=strata,
    allocation_strategy="proportional",
    treatment_proportion=0.50,
    seed=42,
)
print(f"Balanced: {plan.is_balanced} | Max imbalance: {plan.max_imbalance_pct:.2f}%")
print(plan.to_json())

# Neyman optimal allocation + 20% holdout group
treat, ctrl, holdout, opt_plan = sampler.sample_with_holdout(
    data=users_df,
    strata=[StratumDefinition("segment", "segment")],
    allocation_strategy="optimal",
    holdout_proportion=0.20,
    target_column="prior_spend",
    sample_size=2000,
    seed=42,
)
```

---

## 4. Statistical Testing Decision Tree (Frequentist vs. Bayesian)

```mermaid
flowchart TD
    Q1{"What metric type?"}
    Q1 -->|"Binary conversion rate"| Q2{"Need P(B > A) or continuous monitoring?"}
    Q1 -->|"Continuous metric (revenue, latency)"| Q3{"Need Bayesian credible interval?"}
    Q1 -->|"3+ categorical outcomes"| CHI["StatisticalTests.chi_square_test()\n(Cramer's V + expected >= 5 check)"]

    Q2 -->|"Yes (stakeholder prob / no peeking penalty)"| BB["bayesian_ab_test_proportions()\n(Beta-Binomial + PPC)"]
    Q2 -->|"No (fixed-horizon p-value / CI / OR / RR)"| ZP["z_test_proportions()\n(Wald CI + continuity option)"]

    Q3 -->|"Yes"| BT["bayesian_t_test()\n(Conjugate Normal-Inverse-Gamma)"]
    Q3 -->|"No (default unequal variances)"| WT["welch_t_test()\n(Welch-Satterthwaite + Cohen's d)"]
```

### Handling Multiple Comparisons & Interim Peeking

- **Multiple metrics / variants:** Pass all p-values through `StatisticalTests.adjust_p_values(p_values, method="bonferroni")` (strict family-wise error) or `method="benjamini_hochberg"` (FDR control).
- **Interim peeks:** Compute the exact cumulative alpha boundary at information fraction $t \in (0, 1]$ using `StatisticalTests.sequential_alpha_spending(t, alpha=0.05, method="obrien_fleming")`.

```python
from product_value_system.experiment import StatisticalTests

tests = StatisticalTests(nan_policy="omit")
freq = tests.z_test_proportions(250, 1000, 200, 1000, alpha=0.05)
bayes = tests.bayesian_ab_test_proportions(250, 1000, 200, 1000, prior_preset="weakly_informative")

print(freq.summary)
print(bayes.summary)
```

---

## 5. Multi-Armed Bandit Tutorial

Use adaptive bandits when maximizing cumulative reward *during* the experiment matters more than equal-sample statistical power across losing variants.

| Algorithm | Exploration Mechanism | Best Fit | Key Parameter |
| --- | --- | --- | --- |
| **Thompson Sampling** (`thompson_sampling`) | Posterior probability matching (Beta for binary, Gaussian NIG for continuous) | Best default for web/product A/B & multi-arm tests; resilient to delayed rewards | `prior_alpha`, `prior_beta`, `reward_type` |
| **UCB1** (`ucb1`) | Deterministic optimism: $\bar{r}_a + c\sqrt{2 \ln T / n_a}$ | Deterministic auditing requirements and guaranteed initial exploration | `exploration_parameter` (`c`) |
| **Epsilon-Greedy** (`epsilon_greedy`) | Explore uniformly with probability $\varepsilon_t$, exploit otherwise | Simple baseline and controlled traffic floor | `epsilon`, `final_epsilon`, `decay_schedule` |

```python
from product_value_system.experiment import BanditAllocator

bandit = BanditAllocator(
    arm_ids=["control", "guided_checklist", "interactive_sandbox"],
    algorithm="thompson_sampling",
    seed=42,
)

# Real-time serving (< 1ms per call)
chosen_arm = bandit.select_arm()
bandit.update(chosen_arm, reward=1.0)

# Delayed reward support (e.g. 7-day conversion events)
bandit.enqueue_delayed_reward("order-1234", chosen_arm)
bandit.resolve_delayed_reward("order-1234", reward=1.0)

print(bandit.get_convergence_diagnostics())
```

---

## 6. Orchestrating Designs & Databricks MLflow Setup

### End-to-End Orchestrator
```python
from product_value_system.experiment import (
    ExperimentDesignFramework,
    MLflowExperimentTracker,
    StratumDefinition,
)

fw = ExperimentDesignFramework.from_config("config/experiment_config.yaml")
design = fw.design_experiment(
    hypothesis="One-click checkout increases conversion rate by 5pp",
    variants=["control", "one_click_checkout"],
    expected_effect_size=0.05,
    baseline_rate=0.20,
    metrics=["conversion_rate", "revenue_per_user"],
    stratification=[StratumDefinition(name="segment", column="user_segment")],
    duration_days=14,
)

validation = fw.validate_design(design)
assert validation.is_valid, validation.warnings
print(fw.to_yaml(design))
```

### Databricks MLflow Configuration & Safe Local Fallback

`config/experiment_config.yaml` defaults to `mlflow.enabled: false` and `tracking_uri: local`, persisting structured JSONL logs and HTML/JSON artifacts under `.pvs_experiments/mlflow_fallback/` with zero external network calls.

To enable Databricks-managed MLflow in staging or production:
1. Install optional MLflow support: `pip install mlflow`.
2. Export workspace credentials via secret manager / environment:
   ```bash
   export DATABRICKS_HOST="https://<workspace>.cloud.databricks.com"
   export DATABRICKS_TOKEN="<secret-from-vault-or-eso>"
   ```
3. Set `mlflow.enabled: true` and `mlflow.tracking_uri: databricks` in `config/experiment_config.yaml`.
4. If Databricks is temporarily unreachable, `MLflowExperimentTracker` never crashes the experiment — it buffers writes locally and lets you replay them via `tracker.retry_pending()`.

---

## 7. Example Experiment Artifacts

Ready-to-use YAML templates are maintained under `tests/fixtures/example_experiments/`:
- `tests/fixtures/example_experiments/checkout_ab_experiment.yaml`
- `tests/fixtures/example_experiments/bandit_onboarding_experiment.yaml`
