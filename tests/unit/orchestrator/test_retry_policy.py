"""Unit tests for RetryPolicy, backoff registry, CircuitBreaker, and SkipPolicy (W5-02)."""

from __future__ import annotations

import random
from typing import Any

import pytest

from product_value_system.orchestrator import (
    BackoffStrategy,
    CircuitBreaker,
    CircuitBreakerOpenError,
    RetryPolicy,
    SkipPolicy,
    Stage,
    WorkflowContext,
    WorkflowStageResult,
    already_completed,
    low_priority_if,
    metadata_equals,
    metadata_flag_set,
    precondition_failed,
    register_backoff_strategy,
    skip_if_stage_succeeded,
    stage_result_exists,
    unregister_backoff_strategy,
)

pytestmark = pytest.mark.unit


def test_constant_linear_and_exponential_backoff() -> None:
    const = RetryPolicy(
        backoff_strategy=BackoffStrategy.CONSTANT, base_delay_seconds=2.0, jitter=False
    )
    assert [const.compute_delay(i) for i in (1, 2, 3)] == [2.0, 2.0, 2.0]

    lin = RetryPolicy(backoff_strategy=BackoffStrategy.LINEAR, base_delay_seconds=1.5, jitter=False)
    assert [lin.compute_delay(i) for i in (1, 2, 3)] == [1.5, 3.0, 4.5]

    exp = RetryPolicy(
        backoff_strategy=BackoffStrategy.EXPONENTIAL, base_delay_seconds=1.0, jitter=False
    )
    assert [exp.compute_delay(i) for i in (1, 2, 3, 4)] == [1.0, 2.0, 4.0, 8.0]


def test_exponential_max_delay_capped() -> None:
    policy = RetryPolicy(
        backoff_strategy=BackoffStrategy.EXPONENTIAL,
        base_delay_seconds=1.0,
        max_delay_seconds=10.0,
        jitter=False,
    )
    assert policy.compute_delay(10) == 10.0


def test_exponential_with_jitter_bounded() -> None:
    policy = RetryPolicy(
        backoff_strategy=BackoffStrategy.EXPONENTIAL_JITTER,
        base_delay_seconds=4.0,
        max_delay_seconds=20.0,
        rng=random.Random(42),
    )
    for _ in range(10):
        delay = policy.compute_delay(2)  # raw = 8.0
        assert 4.0 <= delay <= 8.0


def test_custom_backoff_strategy_registration() -> None:
    register_backoff_strategy("quadratic", lambda attempt, base: base * (attempt**2))
    try:
        policy = RetryPolicy(backoff_strategy="quadratic", base_delay_seconds=1.0, jitter=False)
        assert [policy.compute_delay(i) for i in (1, 2, 3)] == [1.0, 4.0, 9.0]
    finally:
        assert unregister_backoff_strategy("quadratic") is True
        assert unregister_backoff_strategy("quadratic") is False


def test_register_backoff_validation_errors() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        register_backoff_strategy("  ", lambda a, b: b)
    with pytest.raises(TypeError, match="callable"):
        register_backoff_strategy("bad", "noop")  # type: ignore[arg-type]


def test_misconfigured_retry_policy_falls_back_to_safe_defaults() -> None:
    policy = RetryPolicy(
        max_attempts=-2,
        backoff_strategy="unknown_curve",
        base_delay_seconds=-1.0,
        max_delay_seconds=-5.0,
        retryable_exceptions=(),
    )
    assert policy.max_attempts == 3
    assert policy.base_delay_seconds == 1.0
    assert policy.max_delay_seconds == 60.0
    assert policy.backoff_strategy == BackoffStrategy.EXPONENTIAL
    assert policy.retryable_exceptions == ()

    capped = RetryPolicy(base_delay_seconds=10.0, max_delay_seconds=2.0)
    assert capped.max_delay_seconds == 10.0

    # Valid string enum coerces automatically
    coerced = RetryPolicy(backoff_strategy="linear")
    assert coerced.backoff_strategy == BackoffStrategy.LINEAR


def test_retryable_vs_non_retryable_exceptions() -> None:
    policy = RetryPolicy(max_attempts=5, retryable_exceptions=(ValueError,))
    assert policy.should_retry(1, ValueError("ok")) is True
    assert policy.should_retry(5, ValueError("exhausted")) is False
    assert policy.should_retry(1, TypeError("fatal")) is False


def test_circuit_breaker_lifecycle_and_sanitization() -> None:
    cb = CircuitBreaker(failure_threshold=0, reset_timeout_seconds=-1.0)
    assert cb.failure_threshold == 5
    assert cb.reset_timeout_seconds == 300.0

    breaker = CircuitBreaker(failure_threshold=2, reset_timeout_seconds=10.0)
    assert breaker.state == "closed"
    assert breaker.allow_request(now=100.0) is True
    breaker.record_failure(now=100.0)
    assert breaker.consecutive_failures == 1
    breaker.record_failure(now=101.0)
    assert breaker.is_open(now=105.0) is True
    with pytest.raises(CircuitBreakerOpenError) as exc_info:
        breaker.ensure_closed("svc", now=105.0)
    assert exc_info.value.failure_count == 2
    assert "reset()" in str(exc_info.value)

    assert breaker.get_state(now=112.0) == "half_open"
    assert breaker.allow_request(now=112.0) is True
    breaker.record_success()
    assert breaker.get_state(now=112.0) == "closed"

    breaker.record_failure(now=120.0)
    breaker.record_failure(now=121.0)
    breaker.reset()
    assert breaker.state == "closed"


def test_retry_policy_circuit_breaker_methods() -> None:
    no_cb = RetryPolicy()
    assert no_cb.is_circuit_open() is False
    no_cb.record_failure()
    no_cb.record_success()
    no_cb.reset_circuit()

    policy = RetryPolicy(max_attempts=3, circuit_breaker_threshold=2)
    policy.record_failure()
    policy.record_failure()
    assert policy.is_circuit_open() is True
    with pytest.raises(CircuitBreakerOpenError):
        policy.should_retry(1, ValueError("err"))
    policy.reset_circuit()
    assert policy.is_circuit_open() is False


async def test_stage_retries_and_succeeds_on_third_attempt() -> None:
    attempts: list[int] = []

    async def _flaky() -> str:
        attempts.append(len(attempts) + 1)
        if len(attempts) < 3:
            raise ConnectionError("transient")
        return "recovered"

    stage = Stage(
        name="api_call",
        executor=_flaky,
        retry_policy=RetryPolicy(
            max_attempts=3,
            backoff_strategy=BackoffStrategy.EXPONENTIAL,
            base_delay_seconds=0.001,
            jitter=False,
        ),
    )
    res = await stage.execute(WorkflowContext())
    assert res.succeeded is True
    assert res.output == "recovered"
    assert res.retry_count == 2
    assert len(res.retry_history) == 2
    assert attempts == [1, 2, 3]


async def test_stage_retries_based_on_result_predicate() -> None:
    calls = 0

    def _poll() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"ready": calls >= 2}

    policy = RetryPolicy(
        max_attempts=3,
        base_delay_seconds=0.001,
        jitter=False,
        retry_predicate=lambda res: not bool(res.output.get("ready")),
    )
    res = await Stage("poll", executor=_poll, retry_policy=policy).execute(WorkflowContext())
    assert res.succeeded is True
    assert res.output == {"ready": True}
    assert res.retry_count == 1
    assert policy.should_retry_result(3, res) is False


async def test_stage_fails_fast_when_policy_or_shared_circuit_opens() -> None:
    policy = RetryPolicy(max_attempts=5, base_delay_seconds=0.0, circuit_breaker_threshold=2)
    calls = 0

    def _always_fail() -> None:
        nonlocal calls
        calls += 1
        raise ValueError("bad")

    stage = Stage("fragile", executor=_always_fail, retry_policy=policy)
    r1 = await stage.execute(WorkflowContext())
    assert r1.failed is True
    assert calls == 2
    assert r1.exception_type == "CircuitBreakerOpenError"

    r2 = await stage.execute(WorkflowContext())
    assert r2.failed is True
    assert calls == 2  # blocked immediately before invoking executor


async def test_stage_accepts_direct_workflow_stage_result_and_timeout_remediation() -> None:
    s_fail = Stage("direct_fail", executor=lambda: WorkflowStageResult(failed=True, error="nope"))
    res_f = await s_fail.execute(WorkflowContext(), shared_circuit_breaker=CircuitBreaker(5))
    assert res_f.failed is True
    assert res_f.stage_name == "direct_fail"

    import asyncio

    async def _slow() -> None:
        await asyncio.sleep(0.2)

    res_t = await Stage("slow", executor=_slow, timeout_seconds=0.01).execute(WorkflowContext())
    assert res_t.failed is True
    assert "timeout_seconds" in (res_t.error or "")

    res_none = await Stage("marker", executor=None).execute(WorkflowContext())
    assert res_none.succeeded is True


async def test_stage_generic_exception_remediation_message() -> None:
    res = await Stage("gen", executor=lambda: (_ for _ in ()).throw(RuntimeError("oops"))).execute(
        WorkflowContext()
    )
    assert res.failed is True
    assert "Remediation:" in (res.error or "")


def test_skip_policy_already_completed_and_stage_result_exists() -> None:
    ctx = WorkflowContext()
    ctx.record_result(WorkflowStageResult(stage_name="done", succeeded=True))
    ctx.record_result(WorkflowStageResult(stage_name="failed", failed=True))
    ctx.record_result(WorkflowStageResult(stage_name="skipped", skipped=True))

    assert already_completed("done").should_skip(ctx) is True
    assert already_completed("failed").should_skip(ctx) is False
    assert already_completed("missing").should_skip(ctx) is False
    assert stage_result_exists("failed").should_skip(ctx) is True
    assert stage_result_exists("skipped").should_skip(ctx) is False


def test_skip_policy_metadata_low_priority_precondition_and_alternative() -> None:
    ctx = WorkflowContext(metadata={"priority": "low", "time_limited": True, "dry_run": True})
    ctx.record_result(WorkflowStageResult(stage_name="primary", succeeded=True))
    ctx.record_result(WorkflowStageResult(stage_name="gate", failed=True))

    assert metadata_flag_set("dry_run").should_skip(ctx) is True
    assert low_priority_if(metadata_equals("time_limited", True)).should_skip(ctx) is True
    assert low_priority_if(lambda c: True).should_skip(ctx) is True
    assert low_priority_if(True).should_skip(ctx) is True
    assert (
        low_priority_if(True).should_skip(WorkflowContext(metadata={"priority": "high"})) is False
    )
    assert precondition_failed("gate").should_skip(ctx) is True
    assert precondition_failed("primary").should_skip(ctx) is False
    assert skip_if_stage_succeeded("primary").should_skip(ctx) is True


def test_skip_policy_error_in_predicate_returns_false() -> None:
    pol = SkipPolicy(lambda _c: (_ for _ in ()).throw(RuntimeError("err")), "safe")
    assert pol.should_skip(WorkflowContext()) is False


async def test_stage_skipped_preserves_prior_succeeded_result() -> None:
    called = False

    def _exec() -> str:
        nonlocal called
        called = True
        return "new"

    ctx = WorkflowContext()
    ctx.record_result(WorkflowStageResult(stage_name="step_a", output="cached", succeeded=True))
    stage = Stage("step_a", executor=_exec, skip_policy=already_completed("step_a"))
    res = await stage.execute(ctx)
    assert res.skipped is True
    assert called is False
    # Cached succeeded entry preserved for future idempotent runs
    assert ctx.get_result("step_a") is not None
    assert ctx.get_result("step_a").succeeded is True  # type: ignore[union-attr]
    assert ctx.get_result("step_a").output == "cached"  # type: ignore[union-attr]


def test_workflow_context_json_roundtrip_and_invalid_json() -> None:
    ctx = WorkflowContext(workflow_id="wf-rt", inputs={"x": 1}, metadata={"env": "prod"})
    ctx.record_result(WorkflowStageResult(stage_name="s1", output={"v": 2}, succeeded=True))
    ctx.record_branch("b1", "then")
    raw = ctx.to_json()
    restored = WorkflowContext.from_json(raw)
    assert restored.workflow_id == "wf-rt"
    assert restored.inputs == {"x": 1}
    assert restored.metadata == {"env": "prod"}
    assert restored.stage_results["s1"].output == {"v": 2}
    assert restored.branches_taken == {"b1": "then"}
    assert len(restored.audit_trail) == 1

    with pytest.raises(ValueError, match="JSON object"):
        WorkflowContext.from_json("[1, 2, 3]")


def test_exponential_with_jitter_true_stays_within_half_to_full() -> None:
    policy = RetryPolicy(
        backoff_strategy=BackoffStrategy.EXPONENTIAL,
        base_delay_seconds=2.0,
        max_delay_seconds=16.0,
        jitter=True,
        rng=random.Random(7),
    )
    val = policy.compute_delay(3)  # raw = 8.0
    assert 4.0 <= val <= 8.0


def test_compute_delay_clamps_non_positive_attempt_to_one() -> None:
    policy = RetryPolicy(
        backoff_strategy=BackoffStrategy.LINEAR, base_delay_seconds=3.0, jitter=False
    )
    assert policy.compute_delay(0) == 3.0
    assert policy.compute_delay(-5) == 3.0


def test_compute_delay_zero_base_returns_zero_even_with_jitter() -> None:
    policy = RetryPolicy(
        backoff_strategy=BackoffStrategy.EXPONENTIAL_JITTER, base_delay_seconds=0.0
    )
    assert policy.compute_delay(4) == 0.0


async def test_stage_non_retryable_exception_executes_once() -> None:
    calls = 0

    def _type_err() -> None:
        nonlocal calls
        calls += 1
        raise TypeError("do not retry")

    policy = RetryPolicy(
        max_attempts=5, base_delay_seconds=0.0, retryable_exceptions=(ConnectionError,)
    )
    res = await Stage("strict", executor=_type_err, retry_policy=policy).execute(WorkflowContext())
    assert res.failed is True
    assert calls == 1
    assert res.retry_count == 0


async def test_stage_shared_circuit_breaker_blocks_when_open() -> None:
    breaker = CircuitBreaker(failure_threshold=1, reset_timeout_seconds=60.0)
    breaker.record_failure()
    called = False

    def _work() -> str:
        nonlocal called
        called = True
        return "ok"

    res = await Stage("guarded", executor=_work).execute(
        WorkflowContext(), shared_circuit_breaker=breaker
    )
    assert res.failed is True
    assert called is False
    assert res.exception_type == "CircuitBreakerOpenError"


def test_retry_policy_should_retry_result_without_predicate_and_open_circuit() -> None:
    plain = RetryPolicy(max_attempts=3)
    assert plain.should_retry_result(1, WorkflowStageResult()) is False

    guarded = RetryPolicy(
        max_attempts=3, retry_predicate=lambda _r: True, circuit_breaker_threshold=1
    )
    guarded.record_failure()
    with pytest.raises(CircuitBreakerOpenError):
        guarded.should_retry_result(1, WorkflowStageResult())


def test_workflow_stage_result_flag_normalization_and_roundtrip() -> None:
    from product_value_system.orchestrator.stage import StageResult

    assert StageResult is WorkflowStageResult
    r_false = WorkflowStageResult(stage_name="f", succeeded=False)
    assert r_false.failed is True and r_false.succeeded is False
    r_skip = WorkflowStageResult(stage_name="s", skipped=True, skip_reason="cached")
    assert r_skip.succeeded is False and r_skip.failed is False
    rebuilt = WorkflowStageResult.from_dict(r_skip.to_dict())
    assert rebuilt.skipped is True and rebuilt.skip_reason == "cached"
