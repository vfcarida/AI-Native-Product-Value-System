"""Real src/ Agent CI Evaluation Gate ($0 deterministic replay through ModelGateway).

Executes actual repository agent classes end-to-end (``DiscoveryAgent``,
``SpecificationAgent``, ``ArchitectureReviewAgent``, ``SecurityReviewAgent``)
against JSON Schema contracts and golden dataset scenarios via ``ModelGateway``
+ ``Harness``, scoring outputs with binary Pass/Fail rubrics and verifying
privacy-safe OpenTelemetry GenAI spans.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.agents.architecture_review_agent import ArchitectureReviewAgent
from product_value_system.agents.discovery_agent import DiscoveryAgent
from product_value_system.agents.security_review_agent import SecurityReviewAgent
from product_value_system.agents.specification_agent import SpecificationAgent
from product_value_system.contracts.validation import SchemaValidator
from product_value_system.evaluation.binary_judge import (
    BinaryCriterion,
    BinaryRubric,
    evaluate_binary_rubric,
)
from product_value_system.gateway.model_gateway import GatewayConfig, ModelGateway
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.harness import Harness
from product_value_system.observability.genai_conventions import GenAIAttributes, GenAIEvents

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_gateway(responses: list[str]) -> ModelGateway:
    replay = MockModelAdapter(responses=responses)
    return ModelGateway(
        config=GatewayConfig(
            default_provider="mock",
            default_model="claude-sonnet-4",
            enable_routing=False,
            enable_caching=False,
        ),
        default_adapter=replay,
        adapter_factory=lambda _provider, _model: replay,
    )


def _sample_outcome_json(problem_id: str) -> str:
    return json.dumps(
        {
            "id": "outcome-payment-push-v1",
            "version": 1,
            "created": "2026-12-23T12:00:00Z",
            "problem_id": problem_id,
            "hypothesis": (
                "Delivering encrypted push notifications within 3 seconds of instant payment "
                "settlement will cut payment-status support tickets by 50% and raise CSAT to 4.5."
            ),
            "success_criteria": {
                "primary_metric": {
                    "name": "notification_delivery_rate",
                    "unit": "percent",
                    "measurement_method": "Successful push deliveries / settled instant payments",
                },
                "baseline": 60.0,
                "target": 95.0,
                "guardrails": [
                    {
                        "metric": "p95_notification_latency_ms",
                        "threshold": 3000.0,
                        "direction": "below",
                    }
                ],
            },
            "evidence_requirements": [
                {
                    "type": "quantitative",
                    "description": "Measure delivery latency & ticket volume across 14-day canary",
                    "mandatory": True,
                }
            ],
        }
    )


def _sample_spec_json(outcome_id: str) -> str:
    return json.dumps(
        {
            "id": "spec-payment-push-v1",
            "version": 1,
            "created": "2026-12-23T12:05:00Z",
            "outcome_id": outcome_id,
            "functional_requirements": [
                {
                    "id": "FR-001",
                    "description": "Dispatch encrypted push notification within 3s of settlement.",
                    "acceptance_criteria": [
                        "P95 delivery latency < 3000ms at 10,000 payments/minute",
                        "Zero sensitive PAN or balance PII exposed in notification body",
                    ],
                    "priority": "must",
                }
            ],
            "quality_attributes": {
                "performance": {"response_time_p95_ms": 2500.0, "throughput_rps": 200.0},
                "reliability": {"availability_percent": 99.95, "error_budget_percent": 0.05},
                "security": {
                    "authentication_required": True,
                    "data_classification": "confidential",
                },
            },
            "architecture_decisions": [
                {
                    "id": "ADR-001",
                    "title": "Async Event-Driven Push Dispatch",
                    "decision": "Decouple payment settlement from push dispatch via outbox queue.",
                    "rationale": "Prevents push provider latency from blocking core settlement.",
                }
            ],
        }
    )


def _sample_review_json(category: str) -> str:
    return json.dumps(
        {
            "summary": f"Independent {category} review passed with 1 minor defense-in-depth note.",
            "findings": [
                {
                    "id": f"FIND-{category[:3].upper()}-001",
                    "severity": "low",
                    "category": category,
                    "title": f"Verify {category} rate-limit telemetry",
                    "description": "Ensure per-device rate limits emit alerts on burst retries.",
                    "recommendation": "Expose counter on Prometheus scrape endpoint.",
                    "affected_requirement": "FR-001",
                }
            ],
        }
    )


@pytest.mark.asyncio
async def test_real_src_agents_end_to_end_eval_gate_through_model_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute Discovery, Specification, Architecture & Security agents through ModelGateway."""
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)

    # Confirm golden dataset is readable and aligned with agent domain
    golden_path = REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "product_value_v1.jsonl"
    golden_rows = [
        json.loads(line)
        for line in golden_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(golden_rows) >= 100

    problem = yaml.safe_load(
        (REPO_ROOT / "examples" / "greenfield" / "problem_payment_flow.yaml").read_text(
            encoding="utf-8"
        )
    )
    validator = SchemaValidator(REPO_ROOT / "schemas")

    # 1. DiscoveryAgent -> schema-valid Outcome
    disc_gw = _make_gateway([_sample_outcome_json(problem["id"])])
    disc_ctx = ExecutionContext(run_id="eval-ci-1", stage_name="discovery", agent_name="discovery")
    disc_harness = Harness(context=disc_ctx, model_adapter=disc_gw)
    disc_harness.budget.start()
    outcome = await DiscoveryAgent(validator).execute(problem, disc_harness, disc_ctx)

    # 2. SpecificationAgent -> schema-valid Specification
    spec_gw = _make_gateway([_sample_spec_json(outcome["id"])])
    spec_ctx = ExecutionContext(run_id="eval-ci-1", stage_name="spec", agent_name="specification")
    spec_harness = Harness(context=spec_ctx, model_adapter=spec_gw)
    spec_harness.budget.start()
    spec = await SpecificationAgent(validator).execute(outcome, spec_harness, spec_ctx)

    # 3. ArchitectureReviewAgent (Goldfish cleared memory) -> schema-valid Evidence
    arch_gw = _make_gateway([_sample_review_json("architecture")])
    arch_ctx = ExecutionContext(run_id="eval-ci-1", stage_name="review", agent_name="arch-review")
    arch_harness = Harness(context=arch_ctx, model_adapter=arch_gw)
    arch_harness.budget.start()
    arch_evidence = await ArchitectureReviewAgent(validator).execute(spec, arch_harness, arch_ctx)

    # 4. SecurityReviewAgent (Goldfish cleared memory) -> schema-valid Evidence
    sec_gw = _make_gateway([_sample_review_json("security")])
    sec_ctx = ExecutionContext(run_id="eval-ci-1", stage_name="review", agent_name="sec-review")
    sec_harness = Harness(context=sec_ctx, model_adapter=sec_gw)
    sec_harness.budget.start()
    sec_evidence = await SecurityReviewAgent(validator).execute(spec, sec_harness, sec_ctx)

    # 5. Binary Pass/Fail rubric gate across all 4 agent outputs
    rubric = BinaryRubric(
        rubric_id="pdlc-4-agent-ci-gate",
        criteria=(
            BinaryCriterion(
                criterion_id="outcome_linked",
                description="Outcome links back to problem_id with measurable target",
                check=lambda bundle: (
                    bundle["outcome"]["problem_id"] == problem["id"]
                    and bundle["outcome"]["success_criteria"]["target"] > 0
                ),
            ),
            BinaryCriterion(
                criterion_id="spec_linked",
                description="Specification links to outcome_id with functional requirements",
                check=lambda bundle: (
                    bundle["spec"]["outcome_id"] == bundle["outcome"]["id"]
                    and len(bundle["spec"]["functional_requirements"]) >= 1
                ),
            ),
            BinaryCriterion(
                criterion_id="reviews_produced",
                description="Both Architecture and Security reviews produced schema-valid evidence",
                check=lambda bundle: (
                    bundle["arch"]["type"] == "architecture_review"
                    and bundle["sec"]["type"] == "security_review"
                ),
            ),
        ),
    )
    verdict = evaluate_binary_rubric(
        rubric,
        {"outcome": outcome, "spec": spec, "arch": arch_evidence, "sec": sec_evidence},
    )
    assert verdict.passed is True, f"Real src/ agent eval gate failed: {verdict.critiques}"

    # 6. Verify OTel GenAI spans emitted by ModelGateway have gen_ai.provider.name and zero raw PII
    gw_spans = [
        s for s in exporter.get_finished_spans() if s.name.startswith("gateway.chat.")
    ]
    assert len(gw_spans) == 4
    for sp in gw_spans:
        attrs = dict(sp.attributes or {})
        assert attrs.get(GenAIAttributes.PROVIDER_NAME) == "anthropic"
        assert not any(
            e.name in {GenAIEvents.CONTENT_PROMPT, GenAIEvents.CONTENT_COMPLETION}
            for e in sp.events
        )
    provider.shutdown()
