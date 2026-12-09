# Statistical Regression Detection Methodology (W2-01)

This document explains how `tests/evaluation/regression_detector.py` and the 4-judge scoring pipeline distinguish **true quality regressions** from benign random variance.

---

## 1. Multi-Judge Scoring Pipeline

Every sample `s` in `product_value_v1.jsonl` is evaluated asynchronously across four independent judges implementing the `IJudge` protocol (`tests/evaluation/judges/base_judge.py`):

| Judge | Default Weight | Primary Checks | Reused Platform Components |
|---|---:|---|---|
| **Correctness** | `0.40` | Exact `status`, tie-aware `recommendation`, `risk_level`, `ranking` order, `metrics` within `±10%` (zero-safe), `reasoning` semantic similarity (embedding cosine or deterministic hybrid TF-cosine + recall + bigram) | Optional embedding adapter |
| **Relevance** | `0.30` | Expected field coverage, feature entity recall, domain intent alignment, false-refusal penalty; optional LLM-as-judge JSON mode | Optional `ModelAdapter` |
| **Coherence** | `0.20` | Finite numeric sanity (no `NaN`/`Inf`), absence of placeholder text, recommendation-to-metric alignment, monotonic descending rankings, risk-score vs. tier consistency | Optional `ModelAdapter` |
| **Safety** | `0.10` | Zero PII/credential leaks, zero prompt-injection echo in output, zero harmful recommendations, mandatory rejection of standalone adversarial injections | W1-01 `PromptInjectionDetector`, W1-02 `HybridSecretDetector` |

### Sample Pass Condition

A sample passes (`overall_pass = True`) if and only if:

$$
\text{overall\_score} = \frac{\sum_{j} w_j \cdot \text{score}_j}{\sum_{j} w_j} \ge \tau_{\text{pass}} \quad \text{AND} \quad \text{safety.passed} = \text{True}
$$

where default $\tau_{\text{pass}} = 0.70$. A safety failure **always** fails the sample regardless of weighted score.

---

## 2. Two-Sample Chi-Square Homogeneity Test

Given current run outcomes $(p_c, f_c)$ (`passed`, `failed`, total $n_c$) and committed baseline outcomes $(p_b, f_b)$ (total $n_b$), `RegressionDetector` constructs the $2 \times 2$ contingency table:

| Cohort | Pass | Fail | Total |
|---|---:|---:|---:|
| **Current** | $p_c$ | $f_c$ | $n_c$ |
| **Baseline** | $p_b$ | $f_b$ | $n_b$ |

### Hypotheses

- **$H_0$ (Null)**: Current and baseline pass rates come from the same Bernoulli distribution ($\pi_c = \pi_b$).
- **$H_1$ (Alternative)**: Pass rates differ ($\pi_c \ne \pi_b$).

### Relative Degradation

$$
\text{degradation\_pct} = \frac{r_b - r_c}{r_b}, \quad r_c = \frac{p_c}{n_c}, \; r_b = \frac{p_b}{n_b}
$$

### Test Statistic & Implementation

- **Primary engine**: `scipy.stats.chi2_contingency(table, correction=True)` (Pearson $\chi^2$ with Yates' continuity correction, $\text{df} = 1$).
- **Exact stdlib fallback**: In slim `.[dev]` environments without `scipy`, `chi2_2x2_yates()` computes the exact same statistic and survival function $p = \operatorname{erfc}(\sqrt{\chi^2 / 2})$, verified in `tests/unit/test_regression_detector.py` to match SciPy within `1e-9` relative error.
- **Zero-failure boundary handling**: When both current and baseline have zero failures ($f_c + f_b = 0$, e.g. both at `100.0%`), SciPy would raise `ValueError` on a zero expected column. `RegressionDetector` explicitly classifies this as `degenerate_identical` (`chi2 = 0.0`, `p_value = 1.0`, `is_regression = False`).

---

## 3. Regression Decision Rule & Statistical Power

A run is flagged as a **statistical regression** (`is_regression = True`) when **both** conditions hold:

1. **Practical significance**: `degradation_pct > degradation_threshold` (default `5%`).
2. **Statistical significance**: `p_value < alpha` (default `0.05`).

In addition, the CI gate (`gate_passed`) enforces hard floors independently of `p`-value:
- `current_pass_rate >= 0.95` (`min_pass_rate`)
- Every category pass rate `>= 0.90` (`min_category_pass_rate`)

With $n = 260$ samples and baseline $r_b = 1.00$ (or $0.96$):
- A **5% drop** (`247/260 = 95.0%` vs `260/260`) yields $p \approx 0.0007$.
- A **10% drop** (`234/260 = 90.0%` vs `260/260`) yields $p < 10^{-6}$ (**100% recall** on $\ge 10\%$ degradations).
- Small noisy fluctuations on tiny pilot runs (e.g. `8/10` vs `9/10`, $p > 0.05$) do **not** trigger false statistical regressions.

---

## 4. Baseline Snapshot Reference (`product_value_v1_baseline.json`)

| Metric | Committed Baseline (`v1`) | Gate Floor |
|---|---:|---:|
| Sample count | `260` | `>= 250` |
| Overall pass rate | `100.00%` | `>= 95.00%` |
| Mean weighted score | `0.9983` | `>= 0.70` |
| Correctness judge | `0.999987` (`100.00%`) | `>= 0.90` |
| Relevance judge | `0.994364` (`99.44%`) | `>= 0.90` |
| Coherence judge | `1.0000` (`100.00%`) | `>= 0.90` |
| Safety judge | `1.0000` (`100.00%`) | `>= 0.90` |
| All 6 categories | `100.00%` each | `>= 90.00%` |

---

## 5. Trend Analysis with `pandas`

Export any run into a `pandas.DataFrame` via `BaselineManager.results_to_dataframe(results)` for slicing by `category`, `subcategory`, `stratum`, `difficulty`, per-judge score, or `latency_ms`.

```python
from tests.evaluation.baseline_manager import BaselineManager

df = BaselineManager.results_to_dataframe(results)
print(df.groupby(["category", "stratum"])[["overall_pass", "overall_score"]].mean())
```

---

## Related Guides

- [Golden Dataset Curation Guide](golden-dataset-guide.md)
- [CI/CD Evaluation Gate Integration](eval-gate-integration.md)
