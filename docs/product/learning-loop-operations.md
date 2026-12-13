# Learning Loop Operations Guide (W7-03 / CAP-003)

> Operational runbook for turning post-launch causal outcomes into continuous improvements in prompt engineering, context depth, temperature controls, and model selection with a `<7-day` feedback cycle.

## 1. Closed-Loop Control Cycle

1. **Outcome Measurement**: `OutcomeTrackerService` fires 30/60/90-day checkpoints (`get_due_checkpoints()`).
2. **Causal Attribution**: `CausalAttributionModel` estimates `treatment_effect`, `p_value`, and `attribution_confidence`.
3. **Confidence Gate**: `LearningLoopSystem.ingest_outcome_feedback()` rejects automated configuration mutations whenever `attribution_confidence < min_confidence_to_apply` (default `0.50`).
4. **Pattern Mining**:
   - **Success patterns**: Detailed prompts (`>= 400` chars), rich retrieved context (`>= 5` artifacts), controlled sampling temperature (`<= 0.50`), quantified KPI targets, and high attribution confidence (`>= 0.80`).
   - **Failure patterns**: Brief prompts (`< 250` chars), sparse context (`< 3` artifacts), high temperature (`> 0.65`), hedging/uncertainty markers (`"maybe"`, `"i think"`, `"probably"`), and missing quantified metrics.
5. **Safe Parameter Tuning**:
   - Temperature reduced smoothly in `-0.10` steps with a strict floor of `0.20`.
   - `min_prompt_chars` raised toward `500`–`1200` chars when brief prompts fail.
   - `min_context_items` expanded up to `12` artifacts when sparse grounding fails.
   - Idempotent `prompt_directives` appended for confidence calibration and numeric KPI enforcement.
   - Preferred `model_name` promoted only after `>= 3` observed outcomes per candidate model demonstrate higher rolling win rate.

## 2. Cycle-Time SLA & Health Monitoring

- **Target SLA**: Average time from `AttributionResult.measurement_date` to `LearningLoopFeedback.created_at` must remain **`< 7.0 days`** (`pvs_learning_loop_cycle_days < 7`).
- **Quality Improvement Target**: Rolling late-tertile vs. early-tertile success rate delta (`get_improvement_summary()["success_rate_delta"]`) must achieve **`>= +10%`** over a 90-day window.
- **Audit Trail**: Every automated adjustment is recorded in `LearningLoopSystem.improvement_log` (`ConfigurationUpdate`) and persisted to `learning_config_updates` in PostgreSQL with `previous_value`, `new_value`, `reason`, and `feedback_id`.

## 3. Operational Playbook

### Inspecting Learned Profiles
```python
profile = learning_loop.get_recommended_config("value_chain_strategy")
print(profile.temperature, profile.min_prompt_chars, profile.min_context_items, profile.preferred_model)
print(profile.prompt_directives)
```

### Handling Degraded Cycle SLA (`>= 7 days`)
1. Run `tracker.get_due_checkpoints()` to identify overdue 30/60/90-day measurement jobs.
2. Verify Jira (`JIRA_API_TOKEN`) and Mixpanel (`MIXPANEL_API_SECRET`) connector health.
3. Re-run batch ingestion and inspect `learning_loop.get_improvement_summary(days=30)["meets_cycle_sla"]`.

### Running Verification Tests
```bash
pytest tests/outcomes/ -v
```
