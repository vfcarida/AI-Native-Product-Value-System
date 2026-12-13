# Causal Attribution Methods Reference (W7-03 / CAP-003)

> Isolating the true causal impact of AI recommendations from confounding selection bias, organic growth trends, and seasonality.

## 1. Automatic Method Selection (`method="auto"`)

`CausalAttributionModel._select_best_method()` inspects incoming cohort/time-series data and selects the strongest valid identification design:

| Data Signature | Selected Method | Identification Assumption |
|---|---|---|
| `assignment_score` + `cutoff_threshold` present | **RDD** (`regression_discontinuity`) | Continuity of potential outcomes at threshold |
| Control group (`used_ai_recommendation` both True/False) + `period` (`pre`/`post`) or time series | **DiD** (`difference_in_differences`) | Parallel trends between treated & control pre-launch |
| Control group without pre/post time dimension | **PSM** (`propensity_score_matching`) | Conditional independence given observed covariates |
| Longitudinal `date` + `intervention_date` without control group | **ITS** (`interrupted_time_series`) | Stable pre-intervention linear trend without concurrent shocks |

## 2. Propensity Score Matching (PSM)

- **When to use**: Observational rollouts where teams self-select into adopting AI recommendations (e.g., `value_chain_strategy`, `pricing_packaging_strategy`).
- **Implementation**:
  1. One-hot encodes categorical covariates (e.g., `industry`) and standardizes numeric covariates (`StandardScaler`).
  2. Estimates propensity score $e(X) = P(T=1 \mid X)$ via `LogisticRegression(max_iter=1000)`.
  3. Matches each treated unit to its nearest control unit in propensity space (`NearestNeighbors`).
  4. Computes ATT $\hat{\tau} = \frac{1}{N_1}\sum_{i \in T}(Y_i - Y_{m(i)})$, paired $t$-test $p$-value, seeded bootstrap 95% CI, and propensity balance score $1 - \overline{|d|}$.
- **Attribution Confidence**: $\text{clip}((1 - p) \times \text{balance\_score},\ 0,\ 1)$.

## 3. Difference-in-Differences (DiD)

- **When to use**: Feature launches and onboarding experiments with both treated/control cohorts and pre/post measurement periods (`market_positioning`, `user_onboarding_optimization`).
- **Implementation**:
  - Estimator: $\hat{\tau} = (\bar{Y}_{1,\text{post}} - \bar{Y}_{1,\text{pre}}) - (\bar{Y}_{0,\text{post}} - \bar{Y}_{0,\text{pre}})$.
  - Counterfactual: $\hat{Y}^{\text{cf}}_{1,\text{post}} = \bar{Y}_{1,\text{pre}} + (\bar{Y}_{0,\text{post}} - \bar{Y}_{0,\text{pre}})$.
  - Standard Error: 4-cell Welch SE $\sqrt{\frac{s_{11}^2}{n_{11}} + \frac{s_{10}^2}{n_{10}} + \frac{s_{01}^2}{n_{01}} + \frac{s_{00}^2}{n_{00}}}$ with exact two-sided $t$-test (`df = N - 4`).

## 4. Regression Discontinuity Design (RDD)

- **When to use**: Threshold-based AI rollout policies such as team maturity score or readiness cutoffs (`technical_implementation`, `legacy_modernization_plan`).
- **Implementation**:
  - Filters observations inside $|x - c| \le \text{bandwidth}$ and fits local linear interaction OLS:
    $$Y = \beta_0 + \tau D + \beta_1 (x - c) + \beta_2 D(x - c) + \varepsilon$$
  - Extracts exact OLS contrast $\hat{\tau}$ at $x = c$, residual variance $\hat{\sigma}^2$, exact $\text{SE}(\hat{\tau})$, $p$-value, 95% CI, and left/right sample symmetry balance.

## 5. Interrupted Time Series (ITS)

- **When to use**: Platform-wide changes lacking a holdout control group (e.g., global `testing_strategy` or `cloud_finops_architecture`).
- **Implementation**:
  - Fits segmented OLS regression:
    $$Y_t = \beta_0 + \beta_1 t + \beta_2 D_t + \beta_3 (t - t_0) D_t + \varepsilon_t$$
  - Computes mean post-period causal effect via exact linear contrast $c = [0, 0, 1, \overline{t_{\text{post}} - t_0}]$ with exact covariance $\hat{\sigma}^2 c^\top (X^\top X)^{-1} c$, reporting both `level_shift` ($\beta_2$) and `slope_change` ($\beta_3$) in `AttributionResult.diagnostics`.

## 6. Polarity & Statistical Significance Safeguards

- Always interpret `treatment_effect` together with `OutcomeDefinition.direction` (`HIGHER_IS_BETTER` vs. `LOWER_IS_BETTER`). For defect density or unit cost metrics, a **negative** treatment effect with `p < 0.05` is a verified causal improvement.
- Require `attribution_confidence >= 0.70` for executive ROI reporting and `>= 0.50` before the learning loop mutates production prompt/model parameters.
