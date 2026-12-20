"""Discovery Studio, Digital Twin Lab & Experiment Designer Router (Wave 11.2 / v5.1.0).

Unlocks dark backend product-lifecycle engines over REST + SSE while strictly
preserving the Slim ASGI Boot invariant (all ``discovery``, ``simulation``, and
``scipy``-backed ``experiment`` imports stay lazy inside handlers):
- ``/api/v1/discovery/*`` (PII-redacted interview synthesis, OST growth, contradictions)
- ``/api/v1/simulations/*`` (50 personas, 50 scenarios, live TinyTroupe focus groups + SSE)
- ``/api/v1/experiments/*`` (interactive Power Analysis + sensitivity curve + saved designs)
"""

from __future__ import annotations

import json
import math
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.persistence.product_store import (
    DiscoveryArtifactRecord,
    ProductExperimentRecord,
    ProductMemoryRecord,
    SimulationSessionRecord,
    SQLiteProductPlatformStore,
    new_artifact_id,
    new_experiment_id,
    new_memory_id,
    new_simulation_id,
)


class SynthesizeInterviewRequest(BaseModel):
    """Payload for PII-redacted interview synthesis and Opportunity Map extraction."""

    title: str = Field(min_length=1, max_length=200)
    transcript_text: str = Field(min_length=10, max_length=50000)
    initiative_id: str | None = None
    append_to_ost: bool = True


class EvidenceContradictionsRequest(BaseModel):
    """Payload to detect semantic contradictions across multi-source product claims."""

    claims: list[dict[str, Any]] = Field(min_length=2)


class RunSimulationRequest(BaseModel):
    """Payload to run a Digital Twin / TinyTroupe simulation session."""

    scenario_id: str | None = None
    custom_task: str = Field(default="", max_length=4000)
    persona_ids: list[str] = Field(default_factory=list)
    custom_persona_descriptions: list[str] = Field(default_factory=list)
    initiative_id: str | None = None
    max_turns: int = Field(default=6, ge=2, le=20)
    propose_memories: bool = True


class PowerAnalysisRequest(BaseModel):
    """Payload for interactive A/B experiment statistical power & sample size sizing."""

    baseline_rate: float = Field(default=0.10, gt=0.001, lt=0.999)
    mde_relative: float = Field(default=0.15, gt=0.01, lt=2.0)
    alpha: float = Field(default=0.05, gt=0.001, lt=0.25)
    power: float = Field(default=0.80, gt=0.50, lt=0.999)
    daily_traffic: int = Field(default=2000, ge=10, le=10_000_000)


class CreateExperimentRequest(BaseModel):
    """Payload to save an A/B experiment design linked to an Initiative."""

    name: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field(min_length=5, max_length=2000)
    initiative_id: str | None = None
    baseline_rate: float = Field(default=0.10, gt=0.001, lt=0.999)
    mde_relative: float = Field(default=0.15, gt=0.01, lt=2.0)
    alpha: float = Field(default=0.05, gt=0.001, lt=0.25)
    power: float = Field(default=0.80, gt=0.50, lt=0.999)
    daily_traffic: int = Field(default=2000, ge=10, le=10_000_000)
    guardrails: list[str] = Field(default_factory=lambda: ["p95_latency_ms", "error_rate_pct"])


def _norm_ppf_approx(p: float) -> float:
    """Pure-Python Abramowitz-Stegun inverse standard normal quantile for slim containers."""
    if p <= 0.0 or p >= 1.0:
        raise ValueError("Probability must be in (0, 1)")
    sign = -1.0 if p < 0.5 else 1.0
    q = p if p < 0.5 else 1.0 - p
    t = math.sqrt(-2.0 * math.log(q))
    c0, c1, c2 = 2.515517, 0.802853, 0.010328
    d1, d2, d3 = 1.432788, 0.189269, 0.001308
    val = t - (c0 + c1 * t + c2 * t * t) / (1.0 + d1 * t + d2 * t * t + d3 * t * t * t)
    return sign * val


def _compute_power_payload(req: PowerAnalysisRequest) -> dict[str, Any]:
    """Compute exact power sizing via ``PowerAnalysis`` (scipy) or pure-Python fallback."""
    p1 = req.baseline_rate
    p2 = min(0.999, p1 * (1.0 + req.mde_relative))
    cohen_h = abs(2.0 * math.asin(math.sqrt(p2)) - 2.0 * math.asin(math.sqrt(p1)))

    backend = "scipy"
    try:
        from product_value_system.experiment.power_analysis import PowerAnalysis

        pa = PowerAnalysis()
        res = pa.calculate_sample_size(
            effect_size=max(0.01, cohen_h),
            alpha=req.alpha,
            power=req.power,
            test_type="z_test_proportions",
        )
        n_per_group = int(res.sample_size_per_group)
        interpretation = res.interpretation
    except Exception:
        backend = "pure_python"
        z_a = _norm_ppf_approx(1.0 - req.alpha / 2.0)
        z_b = _norm_ppf_approx(req.power)
        p_bar = (p1 + p2) / 2.0
        num = (
            z_a * math.sqrt(2.0 * p_bar * (1.0 - p_bar))
            + z_b * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))
        ) ** 2
        n_per_group = max(10, int(math.ceil(num / max(1e-9, (p2 - p1) ** 2))))
        interpretation = "medium effect" if cohen_h >= 0.35 else "small effect"

    total_n = n_per_group * 2
    est_days = max(1, int(math.ceil(total_n / max(1, req.daily_traffic))))

    curve: list[dict[str, Any]] = []
    for rel_mde in (0.05, 0.10, 0.15, 0.20, 0.30, 0.40):
        cand_p2 = min(0.999, p1 * (1.0 + rel_mde))
        h = max(0.01, abs(2.0 * math.asin(math.sqrt(cand_p2)) - 2.0 * math.asin(math.sqrt(p1))))
        z_a = _norm_ppf_approx(1.0 - req.alpha / 2.0)
        z_b = _norm_ppf_approx(req.power)
        n_est = max(10, int(math.ceil(2.0 * ((z_a + z_b) / h) ** 2)))
        curve.append(
            {
                "mde_pct": int(rel_mde * 100),
                "sample_per_group": n_est,
                "total_sample": n_est * 2,
                "estimated_days": max(1, int(math.ceil((n_est * 2) / max(1, req.daily_traffic)))),
            }
        )

    return {
        "backend": backend,
        "baseline_rate": round(p1, 4),
        "target_rate": round(p2, 4),
        "mde_relative": round(req.mde_relative, 4),
        "cohen_h": round(cohen_h, 4),
        "alpha": req.alpha,
        "power": req.power,
        "sample_size_per_group": n_per_group,
        "total_sample_size": total_n,
        "daily_traffic": req.daily_traffic,
        "estimated_days": est_days,
        "interpretation": interpretation,
        "sensitivity_curve": curve,
    }


async def _resolve_simulation_personas(req: RunSimulationRequest) -> list[Any]:
    """Load requested library personas and/or synthesize ad-hoc personas."""
    from product_value_system.simulation.persona_manager import PersonaManager

    pm = PersonaManager()
    personas: list[Any] = []
    for pid in req.persona_ids[:8]:
        personas.append(await pm.load_persona(pid))
    for idx, desc in enumerate(req.custom_persona_descriptions[:4], start=1):
        if desc.strip():
            personas.append(
                await pm.create_persona(description=desc.strip(), name=f"Twin Persona {idx}")
            )
    if not personas:
        all_personas = await pm.list_personas()
        personas = all_personas[:3]
    return personas


async def _execute_simulation(
    *,
    req: RunSimulationRequest,
    tenant_id: str,
    user_id: str,
    product_store: SQLiteProductPlatformStore,
) -> SimulationSessionRecord:
    """Execute a TinyTroupe simulation, score realism, persist, and propose memories."""
    from product_value_system.simulation.realism_evaluator import RealismEvaluator
    from product_value_system.simulation.scenario_runner import Scenario, ScenarioRunner

    runner = ScenarioRunner()
    personas = await _resolve_simulation_personas(req)
    if req.scenario_id:
        base_sc = runner.load_scenario(req.scenario_id)
        task_text = (
            f"{base_sc.task}\n\nProduct Concept Context:\n{req.custom_task.strip()}"
            if req.custom_task.strip()
            else base_sc.task
        )
        scenario = Scenario(
            id=base_sc.id,
            name=base_sc.name,
            task=task_text,
            required_personas=len(personas),
            category=base_sc.category,
            description=base_sc.description,
            max_turns=req.max_turns,
        )
    else:
        scenario = Scenario(
            id="custom_focus_group",
            name="Interactive Digital Twin Focus Group",
            task=req.custom_task.strip() or "Evaluate the proposed product value proposition.",
            required_personas=len(personas),
            category="group_decision",
            max_turns=req.max_turns,
        )

    sim_res = await runner.run_scenario(scenario, personas, max_turns=req.max_turns)
    realism_score = await RealismEvaluator().evaluate(sim_res.transcript, personas)
    overall_realism = round(float(realism_score.overall_score), 2)
    realism_issues = [
        *realism_score.hallucinations,
        *realism_score.inconsistencies,
        *realism_score.warnings,
    ]
    realism_dict: dict[str, Any] = {
        "overall_score": overall_realism,
        "response_diversity": round(float(realism_score.response_diversity), 2),
        "demographic_consistency": round(float(realism_score.demographic_consistency), 2),
        "interaction_plausibility": round(float(realism_score.interaction_plausibility), 2),
        "conversational_coherence": round(float(realism_score.conversational_coherence), 2),
        "meets_threshold": bool(realism_score.meets_threshold),
        "issues": realism_issues,
    }

    session_rec = SimulationSessionRecord(
        session_id=new_simulation_id(),
        tenant_id=tenant_id,
        initiative_id=req.initiative_id,
        scenario_id=scenario.id,
        scenario_name=scenario.name,
        prompt_context=req.custom_task.strip(),
        persona_ids=[p.id for p in personas],
        transcript=list(sim_res.transcript),
        feedback=dict(sim_res.structured_feedback),
        realism=realism_dict,
        disclaimer=sim_res.disclaimer,
        created_by=user_id,
    )
    saved = await product_store.save_simulation(session_rec)

    if req.propose_memories and sim_res.structured_feedback:
        concerns = sim_res.structured_feedback.get("concerns") or []
        summary_fact = (
            f"Digital Twin Focus Group ({scenario.name}) flagged: {concerns[0]}"
            if concerns
            else (
                f"Digital Twin simulation '{scenario.name}' completed with "
                f"{len(personas)} personas (realism={realism_dict['overall_score']})."
            )
        )
        await product_store.upsert_memory(
            ProductMemoryRecord(
                memory_id=new_memory_id(),
                tenant_id=tenant_id,
                initiative_id=req.initiative_id,
                scope="product",
                category="customer_insight",
                content=str(summary_fact)[:500],
                provenance=(
                    f"Digital Twin Simulation {saved.session_id} (pending human calibration)"
                ),
                status="pending_review",
                confidence=max(0.0, min(1.0, overall_realism / 100.0)),
                created_by="digital-twin-lab",
            )
        )
    return saved


async def _enrich_interview_with_live_llm(
    live_assist: Any | None,
    title: str,
    transcript_text: str,
    structured: dict[str, Any],
    ctx: TenantContext,
) -> dict[str, Any]:
    """Enrich interview synthesis with governed live LLM opportunity distillation."""
    if live_assist is None or not live_assist.is_live_available():
        return structured
    parsed, meta = await live_assist.complete_json(
        system_prompt=(
            "You are a Product Discovery Researcher. Summarize a customer interview "
            "and return JSON with keys: summary (string) and opportunities (list of strings)."
        ),
        user_prompt=f"Interview Title: {title}\nTranscript:\n{transcript_text[:4000]}",
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        task_type="discovery_interview_synthesis",
    )
    if parsed and meta:
        structured["llm_summary"] = str(parsed.get("summary", "")).strip()
        raw_opps = parsed.get("opportunities")
        if isinstance(raw_opps, list):
            structured["llm_opportunities"] = [str(o) for o in raw_opps[:5]]
        structured["llm_meta"] = meta
    return structured


def _register_discovery_routes(
    router: APIRouter,
    *,
    product_store: Any,
    live_assist: Any | None,
    require_fn: Any,
) -> None:
    @router.post("/discovery/interviews/synthesize", status_code=201)
    async def synthesize_interview(
        body: SynthesizeInterviewRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Run PII-redacted interview synthesis and optionally expand the Initiative OST."""
        ctx = await require_fn(request, response, "runs:write")
        from product_value_system.discovery.interview_synthesis import InterviewSynthesizer

        synthesizer = InterviewSynthesizer()
        insights = await synthesizer.synthesize(
            body.transcript_text, interview_id=new_artifact_id()
        )
        structured: dict[str, Any] = {
            "interview_id": insights.interview_id,
            "pain_points": [
                {
                    "description": pp.description,
                    "severity": (
                        pp.severity.value if hasattr(pp.severity, "value") else str(pp.severity)
                    ),
                    "quote": getattr(pp, "quote", ""),
                }
                for pp in insights.pain_points
            ],
            "jobs_to_be_done": [
                {
                    "situation": getattr(jtbd, "situation", ""),
                    "motivation": getattr(jtbd, "motivation", ""),
                    "outcome": getattr(jtbd, "expected_outcome", str(jtbd)),
                }
                for jtbd in insights.jobs_to_be_done
            ],
            "quotes": [
                {"text": q.text, "speaker": getattr(q, "speaker", "Participant")}
                for q in insights.quotes
            ],
            "pii_redacted": True,
        }
        structured = await _enrich_interview_with_live_llm(
            live_assist, body.title, body.transcript_text, structured, ctx
        )
        artifact = await product_store.save_discovery_artifact(
            DiscoveryArtifactRecord(
                artifact_id=new_artifact_id(),
                tenant_id=ctx.tenant_id,
                initiative_id=body.initiative_id,
                kind="interview",
                title=body.title.strip(),
                raw_text=body.transcript_text[:2000],
                structured=structured,
                created_by=ctx.user_id,
            )
        )

        ost_updated = False
        if body.append_to_ost and body.initiative_id:
            init = await product_store.get_initiative(body.initiative_id, tenant_id=ctx.tenant_id)
            if init is not None:
                nodes = list(init.ost.get("nodes") or [])
                edges = list(init.ost.get("edges") or [])
                root_id = nodes[0]["id"] if nodes else "outcome-root"
                for idx, pp in enumerate(structured["pain_points"][:4], start=1):
                    nid = f"opp-{artifact.artifact_id[-6:]}-{idx}"
                    nodes.append(
                        {
                            "id": nid,
                            "kind": "opportunity",
                            "label": str(pp["description"])[:120],
                            "severity": pp["severity"],
                            "evidence_count": 1,
                        }
                    )
                    edges.append({"id": f"e-{root_id}-{nid}", "source": root_id, "target": nid})
                init.ost = {"nodes": nodes, "edges": edges}
                await product_store.upsert_initiative(init)
                ost_updated = True

        return {"artifact": artifact.to_dict(), "ost_updated": ost_updated}

    @router.post("/discovery/evidence/contradictions")
    async def detect_evidence_contradictions(
        body: EvidenceContradictionsRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Detect opposing or conflicting product claims across multi-source evidence."""
        await require_fn(request, response, "agents:read")
        neg_markers = (
            "not ",
            "never ",
            "no ",
            "don't",
            "cannot",
            "too expensive",
            "complex",
            "slow",
        )
        pos_markers = ("love", "easy", "fast", "willing to pay", "simple", "affordable", "great")
        contradictions: list[dict[str, Any]] = []
        claims = body.claims[:20]
        for i in range(len(claims)):
            for j in range(i + 1, len(claims)):
                t1 = str(claims[i].get("text", "")).lower()
                t2 = str(claims[j].get("text", "")).lower()
                if not t1 or not t2:
                    continue
                is_opposing = (
                    any(m in t1 for m in pos_markers) and any(m in t2 for m in neg_markers)
                ) or (any(m in t2 for m in pos_markers) and any(m in t1 for m in neg_markers))
                if is_opposing:
                    contradictions.append(
                        {
                            "claim_a": claims[i],
                            "claim_b": claims[j],
                            "severity": "high",
                            "reason": (
                                "Opposing customer sentiment detected across evidence sources"
                            ),
                        }
                    )
        return {"contradictions_count": len(contradictions), "contradictions": contradictions}

    @router.get("/discovery/artifacts")
    async def list_discovery_artifacts(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List persisted discovery interviews and evidence artifacts."""
        ctx = await require_fn(request, response, "agents:read")
        items = await product_store.list_discovery_artifacts(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        return {"count": len(items), "artifacts": [a.to_dict() for a in items]}


def _register_simulation_routes(
    router: APIRouter,
    *,
    product_store: SQLiteProductPlatformStore,
    require_fn: Any,
) -> None:
    @router.get("/simulations/personas")
    async def list_simulation_personas(
        request: Request,
        response: Response,
        search: str | None = Query(default=None),
        tech_savviness: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List validated Digital Twin personas from the 50-template library."""
        await require_fn(request, response, "agents:read")
        from product_value_system.simulation.persona_manager import PersonaManager

        pm = PersonaManager()
        filters = {"tech_savviness": tech_savviness} if tech_savviness else None
        personas = await pm.list_personas(filters=filters)
        if search:
            q = search.strip().lower()
            personas = [
                p
                for p in personas
                if q in p.name.lower()
                or q in p.background.lower()
                or q in str(p.demographics.get("occupation", "")).lower()
            ]
        return {
            "count": len(personas),
            "diversity": pm.compute_diversity_metrics(personas),
            "personas": [p.to_dict() for p in personas],
        }

    @router.get("/simulations/scenarios")
    async def list_simulation_scenarios(
        request: Request,
        response: Response,
        category: str | None = Query(default=None),
        complexity: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List declarative Digital Twin scenarios from the 50-scenario library."""
        await require_fn(request, response, "agents:read")
        from product_value_system.simulation.scenario_runner import ScenarioRunner

        scenarios = ScenarioRunner().list_scenarios(category=category, complexity=complexity)
        categories: dict[str, int] = {}
        for sc in scenarios:
            categories[sc.category] = categories.get(sc.category, 0) + 1
        return {
            "count": len(scenarios),
            "categories": categories,
            "scenarios": [sc.to_dict() for sc in scenarios],
        }

    @router.post("/simulations/run", status_code=201)
    async def run_simulation(
        body: RunSimulationRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Run a Digital Twin Focus Group simulation, score realism, and persist."""
        ctx = await require_fn(request, response, "runs:write")
        saved = await _execute_simulation(
            req=body,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            product_store=product_store,
        )
        return saved.to_dict()

    @router.post("/simulations/stream")
    async def stream_simulation(
        body: RunSimulationRequest,
        request: Request,
        response: Response,
    ) -> StreamingResponse:
        """Stream Digital Twin Focus Group turns and realism evaluation over SSE."""
        ctx = await require_fn(request, response, "runs:write")

        async def _sse() -> AsyncIterator[str]:
            saved = await _execute_simulation(
                req=body,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                product_store=product_store,
            )
            started_json = json.dumps(
                {
                    "session_id": saved.session_id,
                    "scenario_name": saved.scenario_name,
                    "persona_ids": saved.persona_ids,
                }
            )
            yield f"event: twin.started\ndata: {started_json}\n\n"
            for idx, turn in enumerate(saved.transcript, start=1):
                turn_json = json.dumps({"turn": idx, **turn}, default=str)
                yield f"event: twin.turn\ndata: {turn_json}\n\n"
            done_json = json.dumps(saved.to_dict(), default=str)
            yield f"event: twin.completed\ndata: {done_json}\n\n"

        return StreamingResponse(
            _sse(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.get("/simulations")
    async def list_simulations(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List persisted Digital Twin simulation sessions."""
        ctx = await require_fn(request, response, "agents:read")
        items = await product_store.list_simulations(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        return {"count": len(items), "simulations": [s.to_dict() for s in items]}


def _register_experiment_routes(
    router: APIRouter,
    *,
    product_store: SQLiteProductPlatformStore,
    require_fn: Any,
) -> None:
    @router.post("/experiments/power-analysis")
    async def compute_experiment_power(
        body: PowerAnalysisRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Compute interactive A/B sample size, runtime, and MDE sensitivity curve."""
        await require_fn(request, response, "agents:read")
        return _compute_power_payload(body)

    @router.post("/experiments", status_code=201)
    async def create_experiment(
        body: CreateExperimentRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Persist an A/B experiment design with computed power sizing and guardrails."""
        ctx = await require_fn(request, response, "runs:write")
        power_payload = _compute_power_payload(
            PowerAnalysisRequest(
                baseline_rate=body.baseline_rate,
                mde_relative=body.mde_relative,
                alpha=body.alpha,
                power=body.power,
                daily_traffic=body.daily_traffic,
            )
        )
        rec = ProductExperimentRecord(
            experiment_id=new_experiment_id(),
            tenant_id=ctx.tenant_id,
            initiative_id=body.initiative_id,
            name=body.name.strip(),
            hypothesis=body.hypothesis.strip(),
            design={
                "baseline_rate": body.baseline_rate,
                "mde_relative": body.mde_relative,
                "alpha": body.alpha,
                "power": body.power,
                "daily_traffic": body.daily_traffic,
                "guardrails": list(body.guardrails),
            },
            power_result=power_payload,
            status="designed",
            created_by=ctx.user_id,
        )
        saved = await product_store.save_experiment(rec)
        return saved.to_dict()

    @router.get("/experiments")
    async def list_experiments(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List saved A/B experiment designs for the authenticated tenant."""
        ctx = await require_fn(request, response, "agents:read")
        items = await product_store.list_experiments(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        return {"count": len(items), "experiments": [e.to_dict() for e in items]}


def create_discovery_lab_router(
    *,
    product_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    live_assist: Any | None = None,
) -> APIRouter:
    """Create authenticated Discovery, Digital Twin Lab & Experiment Designer router."""
    limiter = rate_limiter or DistributedRateLimiter()
    router = APIRouter(prefix="/api/v1", tags=["discovery-lab"])

    async def _require(request: Request, response: Response, permission: str) -> TenantContext:
        ctx = authenticator.authenticate(request)
        allowed, retry_after = await limiter.check_and_record(f"{ctx.tenant_id}:{ctx.user_id}")
        response.headers["X-RateLimit-Limit"] = str(limiter.max_requests)
        if not allowed:
            response.headers["Retry-After"] = str(retry_after)
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        if not ctx.has_permission(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission '{permission}'")
        return ctx

    _register_discovery_routes(
        router, product_store=product_store, live_assist=live_assist, require_fn=_require
    )
    _register_simulation_routes(router, product_store=product_store, require_fn=_require)
    _register_experiment_routes(router, product_store=product_store, require_fn=_require)
    return router


__all__ = [
    "CreateExperimentRequest",
    "EvidenceContradictionsRequest",
    "PowerAnalysisRequest",
    "RunSimulationRequest",
    "SynthesizeInterviewRequest",
    "create_discovery_lab_router",
]
