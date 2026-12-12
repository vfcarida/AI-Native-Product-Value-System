# Realism Validation Methodology (W6-01)

`RealismEvaluator` (`src/product_value_system/simulation/realism_evaluator.py`) quantifies whether synthetic customer transcripts behave plausibly before product teams act on them.

## Four Weighted Realism Dimensions (0–100 Scale)

| Metric | Default Weight | What It Measures | Failure Signals Penalized |
| --- | --- | --- | --- |
| `response_diversity` | `0.25` | Unique response ratio + pairwise token Jaccard distance across utterances | Parroted, templated, or near-duplicate responses |
| `demographic_consistency` | `0.25` | Alignment between persona profile (age, risk tolerance, tech fluency) and language | Age-claim mismatches (`"I am 22"` by a 71-year-old), out-of-character slang by senior/conservative personas |
| `interaction_plausibility` | `0.30` | Substantive, grounded reasoning free of impossible claims or LLM artifacts | Prompt leaks (`"As an AI language model"`), impossible capability hallucinations (`time travel`, `1000% guaranteed`), terse non-answers |
| `conversational_coherence` | `0.20` | Topical continuity across turns without abrupt self-contradictions | Same speaker flipping abruptly from `"love"` to `"hate"`, excessive parroting (>85% overlap) |

The weighted composite `overall_score` passes when `overall_score >= threshold` (default **`70.0`**).

## Baseline Distribution Alignment (KL Divergence)

When a reference feedback baseline is supplied, `compare_to_baseline(synthetic_responses, real_responses)` classifies utterances into `{positive, neutral, negative}` and computes:

- **Smoothed KL Divergence:** $D_{\text{KL}}(P_{\text{synthetic}} \parallel Q_{\text{reference}})$ with target **`< 0.30`**.
- **Sentiment Alignment:** $1 - \frac{1}{2} \sum_c |P_c - Q_c|$ with target **`>= 0.70`**.
- **Lexical Overlap:** Vocabulary Jaccard overlap across content tokens.

### Offline Proxy Baselines vs. Live Human User Studies

- **Included in CI (`$0`, deterministic):** `tests/fixtures/real_user_baselines/ai_assistant_feedback.jsonl` and `feature_feedback_baseline.jsonl` contain **30 clearly-labeled `synthetic_proxy_baseline` entries each** for repeatable offline KL-divergence verification (observed offline score: **`96.03/100`**, **`KL = 0.1519`**, **`sentiment_alignment = 0.75`**).
- **Required Before High-Stakes Production Decisions (Human Calibration Protocol):**
  1. Collect >= 30 consent-approved real customer responses for the target domain and strip all PII.
  2. Replace the proxy JSONL path in `config/simulation.yaml` (`realism_evaluation.baseline_data_dir`).
  3. Have **3+ human UX/product evaluators** blindly rate a stratified sample of >= 20 synthetic vs. real transcripts on a 1–5 realism rubric and verify inter-rater agreement (Fleiss' kappa >= 0.60) and mean realism >= 3.5/5.0 (> 70%).

## Running Realism Validation & Generating Reports

```python
import json
from pathlib import Path
from product_value_system.simulation import PersonaManager, RealismEvaluator, ScenarioRunner

pm = PersonaManager()
runner = ScenarioRunner()
evaluator = RealismEvaluator(threshold=70.0)

personas = (await pm.list_personas())[:10]
result = await runner.run_scenario(runner.load_scenario("feature_feedback_ai_assistant"), personas)

baseline = [
    json.loads(line)["response"]
    for line in Path("tests/fixtures/real_user_baselines/ai_assistant_feedback.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip()
]
score = await evaluator.evaluate(result, real_user_baseline={"responses": baseline})
print(evaluator.generate_report([score]))
```

## Graceful Degradation Guarantees

- Missing or empty baselines do **not** fail evaluation; core metrics are computed and a warning is attached (`score.warnings`).
- Corrupted simulation objects never crash callers: `evaluate()` catches unexpected errors and returns `RealismScore(overall_score=0.0, meets_threshold=False)` with a diagnostic warning.
