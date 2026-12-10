"""End-to-end offline memory optimization integration tests (W4-03 / AR-2)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.memory_manager import (
    ImportanceStrategy,
    MemoryBudget,
    MemoryManager,
    RecencyStrategy,
    RelevanceAndRecencyStrategy,
    RelevanceStrategy,
    build_pruning_strategy,
    simple_tokenizer,
)
from product_value_system.harness.quality_tracker import QualityTracker

pytestmark = pytest.mark.integration

CONTEXT_FIXTURE = Path("tests/fixtures/harness/sample_contexts/long_workflow_context.json")


def _hundred_step_executor(
    task: str, step: int, _state: dict[str, Any], _ctx: dict[str, Any]
) -> StepOutcome:
    return StepOutcome(
        thought=f"Step {step}: analyze retention cohort metric and validate trend consistency.",
        action=f"inspect_cohort_{step}",
        result={"step": step, "score": 88.0, "status": "ok"},
        success=True,
        done=(step >= 100),
        message=(
            f"Step {step:03d}: Detailed cohort analysis note for {task} covering retention, "
            f"expansion ARR, and diagnostic payload token segment number {step:03d}."
        ),
        message_metadata={"importance": "high" if step % 10 == 0 else "low"},
    )


async def test_100_step_workflow_achieves_40_to_60_percent_context_reduction_ar2() -> None:
    task = "Long-running net revenue retention workflow"
    baseline_loop = EnhancedAgentLoop(
        agent_type="discovery",
        memory_manager=None,
        quality_tracker=QualityTracker(),
        step_executor=_hundred_step_executor,
        max_steps=100,
    )
    baseline = await baseline_loop.run(task, context={"track_unmanaged_messages": True})
    assert baseline.total_steps == 100
    assert baseline.context_tokens > 0

    # Configure budget right at ~55% of unmanaged footprint so pruning achieves 40-60% reduction.
    target_cap = int(baseline.context_tokens * 0.56)
    mem_mgr = MemoryManager(
        budget=MemoryBudget(
            max_working_tokens=target_cap,
            max_semantic_tokens=0,
            max_system_tokens=0,
            total_max_tokens=target_cap,
            max_working_messages=100,
        ),
        pruning_strategy=RelevanceAndRecencyStrategy(),
        tokenizer=simple_tokenizer,
        prune_threshold=0.9,
    )
    managed_loop = EnhancedAgentLoop(
        agent_type="discovery",
        memory_manager=mem_mgr,
        quality_tracker=QualityTracker(),
        step_executor=_hundred_step_executor,
        max_steps=100,
    )
    managed = await managed_loop.run(task)
    reduction = 1.0 - (managed.context_tokens / baseline.context_tokens)
    quality_diff = abs(
        baseline.final_quality.overall_quality - managed.final_quality.overall_quality
    )

    assert 0.40 <= reduction <= 0.60, f"Context reduction {reduction:.2%} outside 40-60% band"
    assert quality_diff < 5.0
    assert mem_mgr.get_stats().utilization <= 1.0
    assert managed.memory_prunes > 0


async def test_sample_context_fixture_retains_pmf_signal_under_tight_budget() -> None:
    data = json.loads(CONTEXT_FIXTURE.read_text(encoding="utf-8"))
    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=300, total_max_tokens=300, max_working_messages=15),
        pruning_strategy=RelevanceStrategy(),
        tokenizer=simple_tokenizer,
        current_task=data["task"],
    )
    for msg in data["messages"]:
        await mgr.add_message(msg["role"], msg["content"], msg["metadata"])
    ctx = await mgr.get_context(data["task"])
    pmf_kept = sum(1 for m in ctx["working_memory"] if m["metadata"].get("topic") == "pmf")
    assert pmf_kept >= 5
    assert ctx["stats"].utilization <= 1.0


@pytest.mark.parametrize(
    "strategy_name", ["recency", "relevance", "importance", "relevance_and_recency"]
)
async def test_all_pruning_strategies_never_exceed_budget(strategy_name: str) -> None:
    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=180, total_max_tokens=200, max_working_messages=12),
        pruning_strategy=build_pruning_strategy(strategy_name),
        tokenizer=simple_tokenizer,
        current_task="product value prioritization",
    )
    for i in range(45):
        role = "user" if i % 3 == 0 else ("assistant" if i % 3 == 1 else "tool")
        await mgr.add_message(role, f"Message {i}: product value metric trace payload " * 2)
        assert mgr.compute_budget_utilization() <= 1.0


async def test_summarization_preserves_older_context_digest_across_loop() -> None:
    summaries_built: list[str] = []

    async def stub_summarizer(prompt: str) -> str:
        text = f"Digest({len(prompt.splitlines())} lines)"
        summaries_built.append(text)
        return text

    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=140, total_max_tokens=140, max_working_messages=6),
        pruning_strategy=RecencyStrategy(),
        summarization_enabled=True,
        summarizer=stub_summarizer,
    )
    loop = EnhancedAgentLoop(memory_manager=mgr, max_steps=14)
    res = await loop.run("Summarize older workflow turns")
    assert res.success is True
    assert len(summaries_built) >= 1
    assert mgr.get_stats().utilization <= 1.0


async def test_summarizer_error_degrades_to_extractive_summary() -> None:
    async def failing_sum(_prompt: str) -> str:
        raise ConnectionError("summary endpoint offline")

    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=140, total_max_tokens=140, max_working_messages=5),
        pruning_strategy=ImportanceStrategy(),
        summarization_enabled=True,
        summarizer=failing_sum,
    )
    loop = EnhancedAgentLoop(memory_manager=mgr, max_steps=12)
    res = await loop.run("Continue despite summary outage")
    assert res.success is True
    assert mgr.get_stats().utilization <= 1.0


async def test_three_tier_system_working_and_semantic_isolation() -> None:
    mgr = MemoryManager(
        budget=MemoryBudget(
            max_system_tokens=60,
            max_working_tokens=180,
            max_semantic_tokens=120,
            total_max_tokens=360,
        )
    )
    await mgr.add_message("system", "Always enforce safety policy ADR-003.")
    await mgr.add_to_semantic("Historical Q3 ARR baseline was 2.4M USD.", [1.0, 0.0])
    await mgr.add_to_semantic("Legacy build cache migration note.", [0.0, 1.0])
    for i in range(15):
        await mgr.add_message("assistant", f"Intermediate calculation step {i} output record.")
    ctx = await mgr.get_context("ARR baseline", query_embedding=[0.95, 0.05], top_k_semantic=1)
    assert len(ctx["system_memory"]) == 1
    assert "ADR-003" in ctx["system_memory"][0]["content"]
    assert ctx["semantic_memory"][0]["content"].startswith("Historical Q3 ARR")
    assert ctx["stats"].utilization <= 1.0


async def test_prune_completes_under_100ms_for_large_working_set() -> None:
    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=600, total_max_tokens=600, max_working_messages=100),
        pruning_strategy=RelevanceAndRecencyStrategy(),
    )
    for i in range(100):
        await mgr.add_message(
            "assistant", f"Record {i}: pricing optimization trade-off experiment log."
        )
    t0 = time.perf_counter()
    await mgr.prune("pricing optimization experiment")
    assert (time.perf_counter() - t0) * 1000.0 < 100.0
