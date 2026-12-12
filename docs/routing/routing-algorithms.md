# Model Routing Algorithms Deep-Dive (W6-04)

This document explains the mathematical models and optimization algorithms behind the W6-04 Advanced Model Routing Framework (`src/product_value_system/routing/`).

---

## 1. Heuristic Task Complexity Scoring

`TaskComplexityAnalyzer` extracts five normalized feature signals in `< 1 ms` without external network calls:

1. **Prompt length (`w = 0.30`)**: Piecewise linear scaling from `short = 100` chars (`0.30`) to `long = 1000` chars (`1.00`).
2. **Sentence count (`w = 0.20`)**: Piecewise linear scaling from `few = 3` sentences (`0.30`) to `many = 15` sentences (`1.00`).
3. **Code presence (`w = 0.20`, `+20` bonus)**: Regex detection of fenced code blocks and language constructs (`def`, `class`, `SELECT ... FROM`, `function`).
4. **Structured data (`w = 0.15`, `+15` bonus)**: Detection of JSON objects, Markdown tables, YAML mappings, XML tags, and schema keywords.
5. **Keyword complexity & technical constraints (`w = 0.15`)**: Differentiates simple extraction tasks (`summarize`, `extract`, `classify`) from multi-constraint engineering or mathematical reasoning (`design`, `prove`, `consensus`, `scalability`, `theorem`).

Scores are clamped to `[0, 100]` and mapped to:
- `SIMPLE`: `0–33`
- `MEDIUM`: `34–66`
- `COMPLEX`: `67–100`

Confidence increases monotonically with distance from tier boundaries (`33` and `66`). For ambiguous tasks, `analyze_with_llm()` optionally delegates to a classifier LLM with automatic heuristic fallback.

---

## 2. Bayesian Quality Prediction

`QualityPredictor` estimates expected quality $q(m, t, d) \in [0, 1]$ for model $m$, complexity tier $t$, and domain $d$:

1. **Benchmark Prior ($q_0$)**: Starts from `ModelMetadata.quality_benchmarks[d]` and applies a complexity-mismatch penalty whenever `tier(m) < tier(task)` (e.g., `-0.18` base and `-0.06` extra for `math`/`coding`/`reasoning` when a `SIMPLE` model receives a `COMPLEX` task).
2. **Empirical Bayes Shrinkage**: As $n$ production observations with sample mean $\bar{q}$ arrive via `update_history()`, the point estimate shrinks smoothly:

$$
\hat{q} = \frac{w_0 \cdot q_0 + n \cdot \bar{q}}{w_0 + n}
$$

3. **Calibrated 95% Confidence Interval**: Using effective sample size $n_{\text{eff}} = n_{\text{prior}} + n$:

$$
\text{CI}_{95\%} = \hat{q} \pm \min\left(0.25, \max\left(0.015, 1.96 \sqrt{\frac{\max(0.01, \hat{q}(1-\hat{q}))}{n_{\text{eff}}}}\right)\right)
$$

Cold-start unregistered models ($n_{\text{eff}} = 0$) receive conservative priors (`0.72`) and wide intervals (`±0.25`), narrowing automatically as production evaluations accumulate.

---

## 3. 3D Pareto Frontier & Multi-Objective Cost Optimization

For every candidate model $m$, `CostOptimizer` evaluates the triplet $(\text{quality}_m \uparrow,\ \text{cost}_m \downarrow,\ \text{latency}_m \downarrow)$ where:

$$
\text{cost}_m = \frac{\text{prompt\_tokens} + \text{expected\_completion\_tokens}(t)}{1000} \cdot \text{price\_per\_1k}_m
$$

Model $A$ **Pareto-dominates** model $B$ iff:

$$
Q_A \ge Q_B \;\land\; C_A \le C_B \;\land\; L_A \le L_B
$$

with at least one strict inequality.

- **`COST_OPTIMIZED` (`select_cheapest`)**: Filters the non-dominated Pareto frontier by `quality >= min_quality`, `cost <= max_cost`, and `latency <= max_latency`, then selects `argmin(cost)`.
- **`PARETO_OPTIMAL` (`select_weighted`)**: Min-max normalizes quality, inverted cost, and inverted latency across eligible frontier models and maximizes $w_Q \tilde{Q} + w_C (1 - \tilde{C}) + w_L (1 - \tilde{L})$.

---

## 4. Contextual Thompson Sampling Bandit

`ThompsonSamplingRouter` models each `(context, model)` arm with a conjugate **Beta-Bernoulli** posterior $\text{Beta}(\alpha, \beta)$ initialized at uniform prior $\text{Beta}(1, 1)$:

1. **Cold-start guard**: While any candidate has `sample_count < min_samples_per_model`, select the least-sampled candidate deterministically.
2. **Epsilon-greedy exploration**: With probability $\varepsilon$ (default `0.05`), pick uniformly at random to remain responsive to non-stationary model updates.
3. **Thompson draw**: Sample $\theta_m \sim \text{Beta}(\alpha_m, \beta_m)$ and select $\arg\max_m \theta_m$.
4. **Posterior update**: On feedback, a request succeeds iff `success=True` and (when provided) `quality_score >= quality_threshold`:
   - Success: $\alpha_m \leftarrow \alpha_m + 1$
   - Failure: $\beta_m \leftarrow \beta_m + 1$
5. **Persistence & Regret**: Posteriors persist atomically to JSON (`save_state` / `load_state`, recovering safely to uniform priors if corrupted) and track rolling regret against the context oracle over `regret_window_requests`.

---

## 5. Offline Validation Summary

Evaluated offline on deterministic curated workloads (`tests/fixtures/routing_golden_dataset.jsonl` — 1,000 samples — and `tests/fixtures/routing_eval_dataset.jsonl` — 500 samples):

- **Cost Reduction (`COST_OPTIMIZED`)**: **67.66%** vs. always-`claude-opus-4` baseline (`\$5.386` -> `\$1.742` per 1,000 requests), exceeding the `> 65%` target.
- **Quality Preservation**: **4.09%** degradation vs. always-`claude-opus-4` (`0.9485` -> `0.9097`) and `< 3%` vs. `gpt-4-turbo`, well within the `< 5%` target.
- **Complexity Classification Accuracy**: **96.40%** on the 1,000-sample benchmark (`> 85%` target).
- **Bandit Convergence**: Converges to `> 85%` optimal model selection within 1,000 requests (`> 80%` target).

> *Note*: Offline validation uses curated ground-truth quality rubrics and deterministic cost estimation at `\$0` API spend. Live provider quality and latency validation is supported via `pytest -m integration_real` when provider API keys are configured.
