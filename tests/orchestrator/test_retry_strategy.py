"""Tests for RetryConfig and RetryStrategy exponential backoff & jitter (W8-06)."""

from __future__ import annotations

import random

import pytest

from product_value_system.orchestrator.retry_strategy import (
    RetryConfig,
    RetryExhaustedError,
    RetryStrategy,
)


def test_retry_config_validation_and_serialization() -> None:
    """RetryConfig validates bounds and round-trips through dict serialization."""
    cfg = RetryConfig.from_dict(
        {
            "max_attempts": 4,
            "backoff_multiplier": 2.5,
            "initial_backoff_seconds": 0.5,
            "max_backoff_seconds": 10.0,
            "jitter": True,
            "skip_on_exhaustion": True,
        }
    )
    assert cfg.to_dict()["max_attempts"] == 4
    assert cfg.skip_on_exhaustion is True

    with pytest.raises(ValueError, match="max_attempts"):
        RetryConfig(max_attempts=0)
    with pytest.raises(ValueError, match="backoff_multiplier"):
        RetryConfig(backoff_multiplier=0.5)
    with pytest.raises(ValueError, match="initial_backoff_seconds"):
        RetryConfig(initial_backoff_seconds=-1.0)


def test_exponential_backoff_progression_and_max_cap() -> None:
    """Backoff scales exponentially and clamps at max_backoff_seconds."""
    cfg = RetryConfig(
        max_attempts=5,
        initial_backoff_seconds=1.0,
        backoff_multiplier=2.0,
        max_backoff_seconds=5.0,
        jitter=False,
    )
    strategy = RetryStrategy(cfg)
    delays = [strategy.compute_backoff(i) for i in range(5)]
    assert delays == [1.0, 2.0, 4.0, 5.0, 5.0]


def test_jitter_stays_within_plus_minus_25_percent() -> None:
    """Jitter randomizes computed backoff strictly within [0.75x, 1.25x]."""
    cfg = RetryConfig(
        initial_backoff_seconds=4.0,
        backoff_multiplier=2.0,
        max_backoff_seconds=60.0,
        jitter=True,
    )
    strategy = RetryStrategy(cfg, rng=random.Random(42))
    samples = [strategy.compute_backoff(0) for _ in range(100)]
    assert all(3.0 <= delay <= 5.0 for delay in samples)
    assert len(set(samples)) > 50


@pytest.mark.asyncio
async def test_execute_with_retry_recovers_after_transient_failures() -> None:
    """Strategy retries transient failures with expected backoff schedule."""
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    attempts = 0

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError(f"boom-{attempts}")
        return "recovered"

    cfg = RetryConfig(
        max_attempts=4,
        initial_backoff_seconds=0.5,
        backoff_multiplier=2.0,
        jitter=False,
    )
    outcome = await RetryStrategy(cfg, sleep_fn=fake_sleep).execute_with_retry(
        flaky, stage_name="experiment"
    )
    assert outcome.result == "recovered"
    assert outcome.attempts == 3
    assert slept == [0.5, 1.0]
    assert outcome.to_metadata()["retries_performed"] == 2
    assert len(outcome.history) == 3


@pytest.mark.asyncio
async def test_execute_with_retry_supports_sync_callables() -> None:
    """Sync callables also benefit from retry and history tracking."""
    calls = 0

    def sync_flaky() -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("transient")
        return 42

    async def noop_sleep(_d: float) -> None:
        return None

    outcome = await RetryStrategy(
        RetryConfig(max_attempts=2, initial_backoff_seconds=0.1, jitter=False),
        sleep_fn=noop_sleep,
    ).execute_with_retry(sync_flaky)
    assert outcome.result == 42
    assert outcome.attempts == 2


@pytest.mark.asyncio
async def test_execute_with_retry_stops_immediately_on_non_retryable_exception() -> None:
    """Non-retryable exceptions fail immediately on attempt 1 without sleeping."""
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    async def bad_input() -> None:
        raise ValueError("fatal validation error")

    cfg = RetryConfig(
        max_attempts=4,
        initial_backoff_seconds=1.0,
        retryable_exceptions=(ConnectionError, TimeoutError),
    )
    with pytest.raises(RetryExhaustedError) as exc_info:
        await RetryStrategy(cfg, sleep_fn=fake_sleep).execute_with_retry(bad_input)

    assert len(exc_info.value.history) == 1
    assert isinstance(exc_info.value.last_exception, ValueError)
    assert slept == []


@pytest.mark.asyncio
async def test_execute_with_retry_exhaustion_preserves_history() -> None:
    """Exhausting all attempts raises RetryExhaustedError with complete attempt audit."""
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    async def always_down() -> None:
        raise RuntimeError("503 unavailable")

    cfg = RetryConfig(
        max_attempts=3,
        initial_backoff_seconds=0.25,
        backoff_multiplier=2.0,
        jitter=False,
    )
    with pytest.raises(RetryExhaustedError) as exc_info:
        await RetryStrategy(cfg, sleep_fn=fake_sleep).execute_with_retry(
            always_down, stage_name="learning"
        )

    assert len(exc_info.value.history) == 3
    assert slept == [0.25, 0.5]
    assert exc_info.value.total_backoff_seconds == pytest.approx(0.75)
