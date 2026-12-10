"""Validation suite for PatternSelector accuracy, safety, and latency (W4-02)."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import pytest

from product_value_system.agents.patterns.pattern_selector import PatternSelector

FIXTURE_PATH = Path("tests/unit/agents/patterns/fixtures/sample_tasks.json")


@pytest.mark.eval
async def test_pattern_selector_accuracy_safety_and_latency() -> None:
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    tasks = payload["tasks"]
    assert len(tasks) == 100

    selector = PatternSelector(default_pattern="react", confidence_threshold=0.5)
    correct = 0
    critical_total = 0
    critical_fn = 0
    ambiguous_total = 0
    latencies_ms: list[float] = []
    confusion: Counter[tuple[str, str]] = Counter()

    for row in tasks:
        t0 = time.perf_counter()
        rec = await selector.select(row["task"], row.get("context"))
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        expected = row["optimal_pattern"]
        predicted = rec.pattern_name
        confusion[(expected, predicted)] += 1
        if predicted == expected:
            correct += 1

        if row.get("critical_recovery"):
            critical_total += 1
            if predicted != "reflexion":
                critical_fn += 1

        if row.get("expect_low_confidence"):
            ambiguous_total += 1
            assert rec.confidence < 0.5, f"{row['id']} unexpectedly confident: {rec.confidence}"
            assert rec.defaulted is True
            assert predicted == "react"

    accuracy = correct / len(tasks)
    avg_latency_ms = sum(latencies_ms) / len(latencies_ms)
    max_latency_ms = max(latencies_ms)

    assert critical_total >= 10
    assert ambiguous_total == 10
    assert accuracy > 0.80, f"Selector accuracy {accuracy:.2%} did not exceed 80% target"
    assert critical_fn == 0, f"Detected {critical_fn} false negative(s) on critical recovery tasks"
    assert avg_latency_ms < 100.0, f"Average latency {avg_latency_ms:.3f}ms exceeded 100ms target"
    assert max_latency_ms < 100.0, f"Max latency {max_latency_ms:.3f}ms exceeded 100ms target"
