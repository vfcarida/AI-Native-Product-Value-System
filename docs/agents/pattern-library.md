# Cognitive Reasoning Pattern Library (W4-02 / ADR-007)

The Agent Pattern Library provides pluggable cognitive reasoning strategies — **ReAct**, **Reflexion**, and **Tree-of-Thoughts (ToT)** — together with a deterministic sub-millisecond **`PatternSelector`** and a unified **`PatternOrchestrator`** supporting strict YAML configuration, timeouts, `ContextVar` concurrency isolation, W4-01 trajectory recording, and safe fallback to `react`.

> [!NOTE]
> All modules emit native W4-01 `Trajectory` / `TrajectoryStep` artifacts compatible with `TrajectoryRecorder` and `TrajectoryEvaluator`. See the [Trajectory Evaluation Guide](../evaluation/trajectory-evaluation.md).

---

## 1. Repository Architecture Mapping

| Logical Component | Implementation Path | Responsibility |
| --- | --- | --- |
| Base contract & adapter helpers | [base_pattern.py](../../src/product_value_system/agents/patterns/base_pattern.py) | `BasePattern`, `PatternConfig`, `PatternResult`, `LLMCallResult`, prompt loader, retry backoff on rate limits, `ModelAdapter.invoke()` / `.generate()` normalization, `ToolRegistry` / `Mapping` dispatch with timeout & `difflib` tool hints |
| ReAct pattern | [react_pattern.py](../../src/product_value_system/agents/patterns/react_pattern.py) | `ReActPattern` — `Thought -> Action -> Observation` loop, multi-format action parser, malformed-output clarification retries, max-iteration & consecutive no-progress stall guards |
| Reflexion pattern | [reflexion_pattern.py](../../src/product_value_system/agents/patterns/reflexion_pattern.py) | `ReflexionPattern`, `compute_trajectory_diff()` — episodic self-reflection over failed attempts, sync/async external verifier hook, heuristic fallback reflection when LLM reflection fails |
| Tree-of-Thoughts pattern | [tree_of_thoughts.py](../../src/product_value_system/agents/patterns/tree_of_thoughts.py) | `TreeOfThoughtsPattern`, `ThoughtNode` — `K`-branch candidate generation, `1.0–10.0` promise scoring, `top_k_branches` & `min_branch_score` pruning, FIFO `bfs` and max-heap `best_first` search, backtracking |
| Task selector | [pattern_selector.py](../../src/product_value_system/agents/patterns/pattern_selector.py) | `PatternSelector`, `PatternRecommendation`, `normalize_pattern_name()` (`"tot"` alias -> `"tree_of_thoughts"`) |
| Unified orchestrator | [pattern_orchestrator.py](../../src/product_value_system/orchestrator/pattern_orchestrator.py) | `PatternOrchestrator` (`execute()`, `from_config()`, `register_pattern()`, `list_patterns()`), timeout protection, automatic W4-01 `TrajectoryRecorder` wrapping, runtime fallback to `react` |
| Optional agent hook | [base_agent.py](../../src/product_value_system/agents/base_agent.py) | `BaseAgent.select_reasoning_pattern()` — lazy-imported helper preserving existing `BaseAgent.__init__` and adapter contracts |
| Runtime configuration | [patterns.yaml](../../config/patterns.yaml) | Strict Pydantic contract validated by `PatternsConfigFile` in [config_schemas.py](../../src/product_value_system/contracts/config_schemas.py) |

Prompt templates live in `src/product_value_system/agents/patterns/prompts/` (`react_template.txt`, `reflexion_template.txt`, `tot_template.txt`).

---

## 2. Pattern Selection Decision Tree

```mermaid
flowchart TD
    A["Incoming Task + Optional Context"] --> B{"Explicit preferred_pattern\noverride != auto?"}
    B -- Yes --> C["Use normalized override\n(confidence = 1.00)"]
    B -- No --> D{"Prior failure context,\nretry_count > 0, or\ncritical_recovery?"}
    D -- Yes --> E["Reflexion\n(confidence 0.90-0.95)"]
    D -- No --> F{"Lexical recovery / debug /\nregression / post-mortem cues?"}
    F -- Yes --> E2["Reflexion\n(confidence 0.88-0.92)"]
    F -- No --> G{"require_exploration flag or\noptimization / trade-off /\nmulti-option design cues?"}
    G -- Yes --> H["Tree-of-Thoughts\n(confidence 0.84-0.90)"]
    G -- No --> I{"Underspecified, vague, empty,\nor <= 4 tokens without cues?"}
    I -- Yes --> J["Default to ReAct\n(confidence 0.20-0.38,\ndefaulted = true)"]
    I -- No --> K{"Direct question or\nscoped lookup / metric cues?"}
    K -- Yes --> L["ReAct\n(confidence 0.72-0.91)"]
    K -- No --> J
```

### When to Choose Each Strategy

- **ReAct (`react`)**: Default low-overhead strategy for factual QA, KPI calculations, and multi-step tool retrieval where a linear sequence of grounded observations suffices (Yao et al., 2022).
- **Reflexion (`reflexion`)**: Best when prior attempts failed, retries are active (`failure_history`, `prior_errors`, `previous_attempt_failed`, `retry_count > 0`, `critical_recovery`), or a deterministic verifier rejects non-compliant output (Shinn et al., 2023).
- **Tree-of-Thoughts (`tree_of_thoughts` / alias `tot`)**: Best for open-ended architecture design, multi-objective budget/pricing optimization, scenario planning, and comparing competing alternatives with explicit promise scoring and branch pruning (Yao et al., 2023).

---

## 3. Configuration & Tuning Guide (`config/patterns.yaml`)

`PatternOrchestrator.from_config("config/patterns.yaml")` validates the file strictly against `PatternsConfigFile`:

```yaml
patterns:
  react:
    enabled: true
    max_iterations: 15
    temperature: 0.7
    stop_on_no_progress_steps: 3
    timeout_seconds: 180.0
  reflexion:
    enabled: true
    max_reflections: 3
    max_iterations: 12
    temperature: 0.6
    timeout_seconds: 240.0
  tree_of_thoughts:
    enabled: true
    branching_factor: 3
    top_k_branches: 2
    max_depth: 3
    search_strategy: best_first
    temperature: 0.8
    evaluation_temperature: 0.3
    min_branch_score: 4.0
    timeout_seconds: 300.0
pattern_selector:
  default_pattern: react
  confidence_threshold: 0.5
  low_confidence_warn_threshold: 0.3
orchestrator:
  enable_fallback: true
  fallback_pattern: react
  timeout_seconds: 300.0
  enable_trajectory_recording: true
```

### Tuning Recommendations

1. **Latency-sensitive API paths**: Set `react.max_iterations: 6..8`, `react.stop_on_no_progress_steps: 2`, and `orchestrator.timeout_seconds: 30.0`.
2. **High-compliance batch tasks**: Pair `reflexion` (`max_reflections: 2..3`) with a schema or policy `verifier` callable; empirical gains in Shinn et al. typically saturate after 2–3 reflection cycles.
3. **Budget-bounded Tree-of-Thoughts**: LLM calls grow roughly with `branching_factor * top_k_branches^(max_depth - 1)`. Keep `branching_factor <= 4`, `top_k_branches <= 2`, `max_depth <= 3`, `evaluation_temperature <= 0.3`, and raise `min_branch_score` (e.g., `5.5–6.5`) to prune weak branches aggressively.
4. **Safety threshold on auto-routing**: Keep `pattern_selector.confidence_threshold: 0.5` so ambiguous queries deterministically default to `react` instead of incurring unnecessary `tree_of_thoughts` fan-out.

---

## 4. Comparative Benchmark Harness (`mode=simulated`)

> [!IMPORTANT]
> **Simulation disclosure**: The CSV results committed in this repository were produced by [pattern_comparison.py](../../tests/benchmarks/pattern_comparison.py) in `--mode simulated` (a deterministic `\$0` offline stub driving the real `ReActPattern`, `ReflexionPattern`, and `TreeOfThoughtsPattern` state machines over 50 stratified samples from [product_value_v1.jsonl](../../tests/fixtures/golden_datasets/product_value_v1.jsonl)). They validate pipeline integrity, token/step tracking, and `scipy.stats.ttest_rel` paired statistical reporting — **they are NOT live LLM model capability claims**. Re-run with `run_benchmark(mode="live", live_adapter=...)` in an environment provisioned with provider API keys before citing production quality deltas.

### Overall Summary ([pattern_performance.csv](../../tests/benchmarks/results/pattern_performance.csv))

| Mode | Pattern | n | Pass Rate | Delta vs. Baseline | Relative Gain | Paired `t` | Paired `p` | Complex Pass Rate (`n=37`) | Complex Gain | Avg Tokens (stub) | Avg Steps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `simulated` | `baseline` | 50 | 0.6800 | 0.00 pp | 0.00% | 0.0000 | 1.000000 | 0.5946 | 0.00% | 140.0 | 1.00 |
| `simulated` | `react` | 50 | 0.8200 | +14.00 pp | +20.59% | 2.8243 | 0.006833 | 0.7838 | +31.82% | 309.3 | 1.74 |
| `simulated` | `reflexion` | 50 | 0.8600 | +18.00 pp | +26.47% | 3.2796 | 0.001917 | 0.8378 | +40.91% | 328.4 | 1.24 |
| `simulated` | `tree_of_thoughts` | 50 | 0.8600 | +18.00 pp | +26.47% | 3.2796 | 0.001917 | 0.8378 | +40.91% | 789.4 | 2.14 |

### Task Affinity Matrix ([task_affinity_matrix.csv](../../tests/benchmarks/results/task_affinity_matrix.csv))

| Mode | Category | n | Baseline | ReAct | Reflexion | Tree-of-Thoughts | Best Pattern |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `simulated` | `simple_qa` | 13 | 0.9231 | 0.9231 | 0.9231 | 0.9231 | `react` |
| `simulated` | `multi_step` | 13 | 0.6923 | 0.9231 | 0.8462 | 0.8462 | `react` |
| `simulated` | `exploration` | 12 | 0.5833 | 0.7500 | 0.7500 | 0.9167 | `tree_of_thoughts` |
| `simulated` | `error_recovery` | 12 | 0.5000 | 0.6667 | 0.9167 | 0.7500 | `reflexion` |

Reproduce offline:

```bash
python tests/benchmarks/pattern_comparison.py --mode simulated
```

The selector heuristic dataset lives at [sample_tasks.json](../../tests/unit/agents/patterns/fixtures/sample_tasks.json) (100 synthetic zero-PII labeled tasks covering explicit `react`, `reflexion` with and without `failure_history`, `critical_recovery`, `tree_of_thoughts`, and low-confidence ambiguous prompts).

---

## 5. API Reference Summary

- **`PatternConfig`**: Shared validated dataclass holding iteration limits, temperatures, retry backoff, `tool_timeout_seconds`, `timeout_seconds`, `max_reflections`, `branching_factor`, `top_k_branches`, `max_depth`, `search_strategy` (`"bfs" | "best_first"`), `evaluation_temperature`, `min_branch_score`, and `enable_trajectory_recording`.
- **`PatternResult`**: Returned by every `execute()` call with `output: str`, `success: bool`, `trajectory: Trajectory`, `metadata: dict[str, Any]`, `pattern_name: str`, `error_message: str | None`, and `to_dict()`.
- **`BasePattern.execute(task, context=None) -> PatternResult`**: Abstract async entry point implemented by `ReActPattern`, `ReflexionPattern`, and `TreeOfThoughtsPattern`. Per-run state uses `ContextVar` slots so a single instance can safely serve concurrent `asyncio.gather()` calls.
- **`PatternSelector.select(task, context=None)` / `select_sync(task, context=None) -> PatternRecommendation`**: Returns `pattern_name`, `confidence`, `reasoning`, extracted `features`, and `defaulted`.
- **`PatternOrchestrator`**:
  - `from_config(llm_adapter, tool_adapter=None, config_path="config/patterns.yaml", *, recorder=None, verifier=None)`
  - `register_pattern(name, pattern, *, enabled=True)` — add custom patterns dynamically (normalizes aliases).
  - `list_patterns(include_disabled=False) -> list[str]`
  - `await execute(task, pattern="auto", context=None) -> PatternResult` — accepts `"auto"`, `"react"`, `"reflexion"`, `"tree_of_thoughts"`, or `"tot"`.
- **`BaseAgent.select_reasoning_pattern(task, context=None, *, preferred_pattern="auto")`**: Non-breaking optional helper propagating `self.required_tools` into `tools_available`.

---

## 6. Usage Examples (15 Examples — 5 per Pattern)

### ReAct Pattern (Examples 1–5)

#### 1. Direct factual QA without external tools
```python
from product_value_system.agents.patterns import PatternConfig, ReActPattern

pattern = ReActPattern(llm_adapter=adapter, config=PatternConfig(max_iterations=4))
result = await pattern.execute("What is the definition of Net Revenue Retention?")
print(result.output, result.metadata["steps_taken"])
```

#### 2. Multi-step KPI calculation with Python callable tools
```python
tools = {
    "get_arr": lambda quarter: {"quarter": quarter, "arr_usd": 2_400_000},
    "growth_pct": lambda prev, curr: round((curr - prev) / prev * 100, 2),
}
pattern = ReActPattern(llm_adapter=adapter, tool_adapter=tools)
result = await pattern.execute("Fetch Q3 and Q4 ARR, then calculate QoQ growth percentage.")
```

#### 3. Integration with the repository `ToolRegistry` and `PolicyEngine`
```python
from product_value_system.harness.context import ExecutionContext

ctx = {"execution_context": ExecutionContext(run_id="r-101", stage_name="discovery", agent_name="discovery")}
pattern = ReActPattern(llm_adapter=adapter, tool_adapter=tool_registry, config=PatternConfig(agent_name="discovery"))
result = await pattern.execute("Query active checkout initiatives from the ledger.", context=ctx)
```

#### 4. Tightening stall detection and iteration caps
```python
cfg = PatternConfig(max_iterations=6, stop_on_no_progress_steps=2, tool_timeout_seconds=10.0)
pattern = ReActPattern(llm_adapter=adapter, tool_adapter=tools, config=cfg)
result = await pattern.execute("Cross-check support ticket totals against churn dashboard.")
if not result.success:
    print("Stopped early:", result.error_message)
```

#### 5. Capturing a ReAct trajectory with W4-01 `TrajectoryRecorder`
```python
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

recorder = TrajectoryRecorder(enabled=True)
pattern = ReActPattern(llm_adapter=adapter, tool_adapter=tools, recorder=recorder)
async with recorder.capture_trajectory("Compute payback period", "pattern:react"):
    result = await pattern.execute("Calculate CAC payback when CAC=1200 and margin=300.")
print("Captured steps:", recorder.last_trajectory.total_steps)
```

### Reflexion Pattern (Examples 6–10)

#### 6. Basic self-reflection retry loop
```python
from product_value_system.agents.patterns import PatternConfig, ReflexionPattern

cfg = PatternConfig(max_iterations=5, max_reflections=3)
reflexion = ReflexionPattern(llm_adapter=adapter, tool_adapter=tools, config=cfg)
result = await reflexion.execute("Reconcile Q4 ARR bridge rows against finance export.")
print("Reflection cycles:", result.metadata["reflection_cycles"])
```

#### 7. Pairing Reflexion with a synchronous schema verifier
```python
import json

def verify_json_payload(output, _trajectory, _task):
    try:
        parsed = json.loads(output)
    except json.JSONDecodeError as exc:
        return False, f"Output must be valid JSON: {exc}"
    return ("recommendation" in parsed, "Missing required 'recommendation' key.")

reflexion = ReflexionPattern(llm_adapter=adapter, verifier=verify_json_payload)
result = await reflexion.execute("Emit a JSON discovery prioritization summary.")
```

#### 8. Pairing Reflexion with an async policy verifier passed per call
```python
async def verify_policy_compliance(output, _trajectory, _task):
    if "rollback" not in output.lower():
        return False, "Release checklist must include a rollback verification step."
    return True, None

result = await reflexion.execute(
    "Generate compliant release checklist for checkout service.",
    context={"verifier": verify_policy_compliance},
)
```

#### 9. Seeding `failure_history` from an external retry coordinator
```python
context = {
    "failure_history": ["Dry run failed with lock timeout on outcomes table"],
    "retry_count": 1,
    "critical_recovery": True,
}
result = await reflexion.execute("Draft migration plan for PostgreSQL index rollout.", context=context)
print("Stored lessons:", reflexion.get_reflections("Draft migration plan for PostgreSQL index rollout."))
```

#### 10. Inspecting attempt-over-attempt trajectory diffs and resetting episodic memory
```python
from product_value_system.agents.patterns import compute_trajectory_diff

for idx, diff in enumerate(result.metadata["trajectory_diffs"], start=1):
    print(f"Transition {idx}: improved={diff['improved']}, error_delta={diff['error_delta']}")
reflexion.clear_memory()
```

### Tree-of-Thoughts Pattern (Examples 11–15)

#### 11. Best-first search for pricing strategy exploration
```python
from product_value_system.agents.patterns import PatternConfig, TreeOfThoughtsPattern

cfg = PatternConfig(branching_factor=3, top_k_branches=2, max_depth=3, search_strategy="best_first")
tot = TreeOfThoughtsPattern(llm_adapter=adapter, config=cfg)
result = await tot.execute("Explore 3 alternative pricing strategies for the Enterprise AI add-on.")
print(result.output, result.metadata["winning_path"])
```

#### 12. Breadth-first search (`bfs`) for uniform level exploration
```python
cfg = PatternConfig(branching_factor=4, top_k_branches=2, max_depth=2, search_strategy="bfs")
tot = TreeOfThoughtsPattern(llm_adapter=adapter, config=cfg)
result = await tot.execute("Compare alternative multi-region Aurora disaster recovery designs.")
print("Exploration order:", result.metadata["exploration_order"])
```

#### 13. Aggressive branch pruning to cap token spend
```python
cfg = PatternConfig(
    branching_factor=3,
    top_k_branches=1,
    max_depth=2,
    min_branch_score=6.5,
    evaluation_temperature=0.2,
)
tot = TreeOfThoughtsPattern(llm_adapter=adapter, config=cfg)
result = await tot.execute("Optimize annual R&D budget across 5 roadmap initiatives.")
print("Pruned branches:", result.metadata["tree_stats"]["pruned_nodes"])
```

#### 14. Auto-routing and `"tot"` alias via `PatternOrchestrator.from_config()`
```python
from product_value_system.orchestrator.pattern_orchestrator import PatternOrchestrator

orchestrator = PatternOrchestrator.from_config(adapter, tool_adapter=tools)
auto_res = await orchestrator.execute("Design a scalable multi-tenant memory architecture.", pattern="auto")
explicit_res = await orchestrator.execute("Brainstorm onboarding experiments.", pattern="tot")
print(auto_res.metadata["selected_pattern"], explicit_res.pattern_name)
```

#### 15. Registering a custom pattern with safe fallback to `react`
```python
orchestrator = PatternOrchestrator(adapter, tool_adapter=tools)
orchestrator.register_pattern("custom_tot", TreeOfThoughtsPattern(adapter, config=PatternConfig(max_depth=2)))
result = await orchestrator.execute("Run scenario planning for Q3 demand shifts.", pattern="custom_tot")
if result.metadata["fallback_used"]:
    print("Fell back because:", result.metadata["primary_error"])
```

---

## 7. Operations, Cost Control & Rollback

- **Structured telemetry**: Every pattern emits a `pattern.tokens` log record containing `pattern`, `success`, `steps`, `tokens`, and `latency_ms`.
- **Automatic fallback**: With `orchestrator.enable_fallback: true`, any uncaught exception or `TimeoutError` inside `reflexion` or `tree_of_thoughts` transparently retries under `react`, tagging `metadata["fallback_used"] = True` and `metadata["primary_error"]`.
- **Fast rollback**: To disable an advanced strategy without changing code, set `enabled: false` under `patterns.tree_of_thoughts` or `patterns.reflexion` in [patterns.yaml](../../config/patterns.yaml). Auto-selected traffic automatically routes to `orchestrator.fallback_pattern` (`react`).
- **Concurrency safety**: All three patterns store per-invocation mutable counters and tree buffers in instance-scoped `ContextVar` slots, allowing shared reuse across concurrent coroutines with zero state cross-talk.
