# Trajectory Evaluation Framework (W4-01)

The **W4-01 Trajectory Evaluation Framework** captures complete ReAct agent execution traces
(`observation -> thought -> action -> result`) and scores behavioral quality with structured,
pluggable rubrics and anti-pattern detectors—complementing final-output evaluation (W2-01) and the
existing EVO-012 trajectory layer ([trajectory_capture.py](../../src/product_value_system/evaluation/trajectory_capture.py),
[trajectory_eval.py](../../src/product_value_system/evaluation/trajectory_eval.py)).

## Architecture & Repository Integration

- **Data model** ([trajectory.py](../../src/product_value_system/evaluation/trajectory.py)):
  `TrajectoryStep` and `Trajectory` with compact JSON/JSONL serialization (`< 10 KB` typical),
  summary statistics (`total_steps`, `tool_calls`, `retries`, `success_rate`), and bidirectional
  conversion (`from_agent_trajectory()` / `to_agent_trajectory()`) with EVO-012 `AgentTrajectory`.
- **Async-safe capture middleware** ([trajectory_recorder.py](../../src/product_value_system/orchestrator/trajectory_recorder.py)):
  `TrajectoryRecorder` stores active run state inside a `ContextVar` so concurrent `asyncio` tasks
  sharing one recorder remain isolated. Capture defaults to **OFF** and is enabled via
  `ENABLE_TRAJECTORY_CAPTURE=true` or `TrajectoryRecorder(enabled=True)`.
- **Non-breaking `Harness` hook** ([harness.py](../../src/product_value_system/harness/harness.py)):
  Because this repository executes agent model calls through `Harness` (rather than a separate
  `orchestrator/agent_loop.py`), `Harness.invoke_model()` performs a single `get_active_recorder()`
  lookup and mirrors each completion inside a guarded `try/except` block so capture issues never
  interrupt agent execution.
- **Pluggable rubric judges** (`src/product_value_system/evaluation/judges/`):
  `BaseJudge` ABC, `JudgeResult` (native `1–5` scale with `normalized_score` projected to `0–100`),
  `ReasoningQualityJudge`, `EfficiencyJudge`, `ErrorRecoveryJudge`, and `CoherenceJudge`.
- **Aggregator & reporting** ([trajectory_evaluator.py](../../src/product_value_system/evaluation/trajectory_evaluator.py)):
  `TrajectoryEvaluator` aggregates weighted judge scores, continues if a minority of judges fails
  (succeeds whenever `>= 50%` of registered judges complete), detects 5 anti-patterns, formats
  Markdown reports (`to_markdown()` / `format_report()`), and exposes `compute_agreement_metrics()`
  backed by `judge_calibration.compute_cohens_kappa`.
- **Configuration** ([trajectory_evaluation.yaml](../../config/trajectory_evaluation.yaml)):
  Strictly validated by `TrajectoryEvaluationConfigFile` in
  [config_schemas.py](../../src/product_value_system/contracts/config_schemas.py).

## Judge Rubrics (1–5 Scale)

| Judge (`name()`) | Default Weight | Primary Signals | Penalties |
| :--- | ---: | :--- | :--- |
| `reasoning_quality` | `0.35` | Thought clarity/length, causal planning markers, observation grounding, task relevance | Circular reasoning phrases or high Jaccard similarity (`>= 0.78`), non-sequiturs, vague thoughts |
| `efficiency` | `0.25` | Successful tool ratio (`successful_tool_calls / tool_calls`), step economy vs. `expected_min_steps` (or ideal cap `8`) | Redundant identical `(action, action_input)`, alternating `A -> B -> A -> B` thrashing, excessive retries, empty no-op calls |
| `error_recovery` | `0.20` | Recovery success rate, strategy adaptation (altered action/input), explicit failure diagnosis in thought, terminal success (`4.5` baseline when error-free and successful) | Blind retries with identical failing payload, unrecovered terminal crash, high error volume |
| `coherence` | `0.20` | Adjacent step lexical continuity, transition cues, cumulative goal alignment | Amnesia cues (e.g., `"I forgot"`), repeating an already-succeeded read/search/fetch lookup, abrupt discontinuities |

## Anti-Pattern Detection

1. **Infinite loop**: Same tool action invoked `> infinite_loop_threshold` (`10`) times.
2. **Excessive retries**: Failed step count or retry transitions `> retry_threshold` (`5`).
3. **Circular reasoning**: Tautological phrasing, `>= 2` near-identical substantive thoughts (`Jaccard >= 0.78`), or an identical multi-word thought repeated `>= 3` times.
4. **Context loss**: Amnesia language in a thought or re-issuing a read/search/fetch call that already succeeded with identical arguments.
5. **Irrelevant actions**: Non-utility tool calls (`>= 2` steps, or the sole tool call) having zero lexical overlap with both the task goal and accumulated observations/results.

## Six Examples: Good vs. Bad Trajectories

1. **Optimal discovery trace (`good_trajectory_01.json`)** — *Good*: Gathers checkout metrics, inspects customer feedback grounded in the metric spike, and synthesizes a prioritized recommendation in 3 steps (`0` redundant calls, high reasoning and efficiency scores).
2. **Thorough ROI synthesis (`good_trajectory_05.json`)** — *Good*: Adds an explicit ROI comparison step between feedback retrieval and `final_answer`, referencing previous numbers at every transition.
3. **Adaptive error recovery (`error_recovery_09.json`)** — *Good*: Hits a `TimeoutError` on the 30-day warehouse query, states the root cause in Step 2's thought, falls back to the 7-day rollup endpoint, and completes cleanly (`error_recovery >= 4.0`).
4. **Redundant tool calls (`redundant_actions_14.json`)** — *Bad*: Repeats the exact same `query_*_metrics` call 4 times with terse `"try"` / `"hmm"` thoughts; penalized by `EfficiencyJudge` and `ReasoningQualityJudge`.
5. **Context loss (`context_loss_17.json`)** — *Bad*: Fetches docs successfully in Step 1, then writes `"I forgot what I found earlier"` and repeats the identical search in Steps 2 and 3; flagged by `CoherenceJudge` and `detect_anti_patterns()` (`"Context loss"`).
6. **Infinite loop & excessive retries (`infinite_loop_15.json`, `excessive_retries_18.json`)** — *Bad*: Polls an unchanged status 12 times or blindly retries a refused connection 7 times without changing inputs; triggers critical anti-patterns and fails the quality gate regardless of partial scores.

*(Additional examples—`circular_reasoning_16.json`, `irrelevant_actions_19.json`, and `unrecovered_failure_20.json`—reside under `tests/fixtures/sample_trajectories/`.)*

## Python API Usage

```python
import asyncio
from product_value_system.evaluation.trajectory_evaluator import TrajectoryEvaluator
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

async def main() -> None:
    recorder = TrajectoryRecorder(enabled=True, storage_type="memory")
    async with recorder.capture_trajectory(
        task="Analyze checkout funnel latency and conversion drop",
        agent_type="discovery",
        metadata={"expected_min_steps": 2},
    ):
        await recorder.record_step(
            observation="User asked to analyze checkout funnel latency.",
            thought="First, based on the task goal, I will query checkout latency metrics.",
            action="query_checkout_metrics",
            action_input={"window_days": 30},
            result={"p95_ms": 420, "conversion_drop_pct": 4.2},
            duration_ms=85.0,
        )
        await recorder.record_step(
            observation="Metrics returned p95_ms=420 and conversion_drop_pct=4.2.",
            thought="Therefore, based on the checkout metrics evidence, I will summarize actions.",
            action="final_answer",
            action_input={},
            result={"recommendation": "Optimize payment confirmation step."},
            duration_ms=40.0,
        )
        trajectory = await recorder.finalize(success=True)

    evaluator = TrajectoryEvaluator.from_config("config/trajectory_evaluation.yaml")
    evaluation = await evaluator.evaluate(trajectory)
    print(evaluation.to_markdown())

asyncio.run(main())
```

## Golden Trajectories & Human Calibration Protocol

- [golden_datasets/schema.json](../../golden_datasets/schema.json) and `GoldenSample` accept an
  optional `expected_trajectory` block without modifying existing SHA-256-locked datasets
  (`tests/fixtures/golden_datasets/product_value_v1.jsonl` remains untouched).
- `tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl` ships **50 synthetic
  rubric-reference trajectories** explicitly tagged `"label_source": "synthetic_rubric_reference"`.
- To complete **live human-expert calibration (AR-1.1 / AC-11 / AC-12)**:
  1. Have 3 independent domain engineers blindly score the 50 trajectories (1–5 scale for
     `reasoning_quality`, `efficiency`, and `coherence`).
  2. Replace `annotator_ratings.rater_{1,2,3}` and `reference_rating` with the anonymized human
     ratings and update `"label_source": "human_expert_panel"`.
  3. Re-run `pytest tests/validation/test_human_agreement.py -v` to verify pairwise Cohen's kappa
     `>= 0.75` and automated-vs-consensus binary agreement `>= 0.85`, inspecting
     `disagreement_indices` to refine rubric markers or weights.

## Feature Flag, CI Gate & Rollback

- **Feature flag**: `ENABLE_TRAJECTORY_CAPTURE` defaults to `false` (opt-in). To disable capture
  immediately in any environment, unset `ENABLE_TRAJECTORY_CAPTURE` or set it to `false` (no code
  redeployment required).
- **CI gate**: [.github/workflows/eval-gate.yml](../../.github/workflows/eval-gate.yml) runs the
  deterministic W4-01 unit, integration, and calibration tests (`$0`, no live LLM calls).
