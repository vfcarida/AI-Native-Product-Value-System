# Enhanced Agent Harness Guide (W4-03 / ADR-008)

The Enhanced Agent Harness adds **versioned checkpoint/restore**, **budget-enforced memory management**, **sub-millisecond real-time quality tracking**, **pluggable persistence backends**, and **graceful degradation** for long-running stateful agent workflows.

> [!NOTE]
> **Repository Adaptation**: This repository keeps its legacy modules (`src/product_value_system/harness/harness.py`, `checkpoint.py`, and `memory.py`) untouched for full backward compatibility and zero overhead when disabled. Because `orchestrator/agent_loop.py`, `utils/config.py`, and `orchestrator/telemetry.py` do not exist in this codebase, W4-03 provides:
> - `EnhancedAgentLoop` (alias `EnhancedHarness`) in [enhanced_harness.py](../../src/product_value_system/harness/enhanced_harness.py)
> - Strict Pydantic configuration `EnhancedHarnessConfigFile` for [enhanced_harness.yaml](../../config/enhanced_harness.yaml) in [config_schemas.py](../../src/product_value_system/contracts/config_schemas.py)
> - `TelemetryClient` protocol and `PVSMetricsTelemetryAdapter` bridging to W3-01 `PVSMetrics` (see [SLO Guide](../monitoring/slo-guide.md))
> - Re-exports from `product_value_system.harness` that preserve legacy `CheckpointManager` (`harness.checkpoint`) and expose the new class as `EnhancedCheckpointManager` (also importable directly as `CheckpointManager` from `product_value_system.harness.checkpoint_manager`).

---

## 1. Architecture Overview

```mermaid
flowchart LR
    Caller["Workflow / Agent Caller"] --> Loop["EnhancedAgentLoop"]
    Loop --> Mem["MemoryManager\n(System + LRU Working + Semantic)"]
    Loop --> Qual["QualityTracker\n(Sliding Window + Early Stop)"]
    Loop --> CP["CheckpointManager\n(Strategy + Cleanup + Retries)"]
    CP --> Ser["StateSerializer\n(PVS1 Header + MsgPack/JSON + gzip + SHA-256)"]
    Ser --> Store{"BaseStorage"}
    Store --> SQLite["SQLiteStorage\n(WAL, single-instance)"]
    Store --> Redis["RedisStorage\n(Atomic pipeline, multi-instance)"]
    Store --> InMem["InMemoryStorage\n(Unit tests / dev)"]
    Qual --> Tel["PVSMetricsTelemetryAdapter\n(W3-01 PVSMetrics / Logs)"]
    Loop -. "degradation events" .-> Tel
```

| Module | File | Role |
| --- | --- | --- |
| Main Harness | [enhanced_harness.py](../../src/product_value_system/harness/enhanced_harness.py) | `EnhancedAgentLoop`, `EnhancedExecutionResult`, `StepOutcome`, `from_config()`, `resume()`, graceful degradation |
| Checkpointing | [checkpoint_manager.py](../../src/product_value_system/harness/checkpoint_manager.py) | `CheckpointManager`, `CheckpointMetadata`, time/step/event/hybrid scheduling, keep-recent/TTL/quota/composite cleanup, retry + rollback |
| Serialization | [serialization.py](../../src/product_value_system/harness/serialization.py) | `StateSerializer`, framed `PVS1` binary envelope, MessagePack (default) & JSON, reversible Python type tags, incremental diffs, auto gzip (`> 1 MiB`), schema version check, canonical SHA-256 |
| Memory Manager | [memory_manager.py](../../src/product_value_system/harness/memory_manager.py) | `MemoryManager`, `MemoryBudget`, `MemoryStats`, `OrderedDict` LRU working tier, cosine/lexical semantic tier, `Recency` / `Relevance` / `Importance` / `RelevanceAndRecency` pruning, optional summarizer with extractive fallback |
| Quality Tracker | [quality_tracker.py](../../src/product_value_system/harness/quality_tracker.py) | `QualityTracker`, `QualityMetrics`, `QualityAlert`, `QualityThresholds`, `TelemetryClient`, `PVSMetricsTelemetryAdapter`, auto-disable after 3 consecutive errors |
| Storage Backends | [base.py](../../src/product_value_system/harness/storage/base.py), [sqlite_storage.py](../../src/product_value_system/harness/storage/sqlite_storage.py), [redis_storage.py](../../src/product_value_system/harness/storage/redis_storage.py), [memory_storage.py](../../src/product_value_system/harness/storage/memory_storage.py) | Pluggable `BaseStorage` contract, exponential-backoff retry on transient failures, fail-fast on auth/permission errors |

Related Wave 4 docs: [Trajectory Evaluation Guide](../evaluation/trajectory-evaluation.md) (W4-01) · [Pattern Library Guide](../agents/pattern-library.md) (W4-02).

---

## 2. Checkpoint / Restore Patterns

### Basic Step-Based Checkpointing & Resume

```python
from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    KeepRecentPolicy,
    StepBasedStrategy,
)
from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.storage import SQLiteStorage

async def step_fn(task: str, step: int, state: dict, ctx: dict) -> StepOutcome:
    items = list(state.get("items", []))
    items.append(f"artifact-{step}")
    return StepOutcome(
        thought=f"Step {step}: analyze artifact and verify schema consistency.",
        action=f"build_artifact_{step}",
        result={"items": items, "step": step},
        success=True,
        done=(step >= 10),
        state_patch={"items": items},
    )

storage = SQLiteStorage("data/checkpoints/agent_checkpoints.db")
cp_mgr = CheckpointManager(
    storage=storage,
    strategy=StepBasedStrategy(step_interval=5),
    cleanup_policy=KeepRecentPolicy(keep=10),
)
loop = EnhancedAgentLoop(agent_type="discovery", checkpoint_manager=cp_mgr, step_executor=step_fn)

result = await loop.run("Generate 10 validated discovery artifacts")
step5 = next(cp for cp in await cp_mgr.list_checkpoints(agent_type="discovery") if cp.step_number == 5)

# Resume in a brand-new harness instance from step 5 (executes steps 6..10 only)
loop_recovered = EnhancedAgentLoop(agent_type="discovery", checkpoint_manager=cp_mgr, step_executor=step_fn)
resumed = await loop_recovered.resume(step5.checkpoint_id)
assert resumed.total_steps == 5
assert resumed.output == result.output
```

### Scheduling & Cleanup Options

- **Strategies**: `TimeBasedStrategy(interval_seconds=300)`, `StepBasedStrategy(step_interval=10)`, `EventBasedStrategy(events=("tool_call_complete", "phase_transition"))`, and `HybridStrategy(...)` (logical OR).
- **Cleanup policies**: `KeepRecentPolicy(keep=10)`, `TTLPolicy(ttl_days=7)`, `StorageQuotaPolicy(max_storage_mb=1000)`, and `CompositeCleanupPolicy([...])`. Active anchor checkpoints referenced by retained incremental diffs are automatically protected from deletion.
- **Incremental diffs**: Pass `enable_incremental=True` to `CheckpointManager` (or `serialization.incremental: true` in YAML) so subsequent snapshots store only changed/removed keys while keeping the SHA-256 hash committed to the full reconstructed state.

---

## 3. Memory Management & Tuning

`MemoryManager` splits context into three capped tiers: **system** (pinned guidance), **working** (`OrderedDict` LRU message window), and **semantic** (vector/keyword long-term snippets).

```python
from product_value_system.harness.memory_manager import (
    MemoryBudget,
    MemoryManager,
    RelevanceAndRecencyStrategy,
    simple_tokenizer,
)

budget = MemoryBudget(
    max_working_tokens=4000,
    max_semantic_tokens=2000,
    max_system_tokens=2000,
    total_max_tokens=8000,
    max_working_messages=20,
)
memory = MemoryManager(
    budget=budget,
    pruning_strategy=RelevanceAndRecencyStrategy(),
    tokenizer=simple_tokenizer,
    prune_threshold=0.9,
    summarization_enabled=True,
)
await memory.add_message("user", "Analyze Enterprise net revenue retention drivers.", {"importance": "high"})
ctx = await memory.get_context("net revenue retention analysis")
print(ctx["stats"].utilization, ctx["stats"].context_reduction_ratio)
```

| Strategy | Best For | Behavior |
| --- | --- | --- |
| `RecencyStrategy` | Linear tool loops, short conversations | Keeps the newest turns in LRU order |
| `RelevanceStrategy` | Long topic-focused analyses | Retains entries with highest keyword overlap against `current_task` + importance |
| `ImportanceStrategy` | Compliance/audit flows with role weighting | Preserves `system > user > assistant > tool` and explicit `metadata["importance"]` |
| `RelevanceAndRecencyStrategy` | General long-running production agents (default) | Weighted mix (`0.50` relevance, `0.35` recency, `0.15` importance) |

**Tokenizer note**: `tiktoken_tokenizer` uses `cl100k_base` when `TIKTOKEN_CACHE_DIR` or `PVS_ALLOW_TIKTOKEN_DOWNLOAD=1` is configured and otherwise falls back cleanly to `simple_char_estimate` (`ceil(len(text) / 4)`) so air-gapped environments never stall on remote encoding downloads.

---

## 4. Real-Time Quality Tracking & Early Stopping

```python
from product_value_system.harness.quality_tracker import (
    PVSMetricsTelemetryAdapter,
    QualityThresholds,
    QualityTracker,
)
from product_value_system.monitoring.metrics import PVSMetrics

telemetry = PVSMetricsTelemetryAdapter(PVSMetrics(enable_prometheus=False))
tracker = QualityTracker(
    thresholds=QualityThresholds(
        degradation_window=5,
        degradation_drop_percent=20.0,
        early_stop_quality=30.0,
        early_stop_consecutive_steps=10,
    ),
    window_size=5,
    telemetry_client=telemetry,
    agent_type="discovery",
)
```

- Computes `task_progress` (`0–100`), `reasoning_quality` (`0–100`), `action_success_rate` (`0–1`), `token_efficiency` (`0–1`), and sliding-window `overall_quality` (`0–100`) in sub-millisecond time (`< 1 ms` typical vs. `50 ms` budget).
- Emits `QualityAlert` entries for `degradation`, `low_quality`, `low_progress`, and `early_stop_recommended`.
- Set `stop_on_early_stop: true` in [enhanced_harness.yaml](../../config/enhanced_harness.yaml) to halt runs automatically once `early_stop_consecutive_steps` consecutive steps remain below `early_stop_quality`.
- After 3 consecutive internal exceptions, the tracker marks itself `disabled = True` and returns the last known partial metrics instead of aborting agent execution.

---

## 5. Storage Backend Selection Guide

| Backend | Persistence | Multi-Instance | Dependencies | Recommended Use |
| --- | --- | --- | --- | --- |
| `InMemoryStorage` | Ephemeral | No | stdlib | Unit tests, local dry runs |
| `SQLiteStorage` | Disk (WAL mode) | Single instance | stdlib `sqlite3` | Local workstation, single-replica container with persistent volume |
| `RedisStorage` | Shared memory / AOF | Yes (atomic pipeline + TTL) | Optional `redis>=5.0` (or injected async client) | Multi-replica EKS/ECS deployments requiring cross-instance resume |

Loading directly from YAML:

```python
from product_value_system.harness.enhanced_harness import EnhancedAgentLoop

loop = EnhancedAgentLoop.from_config("config/enhanced_harness.yaml", agent_type="planning")
await loop.initialize()  # Runs storage health_check() early
result = await loop.run("Draft quarterly roadmap options")
```

---

## 6. Graceful Degradation & Rollback

When `enhanced_harness.graceful_degradation: true` (default):
- **Checkpoint save failures**: Retried 3 times for transient errors with exponential backoff (permanent permission/auth errors fail fast), partial keys are removed, a warning + `harness.degradation` telemetry event is emitted, and execution continues.
- **Memory pruning/summarizer failures**: Falls back to deterministic extractive summaries and, on strategy errors, FIFO `truncate_fallback()`.
- **Quality tracker failures**: Caught and recorded in `result.degradation_events`; tracker disables itself after 3 consecutive failures.

**Rollback**: Toggle `enhanced_harness.enabled: false` (or disable `checkpoint.enabled`, `memory.enabled`, or `quality.enabled` individually) in [enhanced_harness.yaml](../../config/enhanced_harness.yaml) with no code changes required.

---

## 7. API Quick Reference

- `StateSerializer(fmt="messagepack", compression="auto", compression_threshold_bytes=1_048_576)`: `serialize(state, base_state=None) -> tuple[bytes, str]`, `deserialize(payload, expected_hash=None, base_state=None) -> dict[str, Any]`.
- `CheckpointManager(storage, strategy=None, cleanup_policy=None, ...)`: `save_checkpoint()`, `load_checkpoint()`, `load_checkpoint_with_metadata()`, `list_checkpoints(agent_type=None, since=None, status=None)`, `delete_checkpoint()`, `cleanup()`, `should_checkpoint()`, `health_check()`.
- `MemoryManager(budget=None, pruning_strategy=None, tokenizer=None, ...)`: `add_message()`, `add_to_semantic()`, `get_context()`, `prune()`, `truncate_fallback()`, `compute_budget_utilization()`, `get_stats()`, `summarize_old_context()`, `to_state()`, `load_state()`.
- `QualityTracker(thresholds=None, window_size=5, telemetry_client=None, ...)`: `track_step()`, `check_quality_alerts()`, `should_stop_early()`, `get_current_metrics()`, `get_quality_report()`, `to_state()`, `load_state()`.
- `EnhancedAgentLoop(agent_type="agent", checkpoint_manager=None, memory_manager=None, quality_tracker=None, enable_graceful_degradation=True, ...)`: `initialize()`, `run(task, context=None, resume_from=None)`, `resume(checkpoint_id)`, `save_manual_checkpoint()`, `from_config(config_path)`.

---

## 8. Troubleshooting

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| `CheckpointCorruptedError` | Bit-rot, manual edit of DB/blob, or mismatched metadata `state_hash` | Inspect recent snapshots with `list_checkpoints()` and resume from the previous valid checkpoint version |
| `UnsupportedSchemaVersionError` | Loading a snapshot written by a newer schema version | Upgrade harness package to a version listing that integer in `SUPPORTED_SCHEMA_VERSIONS` |
| `StorageUnavailableError` (`redis` not installed) | `storage.type: redis` configured without `redis` driver | Install `redis>=5.0` or switch `storage.type` to `sqlite` |
| `StoragePermissionError` (no retry) | Invalid Redis password (`WRONGPASS`/`NOAUTH`) or read-only SQLite directory | Fix credentials or directory write permissions; permanent errors intentionally fail fast |
| `MemoryBudgetExceededError` | System + semantic tiers consume 100% of `total_max_tokens` | Reduce `max_system_tokens` / `max_semantic_tokens` or increase `total_max_tokens` |
| Missing `quality_alerts` after repeated errors | Tracker auto-disabled after 3 consecutive failures | Inspect `result.degradation_events` and `tracker.get_quality_report()["disabled"]` |
| Slow `SQLiteStorage` writes on network shares | WAL mode performs poorly over NFS/SMB | Store `agent_checkpoints.db` on local NVMe/EBS disk or switch to `RedisStorage` |
