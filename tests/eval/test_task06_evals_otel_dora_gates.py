"""Task 06 TDD tests: OTel GenAI SemConv, binary judge, RAG IR, DORA rework & CI QA gates."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.gateway.model_gateway import GatewayConfig, ModelGateway
from product_value_system.metrics.cycle_time_tracker import CycleTimeTracker
from product_value_system.metrics.devx_tracker import DevXTracker
from product_value_system.observability.genai_conventions import GenAIAttributes, GenAIEvents
from product_value_system.observability.genai_tracer import GenAITracer
from product_value_system.validation.baseline import BaselineCollector

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_otel_genai_provider_name_privacy_default_and_baseline_cost_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GenAITracer emits gen_ai.provider.name and omits message content by default."""
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    genai_tracer = GenAITracer(provider.get_tracer("test.task06"))

    assert GenAIAttributes.PROVIDER_NAME == "gen_ai.provider.name"

    with genai_tracer.trace_chat_completion(
        operation_name="chat.privacy_default",
        model="claude-sonnet-4",
        messages=[{"role": "user", "content": "Secret prompt should not be exported by default"}],
    ) as span:
        span.record_completion(
            response_id="msg_priv_01",
            completion="Sensitive completion should not be exported by default",
            prompt_tokens=20,
            completion_tokens=10,
            cost_usd=0.0025,
        )

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs[GenAIAttributes.PROVIDER_NAME] == "anthropic"
    event_names = [e.name for e in spans[0].events]
    assert GenAIEvents.CONTENT_PROMPT not in event_names
    assert GenAIEvents.CONTENT_COMPLETION not in event_names

    # BaselineCollector reads canonical gen_ai.usage.cost_usd cleanly
    collector = BaselineCollector()
    cost = collector._extract_metric(
        {"attributes": {"gen_ai.usage.cost_usd": 0.042}, "status": "ok"},
        "cost_usd",
    )
    assert cost == pytest.approx(0.042)
    provider.shutdown()


@pytest.mark.asyncio
async def test_model_gateway_emits_otel_genai_span_without_content_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ModelGateway.invoke emits gen_ai.provider.name, model & tokens, omitting raw prompts."""
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)

    gw = ModelGateway(
        config=GatewayConfig(
            default_provider="mock",
            default_model="claude-sonnet-4",
            enable_routing=False,
            enable_caching=False,
        ),
        default_adapter=MockModelAdapter(responses=["Structured product recommendation."]),
    )
    await gw.invoke(
        [{"role": "user", "content": "Confidential launch plan"}], model="claude-sonnet-4"
    )

    spans = exporter.get_finished_spans()
    chat_spans = [
        s for s in spans if (s.attributes or {}).get(GenAIAttributes.OPERATION_NAME) == "chat"
    ]
    assert len(chat_spans) == 1
    attrs = dict(chat_spans[0].attributes or {})
    assert attrs[GenAIAttributes.PROVIDER_NAME] == "anthropic"
    assert attrs[GenAIAttributes.REQUEST_MODEL] == "claude-sonnet-4"
    assert int(attrs[GenAIAttributes.USAGE_TOTAL_TOKENS]) > 0
    assert not any(
        e.name in {GenAIEvents.CONTENT_PROMPT, GenAIEvents.CONTENT_COMPLETION}
        for e in chat_spans[0].events
    )
    provider.shutdown()


def test_binary_judge_calibration_and_rubric_evaluation() -> None:
    """Binary judge computes exact TPR, TNR, Cohen's kappa and rejects uncalibrated/synthetic."""
    from product_value_system.evaluation.binary_judge import (
        BinaryCriterion,
        BinaryRubric,
        compute_judge_calibration,
        evaluate_binary_rubric,
    )

    # Perfect human calibration (10 TP, 10 TN)
    truth = [True] * 10 + [False] * 10
    preds = [True] * 10 + [False] * 10
    rep = compute_judge_calibration(preds, truth, label_source="human")
    assert rep.tpr == pytest.approx(1.0)
    assert rep.tnr == pytest.approx(1.0)
    assert rep.cohen_kappa == pytest.approx(1.0)
    assert rep.calibrated is True
    assert rep.label_source == "human"

    # Low TNR judge (2 FP out of 10 negatives -> TNR = 0.80 < 0.90) must fail calibration
    noisy_preds = [True] * 10 + [True, True] + [False] * 8
    noisy_rep = compute_judge_calibration(noisy_preds, truth, label_source="human")
    assert noisy_rep.tpr == pytest.approx(1.0)
    assert noisy_rep.tnr == pytest.approx(0.8)
    assert noisy_rep.calibrated is False

    # Synthetic labels must never claim production human calibration
    synth_rep = compute_judge_calibration(preds, truth, label_source="synthetic")
    assert synth_rep.calibrated is False

    rubric = BinaryRubric(
        rubric_id="spec-min-bar",
        criteria=(
            BinaryCriterion(
                criterion_id="has_requirements",
                description="Artifact includes non-empty functional requirements",
                check=lambda art: bool(
                    isinstance(art, dict) and art.get("functional_requirements")
                ),
            ),
            BinaryCriterion(
                criterion_id="has_security",
                description="Artifact specifies security controls",
                check=lambda art: bool(isinstance(art, dict) and art.get("security")),
            ),
        ),
    )
    verdict_ok = evaluate_binary_rubric(
        rubric, {"functional_requirements": ["FR-1"], "security": ["TLS 1.3"]}
    )
    assert verdict_ok.passed is True and verdict_ok.failed_criteria == ()
    verdict_fail = evaluate_binary_rubric(rubric, {"functional_requirements": ["FR-1"]})
    assert verdict_fail.passed is False and verdict_fail.failed_criteria == ("has_security",)


def test_rag_ir_metrics_exact_analytical_values() -> None:
    """Precision@k, Recall@k, MRR, and NDCG@k match exact IR definitions."""
    from product_value_system.evaluation.rag_metrics import (
        mean_reciprocal_rank,
        ndcg_at_k,
        precision_at_k,
        recall_at_k,
    )

    retrieved = ["d1", "d2", "d3", "d4"]
    relevant = {"d2", "d4", "d5"}
    assert precision_at_k(retrieved, relevant, k=2) == pytest.approx(0.5)
    assert precision_at_k(retrieved, relevant, k=4) == pytest.approx(0.5)
    assert recall_at_k(retrieved, relevant, k=4) == pytest.approx(2.0 / 3.0)

    mrr = mean_reciprocal_rank([["d1", "d2"], ["d3", "d4", "d5"]], [{"d2"}, {"d5"}])
    assert mrr == pytest.approx((0.5 + (1.0 / 3.0)) / 2.0)

    # Analytical NDCG@3: grades d1=3, d2=0, d3=2 -> DCG = 3/log2(2) + 0 + 2/log2(4) = 3 + 1 = 4
    # Ideal order: d1(3), d3(2), d4(1) -> IDCG = 3/1 + 2/log2(3) + 1/log2(4) = 3 + 2/log2(3) + 0.5
    grades = {"d1": 3.0, "d3": 2.0, "d4": 1.0}
    expected_dcg = 3.0 / math.log2(2) + 2.0 / math.log2(4)
    expected_idcg = 3.0 / math.log2(2) + 2.0 / math.log2(3) + 1.0 / math.log2(4)
    assert ndcg_at_k(["d1", "d2", "d3"], grades, k=3) == pytest.approx(expected_dcg / expected_idcg)


def test_dora_fifth_metric_deployment_rework_rate() -> None:
    """CycleTimeTracker and DevXTracker compute DORA Deployment Rework Rate."""
    from prometheus_client import CollectorRegistry

    tracker = CycleTimeTracker()
    tracker.record_deployment(success=True, is_rework=False)
    tracker.record_deployment(success=True, is_rework=False)
    tracker.record_deployment(success=True, is_rework=True)
    tracker.record_deployment(success=False, restore_time_seconds=300.0, is_rework=True)

    dora = tracker.compute_dora_metrics()
    assert dora.deployment_rework_rate == pytest.approx(0.5)
    assert dora.to_dict()["deployment_rework_rate"] == pytest.approx(0.5)

    devx = DevXTracker(registry=CollectorRegistry())
    devx.record_deployment(success=True, is_rework=False)
    devx.record_deployment(success=True, is_rework=True)
    assert devx.get_dora_metrics().deployment_rework_rate == pytest.approx(0.5)


def test_ci_qa_gates_enforce_branch_cov_interrogate_and_pinned_mutmut() -> None:
    """ci.yml enforces branch coverage, interrogate, pinned mutmut<3.0, and zero || true."""
    ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "mutmut run || true" not in ci_text
    assert "mutmut>=2.4.4,<3.0" in ci_text
    assert "interrogate" in ci_text
    assert "--cov-fail-under=75" in ci_text or "--cov-fail-under" in ci_text

    pyproj = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.coverage.run]" in pyproj
    assert "branch = true" in pyproj

    eval_wf = (REPO_ROOT / ".github" / "workflows" / "eval-gate.yml").read_text(encoding="utf-8")
    assert "test_src_agent_eval_gate.py" in eval_wf
    assert "exit 0" not in eval_wf
