"""Unit tests for MemoryManager, tokenizers, and pruning strategies (W4-03)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from product_value_system.harness.memory_manager import (
    ImportanceStrategy,
    MemoryBudget,
    MemoryBudgetExceededError,
    MemoryManager,
    RecencyStrategy,
    RelevanceAndRecencyStrategy,
    RelevanceStrategy,
    build_pruning_strategy,
    get_tokenizer,
    simple_tokenizer,
    tiktoken_tokenizer,
)

pytestmark = pytest.mark.unit


def test_simple_and_tiktoken_tokenizers() -> None:
    assert simple_tokenizer("") == 0
    assert simple_tokenizer("abcd") == 1
    assert simple_tokenizer("abcde") == 2
    assert tiktoken_tokenizer("") == 0
    assert tiktoken_tokenizer("hello world") >= 1
    assert get_tokenizer("simple") is simple_tokenizer
    assert get_tokenizer("simple_char_estimate") is simple_tokenizer
    assert get_tokenizer("tiktoken") is tiktoken_tokenizer
    with pytest.raises(ValueError, match="Unsupported tokenizer"):
        get_tokenizer("unknown_tok")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_working_tokens": 0},
        {"max_semantic_tokens": -1},
        {"max_system_tokens": -1},
        {"total_max_tokens": 0},
        {"max_working_messages": 0},
    ],
)
def test_memory_budget_rejects_invalid_values(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        MemoryBudget(**kwargs)


def test_memory_manager_rejects_invalid_threshold_and_strategy_weights() -> None:
    with pytest.raises(ValueError, match="prune_threshold"):
        MemoryManager(prune_threshold=0.05)
    with pytest.raises(ValueError, match="sum to > 0"):
        RelevanceAndRecencyStrategy(relevance_weight=0, recency_weight=0, importance_weight=0)
    with pytest.raises(ValueError, match="Unsupported pruning strategy"):
        build_pruning_strategy("magic")


@pytest.mark.parametrize("name", ["recency", "relevance", "importance", "relevance_and_recency"])
def test_build_pruning_strategy_all_builtin(name: str) -> None:
    strat = build_pruning_strategy(name)
    assert strat is not None


async def test_memory_add_and_retrieve_working_messages() -> None:
    manager = MemoryManager(
        budget=MemoryBudget(max_working_tokens=1000),
        pruning_strategy=RecencyStrategy(),
        tokenizer=simple_tokenizer,
    )
    await manager.add_message("user", "Hello, how are you?", {})
    await manager.add_message("assistant", "I am doing well, thank you!", {})
    ctx = await manager.get_context("test task")
    assert len(ctx["working_memory"]) == 2
    assert ctx["stats"].working_tokens > 0
    assert ctx["stats"].working_messages == 2


async def test_memory_separates_system_tier_and_caps_it() -> None:
    budget = MemoryBudget(max_system_tokens=12, max_working_tokens=100, total_max_tokens=120)
    manager = MemoryManager(budget=budget, tokenizer=simple_tokenizer)
    await manager.add_message("system", "First system guidance text here.")
    await manager.add_message("system", "Second system guidance text here.")
    await manager.add_message("user", "User prompt.")
    stats = manager.get_stats()
    assert stats.system_tokens <= 12
    assert stats.system_messages == 1
    assert stats.working_messages == 1


async def test_memory_raises_when_no_working_budget_remains() -> None:
    budget = MemoryBudget(max_system_tokens=50, max_working_tokens=50, total_max_tokens=10)
    manager = MemoryManager(budget=budget, tokenizer=simple_tokenizer)
    await manager.add_message("system", "x" * 40)
    with pytest.raises(MemoryBudgetExceededError):
        await manager.add_message("user", "cannot fit")


async def test_memory_lru_enforces_max_working_messages() -> None:
    budget = MemoryBudget(max_working_tokens=5000, total_max_tokens=5000, max_working_messages=5)
    manager = MemoryManager(budget=budget, pruning_strategy=RecencyStrategy())
    for i in range(12):
        await manager.add_message("user", f"msg-{i}")
    ctx = await manager.get_context("task")
    contents = [m["content"] for m in ctx["working_memory"]]
    assert contents == ["msg-7", "msg-8", "msg-9", "msg-10", "msg-11"]


async def test_memory_auto_prunes_at_ninety_percent_threshold() -> None:
    budget = MemoryBudget(max_working_tokens=100, total_max_tokens=100, max_working_messages=50)
    manager = MemoryManager(
        budget=budget,
        pruning_strategy=RecencyStrategy(),
        tokenizer=simple_tokenizer,
        prune_threshold=0.9,
    )
    for i in range(20):
        await manager.add_message("user", f"Message {i} with representative content payload")
    stats = manager.get_stats()
    assert stats.utilization <= 1.0
    assert stats.working_tokens <= 100
    assert stats.prune_count > 0
    assert stats.context_reduction_ratio > 0.0


async def test_memory_truncates_single_oversized_message() -> None:
    budget = MemoryBudget(max_working_tokens=20, total_max_tokens=20)
    manager = MemoryManager(budget=budget, tokenizer=simple_tokenizer)
    await manager.add_message("user", "A" * 500)
    ctx = await manager.get_context("task")
    assert ctx["stats"].working_tokens <= 20
    assert ctx["working_memory"][0]["metadata"]["truncated"] is True


async def test_memory_relevance_pruning_prefers_matching_topic() -> None:
    budget = MemoryBudget(max_working_tokens=75, total_max_tokens=75, max_working_messages=20)
    manager = MemoryManager(
        budget=budget,
        pruning_strategy=RelevanceStrategy(),
        tokenizer=simple_tokenizer,
        current_task="product market fit analysis",
    )
    await manager.add_message(
        "user", "Product market fit retention benchmarks", {"importance": "high"}
    )
    await manager.add_message("user", "Random lunch cafeteria menu tacos", {"importance": "low"})
    await manager.add_message(
        "user", "Unrelated sunny weather forecast breeze", {"importance": "low"}
    )
    await manager.add_message("user", "More details on product market fit " * 6)
    ctx = await manager.get_context("product market fit analysis")
    contents = [m["content"].lower() for m in ctx["working_memory"]]
    assert any("product market fit" in c for c in contents)
    assert not any("cafeteria" in c for c in contents)


async def test_memory_relevance_strategy_without_task_query() -> None:
    budget = MemoryBudget(max_working_tokens=40, total_max_tokens=40, max_working_messages=10)
    manager = MemoryManager(budget=budget, pruning_strategy=RelevanceStrategy())
    await manager.add_message("tool", "low signal noise payload block", {"importance": "low"})
    await manager.add_message("user", "critical key decision payload", {"importance": "critical"})
    await manager.add_message("tool", "extra filler payload pushing limit", {"importance": "low"})
    await manager.add_message("user", "latest prompt line")
    assert manager.get_stats().working_tokens <= 40


async def test_memory_importance_strategy_retains_user_over_tool() -> None:
    budget = MemoryBudget(max_working_tokens=55, total_max_tokens=55, max_working_messages=10)
    manager = MemoryManager(budget=budget, pruning_strategy=ImportanceStrategy())
    await manager.add_message("user", "Primary business constraint: keep ROI > 2x.")
    await manager.add_message("tool", "Verbose debug log dump zero signal padding text 11111111.")
    await manager.add_message("tool", "Verbose debug log dump zero signal padding text 22222222.")
    await manager.add_message("assistant", "Numeric tagged note.", {"importance": 0.9})
    contents = [m["content"] for m in (await manager.get_context("roi"))["working_memory"]]
    assert any("ROI > 2x" in c for c in contents)


async def test_memory_semantic_add_and_cosine_ranking() -> None:
    manager = MemoryManager(budget=MemoryBudget(max_semantic_tokens=500, total_max_tokens=1000))
    await manager.add_to_semantic("Billing churn report", [1.0, 0.0], {"id": "b"})
    await manager.add_to_semantic("Kubernetes network note", [0.0, 1.0], {"id": "k"})
    await manager.add_to_semantic("Zero vector record", [0.0, 0.0], {"id": "z"})
    ctx = await manager.get_context("churn", query_embedding=[0.98, 0.02], top_k_semantic=2)
    assert len(ctx["semantic_memory"]) == 2
    assert ctx["semantic_memory"][0]["content"] == "Billing churn report"


async def test_memory_semantic_keyword_and_recency_fallback() -> None:
    manager = MemoryManager()
    await manager.add_to_semantic("Enterprise churn benchmark summary", [])
    await manager.add_to_semantic("Unrelated graphics pipeline details", [])
    ctx_kw = await manager.get_context("enterprise churn")
    assert ctx_kw["semantic_memory"][0]["content"].startswith("Enterprise churn")
    ctx_empty = await manager.get_context("")
    assert len(ctx_empty["semantic_memory"]) == 2


async def test_memory_semantic_enforces_token_cap_and_zero_cap() -> None:
    zero_mgr = MemoryManager(budget=MemoryBudget(max_semantic_tokens=0, total_max_tokens=200))
    await zero_mgr.add_to_semantic("ignored", [1.0])
    assert zero_mgr.get_stats().semantic_entries == 0

    capped = MemoryManager(budget=MemoryBudget(max_semantic_tokens=15, total_max_tokens=200))
    await capped.add_to_semantic("First semantic snippet text.", [1.0])
    await capped.add_to_semantic("Second semantic snippet text.", [1.0])
    assert capped.get_stats().semantic_tokens <= 15


async def test_memory_semantic_evicted_when_total_budget_overflows() -> None:
    budget = MemoryBudget(max_working_tokens=30, max_semantic_tokens=30, total_max_tokens=40)
    manager = MemoryManager(budget=budget)
    await manager.add_message("user", "Working payload keeping budget busy here.")
    await manager.add_to_semantic("Semantic snippet pushing combined total over 40.", [1.0])
    assert manager.get_stats().total_tokens <= 40


async def test_memory_summarization_with_async_and_sync_summarizer() -> None:
    async def async_sum(prompt: str) -> str:
        return f"Async summary ({len(prompt)} chars)"

    mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=80, total_max_tokens=80, max_working_messages=4),
        pruning_strategy=RecencyStrategy(),
        summarization_enabled=True,
        summarizer=async_sum,
    )
    for i in range(6):
        await mgr.add_message("user", f"Turn {i} content")
    ctx = await mgr.get_context("task")
    assert any(m["metadata"].get("summary") for m in ctx["working_memory"])

    sync_mgr = MemoryManager(summarizer=lambda _p: "Sync concise summary")
    assert (
        await sync_mgr.summarize_old_context([{"role": "user", "content": "hi"}])
        == "Sync concise summary"
    )
    assert await sync_mgr.summarize_old_context([]) == ""


async def test_memory_summarization_falls_back_to_extractive_on_error() -> None:
    async def broken_sum(_prompt: str) -> str:
        raise RuntimeError("summarizer unavailable")

    mgr = MemoryManager(summarizer=broken_sum)
    msgs = [{"role": "user", "content": f"Message number {i}"} for i in range(8)]
    summary = await mgr.summarize_old_context(msgs)
    assert summary.startswith("Earlier context summary")
    assert "+2 more" in summary


async def test_memory_prune_handles_overridden_summarize_exception() -> None:
    class BadSumMemory(MemoryManager):
        async def summarize_old_context(self, messages: list[dict[str, Any]]) -> str:
            raise RuntimeError("boom")

    mgr = BadSumMemory(
        budget=MemoryBudget(max_working_tokens=120, total_max_tokens=120, max_working_messages=3),
        summarization_enabled=True,
    )
    for i in range(5):
        await mgr.add_message("user", f"Item {i}")
    assert mgr.get_stats().total_tokens <= 120


async def test_memory_truncate_fallback_enforces_count() -> None:
    mgr = MemoryManager(budget=MemoryBudget(max_working_tokens=1000, max_working_messages=3))
    for i in range(3):
        await mgr.add_message("user", f"m{i}")
    mgr.budget.max_working_messages = 1
    assert mgr.truncate_fallback() == 2
    assert mgr.get_stats().working_messages == 1


async def test_memory_state_roundtrip_preserves_all_tiers_and_stats() -> None:
    mgr = MemoryManager(current_task="arr growth")
    await mgr.add_message("system", "Be concise.")
    await mgr.add_message("user", "Fetch Q4 ARR.")
    await mgr.add_to_semantic("Q3 ARR was 2M.", [0.5, 0.5], {"src": "ledger"})
    exported = mgr.to_state()

    restored = MemoryManager()
    restored.load_state(exported)
    assert restored.to_state() == exported
    assert restored.get_stats() == mgr.get_stats()


async def test_memory_empty_stats_and_pruning_latency() -> None:
    mgr = MemoryManager(budget=MemoryBudget(max_working_tokens=200, total_max_tokens=200))
    assert mgr.get_stats().context_reduction_ratio == 0.0
    for i in range(60):
        await mgr.add_message("assistant", f"Step {i}: product value telemetry detail record.")
    t0 = time.perf_counter()
    await mgr.prune("product value telemetry")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 100.0
