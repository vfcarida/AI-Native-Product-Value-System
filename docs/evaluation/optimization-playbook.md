# Agent Behavioral Optimization Playbook (W4-04)

Use this playbook to turn findings from [behavioral-evaluation.md](behavioral-evaluation.md) into concrete, measurable engineering and prompt improvements.

---

## A. Tool Usage Optimization

### 1. Short-TTL Read-Through Caching for Redundant Calls
- **Trigger**: `tool_usage.redundancy_rate > 0.15` (same tool and canonical JSON input repeated within `5s`).
- **Action**: Wrap idempotent read tools (`query_*`, `fetch_*`, `lookup_*`) with a per-run or 5–60s TTL cache keyed by `step.action_signature()`.
- **Expected impact**: 25–40% reduction in duplicate tool calls with zero change in task success rate.

### 2. Carry Forward Tool Outputs in Working Memory
- **Trigger**: Redundant tool calls occurring just outside the 5s window in trajectories with `> 10` steps.
- **Action**: Store high-value tool results in `MemoryManager` (see [Enhanced Harness Guide](../orchestration/enhanced-harness.md)) tagged with `metadata={"importance": "high"}` so pruning retains facts instead of forcing re-fetches.
- **Expected impact**: 15–30% fewer mid-workflow re-queries on long runs.

### 3. Batch Granular Lookups into Bulk Endpoints
- **Trigger**: `calls_by_tool` shows one lookup tool invoked `>= 5` times per trajectory with single-ID arguments.
- **Action**: Expose a batch counterpart (e.g., `fetch_metrics_batch(ids=[...])`) and add one few-shot exemplar illustrating batched retrieval.
- **Expected impact**: 40–60% latency drop and lower step counts.

### 4. Reorder Cheap Filter Checks Before Slow Tools
- **Trigger**: `latency_percentiles_by_tool[tool]["p95"] >= 1500 ms` paired with frequent early rejections downstream.
- **Action**: Update the prompt workflow instructions to call fast schema/eligibility tools (`< 50 ms`) before invoking heavy retrieval or simulation tools.
- **Expected impact**: 20–40% p95 end-to-end latency reduction.

### 5. Harden Tool Input Schemas for Failing Tools
- **Trigger**: `success_rate_by_tool[tool] < 0.80` or specific `success_rate_by_context` argument combinations dropping sharply.
- **Action**: Tighten JSON Schema descriptions, add enums/date format examples (`YYYY-MM-DD`), and add deterministic pre-call argument coercion or validation errors explaining valid values.
- **Expected impact**: Recovers 50–80% of avoidable parameter-mismatch tool failures.

### 6. Promote Winning Tool Sequences to Few-Shot Exemplars
- **Trigger**: `optimal_sequences[0]` shows `success_rate >= 0.85` across `>= 5` trajectories while alternative orderings lag.
- **Action**: Embed the verified `tool_a -> tool_b` pattern in the agent template (see `src/product_value_system/agents/patterns/prompts/`).
- **Expected impact**: Raises `optimal_selection_score` and cuts variance across models.

---

## B. Reasoning Pattern Optimization

### 7. Cap Unbounded Exploration (`analysis_paralysis`)
- **Trigger**: `analysis_paralysis` appears in `reasoning_patterns.detected_antipatterns`.
- **Action**: Route scoped lookup requests to `ReActPattern` with `max_iterations: 6..8` and instruct the model to synthesize an answer once 2–3 independent evidence sources agree (see [Pattern Library Guide](../agents/pattern-library.md)).
- **Expected impact**: 15–30% fewer wasted steps and tokens.

### 8. Require Minimum Evidence Before Concluding (`hasty_generalization`)
- **Trigger**: `hasty_generalization` flagged alongside elevated failure rates on `exploitative` runs.
- **Action**: Add an explicit pre-answer checklist demanding at least one quantitative check and one counter-check before emitting `Final Answer:`.
- **Expected impact**: Higher factual accuracy and lower downstream reviewer rejection.

### 9. Break `circular_reasoning` Loops Early
- **Trigger**: `circular_reasoning` flagged due to repeated thoughts or `A -> B -> A` tool oscillation.
- **Action**: Enable `stop_on_no_progress_steps: 3` on `ReActPattern` and transition stalled tasks to `ReflexionPattern` with an injected diagnostic lesson.
- **Expected impact**: Eliminates runaway token loops and shortens failure time.

---

## C. Error Recovery & Resilience

### 10. Replace `blind_retry` with Reflection-Driven Adaptation
- **Trigger**: `blind_retry` detected or `strategy_distribution["retry"] > 0.60` while `recovery_rate < 0.70`.
- **Action**: Return structured, actionable tool error messages (e.g., `difflib` closest valid field/tool names) and pair retries with `ReflexionPattern` (`max_reflections: 2..3`) so attempts modify parameters instead of repeating identical failing inputs.
- **Expected impact**: +20–35 pp error recovery rate on recoverable faults.

### 11. Define Explicit Graceful Degradation Paths
- **Trigger**: `strategy_distribution["fail"] > 0.25` or `resilience_score < 0.65`.
- **Action**: Document secondary fallback tools (or stale-read cache paths) returning `{"quality": "partial", "degraded": true}` with clear caveats instead of aborting the entire workflow.
- **Expected impact**: Moves catastrophic aborts (`resilience=0.0`) to graceful partial responses (`resilience>=0.80`).

---

## D. Decision Consistency

### 12. Lower Temperature & Resolve Ambiguous Rubrics
- **Trigger**: `decision_consistency_score < 0.85`, `contradictions_count > 0`, or `temperature_sensitivity > 0.15`.
- **Action**: Set `temperature <= 0.2` for classification, approval, and prioritization stages, inspect each entry in `consistency.contradictions`, and add explicit tie-breaking decision rules to the system prompt.
- **Expected impact**: Eliminates contradictory `approve`/`reject` flips and lifts repeatability above 90%.

---

## Verification Loop

After applying any change from this playbook:
1. Capture a fresh batch of `>= 30` representative trajectories.
2. Run [behavioral_eval_gate.py](../../scripts/behavioral_eval_gate.py) comparing against the committed baseline.
3. Confirm the target metric improved while `overall_success_rate`, `error_recovery.recovery_rate`, and `consistency.decision_consistency_score` stayed flat or improved.
4. Refresh the baseline with `--update-baseline` only after merge/release verification passes.
