"""Wave 25 EverydayBench Control Plane Router — Open-Outcome Evals & Blind Calibration.

Mounted under ``/api/v1/calibration`` and ``/api/v1/evals/open-outcome``:
- ``GET  /api/v1/calibration/sessions``: list blind human calibration sessions (AI verdicts locked)
- ``POST /api/v1/calibration/sessions``: create a custom grounding or rubric calibration session
- ``GET  /api/v1/calibration/sessions/{session_id}``: get one blind-projected session
- ``POST /api/v1/calibration/sessions/{session_id}/annotate``: submit human annotation & unlock AI
- ``GET  /api/v1/calibration/metrics``: Weighted Kappa, Seeded-Fault, 11-Class Failure Breakdown,
  Cost-Completion Pareto Frontier & Loop 5 HITL rule proposals
- ``GET  /api/v1/evals/open-outcome/tasks``: list Regulated PDLC / FinServ benchmark specs
- ``POST /api/v1/evals/open-outcome/run``: run 3-route Open-Outcome eval + 11-class trace audit
- ``GET  /api/v1/evals/open-outcome/runs``: list tenant-scoped Open-Outcome evaluation runs
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.evaluation.failure_mode_auditor import (
    DeductionAuditRecord,
    FailureModeTraceAuditor,
    FailureModeType,
    TraceRecord,
    compile_retrospective_rule_proposals,
)
from product_value_system.evaluation.judge_calibration import (
    compute_linearly_weighted_kappa,
    run_seeded_fault_validation,
)
from product_value_system.evaluation.open_outcome_evaluator import (
    OpenOutcomeEvaluator,
    OpenOutcomeSpec,
    build_regulated_pdlc_benchmark_pack,
)
from product_value_system.persistence.calibration_store import CalibrationStore
from product_value_system.routing.pareto_frontier import (
    CostCompletionFrontierTracker,
    RunTelemetrySample,
)
from product_value_system.security.misinformation.fact_checker import SourceDocument


class BlindAnnotationRequest(BaseModel):
    """Human reviewer submission for one blind grounding or rubric calibration item."""

    item_id: str = Field(min_length=1, max_length=128)
    human_rating: int = Field(ge=0, le=5)
    confidence: str = Field(default="high", pattern="^(low|medium|high)$")
    rationale: str = Field(default="", max_length=1000)


class CreateCalibrationSessionRequest(BaseModel):
    """Payload to create a new blind grounding or component-rubric calibration session."""

    title: str = Field(min_length=3, max_length=200)
    mode: Literal["grounding", "rubric"] = "grounding"
    items: list[dict[str, Any]] = Field(min_length=1)


class SourceDocPayload(BaseModel):
    """Retrieved source document passed to Route 2 claim-grounding verification."""

    url: str = Field(min_length=3, max_length=1000)
    content: str = Field(default="")
    title: str = Field(default="", max_length=200)
    accessible: bool = True


class OpenOutcomeRunRequest(BaseModel):
    """Payload to execute a 3-route Open-Outcome evaluation + 11-class trace audit."""

    task_id: str = Field(min_length=2, max_length=128)
    submission: dict[str, Any]
    sources: list[SourceDocPayload] = Field(default_factory=list)
    trace: dict[str, Any] | None = None
    delivered_files: dict[str, str] = Field(default_factory=dict)
    harness: str = Field(default="pvs-harness", max_length=64)
    model: str = Field(default="claude-sonnet-4", max_length=128)
    effort: str = Field(default="high", max_length=32)
    api_equivalent_cost_usd: float = Field(default=0.18, ge=0.0)
    runtime_seconds: float = Field(default=12.0, ge=0.0)


def _baseline_pareto_samples() -> list[RunTelemetrySample]:
    """Reference Cost-Completion baseline samples spanning model x harness x effort."""
    return [
        RunTelemetrySample("claude-code", "claude-opus-4", "high", "build", True, 0.91, 1.45, 240),
        RunTelemetrySample(
            "claude-code", "claude-opus-4", "high", "compare", True, 0.88, 1.38, 210
        ),
        RunTelemetrySample(
            "claude-code", "claude-sonnet-4", "high", "build", True, 0.89, 0.42, 130
        ),
        RunTelemetrySample(
            "claude-code", "claude-sonnet-4", "high", "analysis", False, 0.81, 0.39, 125
        ),
        RunTelemetrySample("codex", "gpt-5-mini", "high", "lookup", True, 0.87, 0.11, 72),
        RunTelemetrySample("codex", "gpt-5-mini", "high", "compare", False, 0.72, 0.10, 68),
        RunTelemetrySample("codex", "gpt-5-reasoning", "high", "analysis", True, 0.88, 0.78, 185),
        RunTelemetrySample("codex", "gpt-5-reasoning", "xhigh", "analysis", False, 0.82, 0.96, 260),
        RunTelemetrySample(
            "pvs-local", "claude-haiku-4", "high", "plan", False, 0.68, 0.08, 54, False
        ),
    ]


def _compute_session_kappa(session: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compute linearly weighted Cohen's kappa once a blind session is unlocked."""
    if not session.get("judge_unlocked"):
        return None
    mode = str(session.get("mode", "grounding"))
    lo, hi = (0, 2) if mode == "grounding" else (1, 5)
    y_human: list[int] = []
    y_ai: list[int] = []
    for item in session.get("items", []):
        ann = item.get("human_annotation")
        ai_val = item.get("ai_rating")
        if ann is not None and ai_val is not None:
            y_human.append(int(ann["human_rating"]))
            y_ai.append(int(ai_val))
    if not y_human:
        return None
    kappa = compute_linearly_weighted_kappa(y_human, y_ai, min_rating=lo, max_rating=hi)
    exact = sum(1 for h, a in zip(y_human, y_ai, strict=True) if h == a) / len(y_human)
    return {
        "n": len(y_human),
        "weighted_cohen_kappa": round(kappa, 4),
        "exact_agreement": round(exact, 4),
    }


def _reconstruct_deductions(rows: list[dict[str, Any]]) -> list[DeductionAuditRecord]:
    out: list[DeductionAuditRecord] = []
    for row in rows:
        try:
            ft = FailureModeType(str(row.get("failure_type", "other")))
        except ValueError:
            ft = FailureModeType.OTHER
        cat = str(row.get("category", "delivery"))
        if cat not in {"intent_recognition", "research", "delivery"}:
            cat = "delivery"
        out.append(
            DeductionAuditRecord(
                task_id=str(row.get("task_id", "")),
                component_id=str(row.get("component_id", "")),
                score=int(row.get("score", 3)),
                category=cat,  # type: ignore[arg-type]
                failure_type=ft,
                missing_point=str(row.get("missing_point", "")),
                trace_verdict=row.get("trace_verdict"),
                second_reading_applied=bool(row.get("second_reading_applied", False)),
                evidence=str(row.get("evidence", "")),
            )
        )
    return out


def create_calibration_router(
    *,
    calibration_store: CalibrationStore,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
) -> APIRouter:
    """Create the Wave 25 EverydayBench Open-Outcome Eval & Blind Calibration router."""
    router = APIRouter(tags=["EverydayBench Calibration & Evals"])
    evaluator = OpenOutcomeEvaluator()
    auditor = FailureModeTraceAuditor()
    task_catalog: dict[str, OpenOutcomeSpec] = {
        spec.task_id: spec for spec in build_regulated_pdlc_benchmark_pack()
    }

    async def _auth(request: Request, permission: str = "runs:read") -> TenantContext:
        ctx = authenticator.authenticate(request)
        if not ctx.has_permission(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission}")
        allowed, _ = await rate_limiter.check_and_record(f"{ctx.tenant_id}:{ctx.user_id}")
        if not allowed:
            raise HTTPException(status_code=429, detail="Tenant rate limit exceeded")
        return ctx

    @router.get("/api/v1/calibration/sessions")
    async def list_calibration_sessions(request: Request) -> dict[str, Any]:
        """List blind human calibration sessions (AI verdicts locked until all items reviewed)."""
        ctx = await _auth(request, "runs:read")
        sessions = await calibration_store.list_sessions_blind(ctx.tenant_id)
        for sess in sessions:
            sess["agreement"] = _compute_session_kappa(sess)
        return {"tenant_id": ctx.tenant_id, "count": len(sessions), "sessions": sessions}

    @router.post("/api/v1/calibration/sessions")
    async def create_calibration_session(
        payload: CreateCalibrationSessionRequest,
        request: Request,
    ) -> dict[str, Any]:
        """Create a new tenant-scoped blind calibration session."""
        ctx = await _auth(request, "runs:write")
        created = await calibration_store.create_session(
            ctx.tenant_id,
            {
                "title": payload.title,
                "mode": payload.mode,
                "items": payload.items,
            },
        )
        blind = await calibration_store.get_session_blind(ctx.tenant_id, created["session_id"])
        assert blind is not None
        blind["agreement"] = _compute_session_kappa(blind)
        return blind

    @router.get("/api/v1/calibration/sessions/{session_id}")
    async def get_calibration_session(session_id: str, request: Request) -> dict[str, Any]:
        """Fetch a single calibration session with blind AI-verdict locking enforced."""
        ctx = await _auth(request, "runs:read")
        sess = await calibration_store.get_session_blind(ctx.tenant_id, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
        sess["agreement"] = _compute_session_kappa(sess)
        return sess

    @router.post("/api/v1/calibration/sessions/{session_id}/annotate")
    async def submit_calibration_annotation(
        session_id: str,
        payload: BlindAnnotationRequest,
        request: Request,
    ) -> dict[str, Any]:
        """Submit a blind human annotation; unlocks AI judge verdicts when session completes."""
        ctx = await _auth(request, "runs:write")
        try:
            updated = await calibration_store.submit_blind_annotation(
                ctx.tenant_id,
                session_id=session_id,
                item_id=payload.item_id,
                reviewer_id=ctx.user_id,
                human_rating=payload.human_rating,
                confidence=payload.confidence,
                rationale=payload.rationale,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        updated["agreement"] = _compute_session_kappa(updated)
        return updated

    @router.get("/api/v1/calibration/metrics")
    async def get_measurement_science_metrics(request: Request) -> dict[str, Any]:
        """Return Weighted Kappa, Seeded-Fault, 11-Class breakdown, and Pareto frontier."""
        ctx = await _auth(request, "runs:read")
        sessions = await calibration_store.list_sessions_blind(ctx.tenant_id)
        eval_runs = await calibration_store.list_eval_runs(ctx.tenant_id, limit=100)
        ded_rows = await calibration_store.list_deductions(ctx.tenant_id, limit=300)

        grounding_h: list[int] = []
        grounding_a: list[int] = []
        rubric_h: list[int] = []
        rubric_a: list[int] = []
        for sess in sessions:
            if not sess.get("judge_unlocked"):
                continue
            for it in sess.get("items", []):
                ann = it.get("human_annotation")
                ai_val = it.get("ai_rating")
                if ann is None or ai_val is None:
                    continue
                if sess.get("mode") == "grounding":
                    grounding_h.append(int(ann["human_rating"]))
                    grounding_a.append(int(ai_val))
                else:
                    rubric_h.append(int(ann["human_rating"]))
                    rubric_a.append(int(ai_val))

        grounding_kappa = (
            round(
                compute_linearly_weighted_kappa(
                    grounding_h, grounding_a, min_rating=0, max_rating=2
                ),
                4,
            )
            if grounding_h
            else None
        )
        rubric_kappa = (
            round(
                compute_linearly_weighted_kappa(rubric_h, rubric_a, min_rating=1, max_rating=5),
                4,
            )
            if rubric_h
            else None
        )

        seeded = run_seeded_fault_validation().to_dict()
        reconstructed = _reconstruct_deductions(ded_rows)
        total_comps = sum(len(r.get("component_scores", [])) for r in eval_runs) or max(
            1, len(reconstructed)
        )
        failure_summary = FailureModeTraceAuditor.summarize_deductions_per_100(
            reconstructed, total_components=total_comps
        )
        loop5_proposals = compile_retrospective_rule_proposals(
            reconstructed, tenant_id=ctx.tenant_id, min_occurrences=1
        )

        tracker = CostCompletionFrontierTracker(_baseline_pareto_samples())
        for run in eval_runs:
            meta = run.get("telemetry") or {}
            tracker.record(
                RunTelemetrySample(
                    harness=str(meta.get("harness", "pvs-harness")),
                    model=str(meta.get("model", "claude-sonnet-4")),
                    effort=str(meta.get("effort", "high")),
                    task_category=str(run.get("task_category", "build")),
                    strict_passed=bool(run.get("passed", False)),
                    overall_score=float(run.get("overall_score", 0.0)),
                    api_equivalent_cost_usd=float(meta.get("api_equivalent_cost_usd", 0.15)),
                    runtime_seconds=float(meta.get("runtime_seconds", 15.0)),
                    format_valid=bool(run.get("format_valid", True)),
                )
            )

        return {
            "tenant_id": ctx.tenant_id,
            "human_calibration": {
                "grounding_weighted_kappa": grounding_kappa,
                "grounding_samples": len(grounding_h),
                "rubric_weighted_kappa": rubric_kappa,
                "rubric_samples": len(rubric_h),
            },
            "seeded_fault_validation": seeded,
            "failure_mode_breakdown": failure_summary,
            "cost_completion_frontier": tracker.export_dashboard(),
            "loop5_rule_proposals": loop5_proposals,
        }

    @router.get("/api/v1/evals/open-outcome/tasks")
    async def list_open_outcome_tasks(request: Request) -> dict[str, Any]:
        """List curated Regulated PDLC & Financial-Services Open-Outcome task specs."""
        ctx = await _auth(request, "runs:read")
        tasks = [spec.to_dict() for spec in task_catalog.values()]
        return {"tenant_id": ctx.tenant_id, "count": len(tasks), "tasks": tasks}

    @router.post("/api/v1/evals/open-outcome/run")
    async def run_open_outcome_evaluation(
        payload: OpenOutcomeRunRequest,
        request: Request,
    ) -> dict[str, Any]:
        """Execute 3-route Open-Outcome evaluation and 11-class trace failure audit."""
        ctx = await _auth(request, "runs:write")
        spec = task_catalog.get(payload.task_id)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"Unknown task_id: {payload.task_id}")

        sources_map = {
            s.url: SourceDocument(
                url=s.url, content=s.content, title=s.title, accessible=s.accessible
            )
            for s in payload.sources
        }
        eval_res = await evaluator.evaluate(spec, payload.submission, sources_by_url=sources_map)
        trace_rec = TraceRecord.from_trajectory_dict(payload.trace, payload.delivered_files)
        audits = auditor.audit_evaluation(eval_res, spec=spec, trace=trace_rec)

        eval_dict = eval_res.to_dict()
        eval_dict["telemetry"] = {
            "harness": payload.harness,
            "model": payload.model,
            "effort": payload.effort,
            "api_equivalent_cost_usd": payload.api_equivalent_cost_usd,
            "runtime_seconds": payload.runtime_seconds,
        }
        saved_eval = await calibration_store.save_eval_run(ctx.tenant_id, eval_dict)
        saved_deds = await calibration_store.save_deductions(
            ctx.tenant_id,
            saved_eval["eval_id"],
            [a.to_dict() for a in audits],
        )
        proposals = compile_retrospective_rule_proposals(
            audits, tenant_id=ctx.tenant_id, min_occurrences=1
        )
        return {
            "evaluation": saved_eval,
            "failure_audits": saved_deds,
            "loop5_proposals": proposals,
        }

    @router.get("/api/v1/evals/open-outcome/runs")
    async def list_open_outcome_runs(request: Request, limit: int = 50) -> dict[str, Any]:
        """List recent tenant-scoped Open-Outcome evaluation runs."""
        ctx = await _auth(request, "runs:read")
        runs = await calibration_store.list_eval_runs(ctx.tenant_id, limit=min(200, max(1, limit)))
        return {"tenant_id": ctx.tenant_id, "count": len(runs), "runs": runs}

    return router


__all__ = ["create_calibration_router"]
