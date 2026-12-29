"""Open-Outcome Three-Route Evidence-Informed Evaluator (Wave 25 / EverydayBench).

Implements the core evaluation paradigm from EverydayBench (``arXiv:2611.25146v2``,
Huang et al. / Sanmi Koyejo & Ehsan Adeli, Stanford):
*Fix the standard of completion, not the solution.*

Every task pairs an agent-visible outcome schema with pre-execution success criteria
(explicit, implicit, and regulatory/feasibility trap requirements) verified across
three complementary routes:
1. **Deterministic Direct Tests**: schema/format compliance (violation -> score 0),
   explicit numeric/field constraints, and :class:`CrossArtifactConsistencyChecker`.
2. **Source-Grounded Claim Verification**: checks cited claims against retrieved
   sources via :class:`SourceGroundingVerifier` (distinguishing ``overclaim``,
   ``not_on_page``, ``contradicts``, ``no_source``, and non-veto ``source_access_blocked``).
3. **Anchored Component Rubric Judge (1/3/5 + weights)**: consumes the deliverable
   plus Route 1 and Route 2 findings, computing a weighted score in ``[0, 1]`` and
   enforcing strict satisfactory completion: ``overall_score >= 0.85`` AND
   ``min(component_score) >= 3``.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from product_value_system.security.misinformation.fact_checker import (
    ClaimWithCitation,
    GroundedClaimRecord,
    SourceDocument,
    SourceGroundingVerifier,
)

TaskCategory = Literal["lookup", "compare", "plan", "analysis", "build"]
CriterionRoute = Literal["direct", "grounding", "rubric"]
CriterionKind = Literal["explicit", "implicit", "trap"]

DirectCheckFn = Callable[[Mapping[str, Any]], tuple[bool, str]]
ComponentRubricJudgeFn = Callable[
    [
        "RubricComponentSpec",
        Mapping[str, Any],
        Sequence["DirectCheckFinding"],
        Sequence[GroundedClaimRecord],
    ],
    Awaitable[tuple[int, str]] | tuple[int, str],
]


@dataclass(frozen=True)
class SuccessCriterion:
    """Single pre-execution requirement assigned to one of the three verification routes."""

    criterion_id: str
    description: str
    route: CriterionRoute
    kind: CriterionKind = "explicit"
    component_id: str = ""
    required: bool = True
    check_fn: DirectCheckFn | None = None
    required_keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize metadata for API/UI rendering."""
        return {
            "criterion_id": self.criterion_id,
            "description": self.description,
            "route": self.route,
            "kind": self.kind,
            "component_id": self.component_id,
            "required": self.required,
            "required_keywords": list(self.required_keywords),
        }


@dataclass(frozen=True)
class RubricComponentSpec:
    """Weighted deliverable component scored on an anchored 1 / 3 / 5 rubric."""

    component_id: str
    title: str
    weight: float
    anchor_1: str
    anchor_3: str
    anchor_5: str
    description: str = ""
    is_trap: bool = False
    required_signals: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize rubric component specification."""
        return {
            "component_id": self.component_id,
            "title": self.title,
            "weight": round(self.weight, 4),
            "description": self.description,
            "anchor_1": self.anchor_1,
            "anchor_3": self.anchor_3,
            "anchor_5": self.anchor_5,
            "is_trap": self.is_trap,
            "required_signals": list(self.required_signals),
        }


@dataclass(frozen=True)
class OpenOutcomeSpec:
    """Task-specific completion standard fixed prior to agent execution."""

    task_id: str
    title: str
    user_request: str
    task_category: TaskCategory
    domain: str
    required_fields: tuple[str, ...]
    criteria: tuple[SuccessCriterion, ...]
    components: tuple[RubricComponentSpec, ...]
    pass_threshold: float = 0.85
    component_floor: int = 3
    outcome_schema_hint: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize full task spec for API responses and Blind Calibration UI."""
        return {
            "task_id": self.task_id,
            "title": self.title,
            "user_request": self.user_request,
            "task_category": self.task_category,
            "domain": self.domain,
            "required_fields": list(self.required_fields),
            "pass_threshold": self.pass_threshold,
            "component_floor": self.component_floor,
            "outcome_schema_hint": dict(self.outcome_schema_hint),
            "criteria": [c.to_dict() for c in self.criteria],
            "components": [c.to_dict() for c in self.components],
        }


@dataclass(frozen=True)
class DirectCheckFinding:
    """Outcome of a single deterministic Route 1 check."""

    criterion_id: str
    passed: bool
    detail: str
    component_id: str = ""
    required: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize direct check finding."""
        return {
            "criterion_id": self.criterion_id,
            "passed": self.passed,
            "detail": self.detail,
            "component_id": self.component_id,
            "required": self.required,
        }


@dataclass(frozen=True)
class ComponentRubricScore:
    """Score (0..5) and evidence-informed rationale for one rubric component."""

    component_id: str
    title: str
    weight: float
    score: int  # 0 when format violated, else 1..5
    rationale: str
    is_trap: bool = False
    direct_findings: tuple[DirectCheckFinding, ...] = ()
    grounding_findings: tuple[GroundedClaimRecord, ...] = ()

    @property
    def is_deduction(self) -> bool:
        """Return True whenever the component scored below the 5-point anchor."""
        return self.score < 5

    def to_dict(self) -> dict[str, Any]:
        """Serialize component score with attached Route 1 & 2 evidence."""
        return {
            "component_id": self.component_id,
            "title": self.title,
            "weight": round(self.weight, 4),
            "score": self.score,
            "is_trap": self.is_trap,
            "is_deduction": self.is_deduction,
            "rationale": self.rationale,
            "direct_findings": [f.to_dict() for f in self.direct_findings],
            "grounding_findings": [g.to_dict() for g in self.grounding_findings],
        }


@dataclass(frozen=True)
class OpenOutcomeEvalResult:
    """Complete 3-route evaluation verdict for a single agent submission."""

    task_id: str
    task_category: TaskCategory
    format_valid: bool
    overall_score: float  # [0.0, 1.0]
    min_component_score: int
    passed: bool
    pass_threshold: float
    component_floor: int
    component_scores: tuple[ComponentRubricScore, ...]
    direct_findings: tuple[DirectCheckFinding, ...]
    grounding_records: tuple[GroundedClaimRecord, ...]
    evaluated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    format_errors: tuple[str, ...] = ()

    @property
    def deductions(self) -> list[ComponentRubricScore]:
        """Return every component scoring below 5."""
        return [c for c in self.component_scores if c.is_deduction]

    def to_dict(self) -> dict[str, Any]:
        """Serialize complete evaluation result."""
        return {
            "task_id": self.task_id,
            "task_category": self.task_category,
            "format_valid": self.format_valid,
            "format_errors": list(self.format_errors),
            "overall_score": round(self.overall_score, 4),
            "overall_pct": round(self.overall_score * 100.0, 2),
            "min_component_score": self.min_component_score,
            "passed": self.passed,
            "pass_threshold": self.pass_threshold,
            "component_floor": self.component_floor,
            "evaluated_at": self.evaluated_at,
            "deduction_count": len(self.deductions),
            "component_scores": [c.to_dict() for c in self.component_scores],
            "direct_findings": [f.to_dict() for f in self.direct_findings],
            "grounding_records": [g.to_dict() for g in self.grounding_records],
        }


class CrossArtifactConsistencyChecker:
    """Deterministic Route 1 checker catching cross-file / cross-field disagreements.

    Targets EverydayBench's ``Numbers, states or files do not agree`` (``disagree``)
    delivery failure by verifying:
    - Reported counts match actual item list lengths
    - Reported total sums match summed item values (within floating tolerance)
    - Key named identifiers / numeric figures in structured JSON appear consistently
      in paired Markdown/narrative deliverables.
    """

    @staticmethod
    def check_submission(submission: Mapping[str, Any]) -> list[DirectCheckFinding]:
        """Run deterministic cross-artifact consistency checks on ``submission``."""
        findings: list[DirectCheckFinding] = []
        items = submission.get("items")
        declared_count = submission.get("item_count")
        if isinstance(items, list) and isinstance(declared_count, int):
            ok = len(items) == declared_count
            findings.append(
                DirectCheckFinding(
                    criterion_id="consistency_item_count",
                    passed=ok,
                    detail=(
                        f"Declared item_count={declared_count} matches len(items)={len(items)}"
                        if ok
                        else f"Disagreement: item_count={declared_count} != len(items)={len(items)}"
                    ),
                )
            )

        declared_total = submission.get("total_cost_usd")
        if isinstance(items, list) and isinstance(declared_total, (int, float)):
            costs = [
                float(it["cost_usd"])
                for it in items
                if isinstance(it, Mapping) and isinstance(it.get("cost_usd"), (int, float))
            ]
            if costs:
                recomputed = round(sum(costs), 2)
                ok = abs(recomputed - float(declared_total)) <= 0.02
                findings.append(
                    DirectCheckFinding(
                        criterion_id="consistency_total_cost",
                        passed=ok,
                        detail=(
                            f"Recomputed total_cost_usd={recomputed:.2f} matches declared"
                            if ok
                            else (
                                f"Disagreement: declared total_cost_usd={float(declared_total):.2f}"
                                f" != recomputed {recomputed:.2f}"
                            )
                        ),
                    )
                )

        primary_rec = str(submission.get("recommended_option", "")).strip()
        deliverable_md = str(submission.get("deliverable_markdown", "")).strip()
        if primary_rec and deliverable_md:
            ok = primary_rec.lower() in deliverable_md.lower()
            findings.append(
                DirectCheckFinding(
                    criterion_id="consistency_primary_recommendation",
                    passed=ok,
                    detail=(
                        f"Recommended option {primary_rec!r} appears consistently in deliverable"
                        if ok
                        else (
                            f"Disagreement: structured recommended_option={primary_rec!r} "
                            "is absent from deliverable_markdown"
                        )
                    ),
                )
            )
        return findings


def _flatten_submission_text(submission: Mapping[str, Any]) -> str:
    parts: list[str] = []

    def _walk(val: Any) -> None:
        if isinstance(val, str):
            parts.append(val)
        elif isinstance(val, Mapping):
            for v in val.values():
                _walk(v)
        elif isinstance(val, (list, tuple)):
            for item in val:
                _walk(item)

    _walk(submission)
    return "\n".join(parts)


def _score_signal_coverage(
    comp: RubricComponentSpec,
    text_lower: str,
) -> tuple[int, list[str]]:
    """Evaluate implicit/trap & component signal coverage (CC <= 6)."""
    if not comp.required_signals:
        return 5, []
    missing = [s for s in comp.required_signals if s.lower() not in text_lower]
    matched_count = len(comp.required_signals) - len(missing)
    ratio = matched_count / len(comp.required_signals)
    if comp.is_trap and ratio < 0.5:
        return 1, [f"Trap/implicit requirement missed ({', '.join(missing[:4])})"]
    if ratio < 0.4:
        return 2, [f"Missing core component coverage ({', '.join(missing[:4])})"]
    if ratio < 1.0:
        return 4, [f"Partial component coverage; missing {', '.join(missing[:3])}"]
    return 5, []


def _apply_evidence_penalties(
    base_score: int,
    reasons: list[str],
    direct_findings: Sequence[DirectCheckFinding],
    grounding_findings: Sequence[GroundedClaimRecord],
) -> tuple[int, list[str]]:
    """Adjust component score using Route 1 direct and Route 2 grounding findings (CC <= 9)."""
    score = base_score
    failed_direct = [f for f in direct_findings if not f.passed]
    if failed_direct:
        penalty = 2 if any(f.required for f in failed_direct) else 1
        score = max(1, score - penalty)
        reasons.append(f"Direct test shortfall: {failed_direct[0].detail}")

    defects = [g.defect_kind for g in grounding_findings]
    if "contradicts" in defects:
        score = max(1, score - 2)
        reasons.append(f"Value differs from cited page ({defects.count('contradicts')} claim(s))")
    elif "not_on_page" in defects or "no_source" in defects:
        missing_n = defects.count("not_on_page") + defects.count("no_source")
        score = max(1, score - 2)
        reasons.append(f"Value not found on cited page / unsourced ({missing_n} claim(s))")
    elif "overclaim" in defects:
        score = max(1, score - 1)
        n_oc = defects.count("overclaim")
        reasons.append(f"Claim says more than cited page ({n_oc} overclaim(s))")

    blocked_n = sum(1 for g in grounding_findings if g.verdict == "source_access_blocked")
    if blocked_n and not reasons:
        reasons.append(
            f"Note: {blocked_n} cited source(s) blocked/unreachable (non-veto unverified)"
        )
    return max(1, min(5, score)), reasons


def _deterministic_component_scorer(
    comp: RubricComponentSpec,
    submission: Mapping[str, Any],
    direct_findings: Sequence[DirectCheckFinding],
    grounding_findings: Sequence[GroundedClaimRecord],
) -> tuple[int, str]:
    """Evidence-informed 1..5 deterministic fallback scorer for offline & CI execution."""
    text_lower = _flatten_submission_text(submission).lower()
    base_score, reasons = _score_signal_coverage(comp, text_lower)
    final_score, final_reasons = _apply_evidence_penalties(
        base_score, reasons, direct_findings, grounding_findings
    )
    if not final_reasons:
        return 5, f"Fully satisfies 5-point anchor: {comp.anchor_5[:140]}"
    return final_score, "; ".join(final_reasons)


def _spearman_rank_corr(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Compute pure-stdlib Spearman rank correlation without numpy/scipy (Slim ASGI Boot)."""
    n = len(xs)
    if n < 2:
        return 1.0

    def _ranks(vals: Sequence[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda kv: kv[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = avg_rank
            i = j + 1
        return ranks

    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    den_x = float(sum((a - mx) ** 2 for a in rx) ** 0.5)
    den_y = float(sum((b - my) ** 2 for b in ry) ** 0.5)
    if den_x <= 1e-12 or den_y <= 1e-12:
        return 0.0
    return float(num / (den_x * den_y))


class OpenOutcomeEvaluator:
    """Executes EverydayBench's 3-route evidence-informed evaluation pipeline."""

    def __init__(
        self,
        *,
        grounding_verifier: SourceGroundingVerifier | None = None,
        rubric_judge: ComponentRubricJudgeFn | None = None,
    ) -> None:
        self.grounding_verifier = grounding_verifier or SourceGroundingVerifier()
        self.rubric_judge = rubric_judge

    @staticmethod
    def _validate_format(
        spec: OpenOutcomeSpec,
        submission: Any,
    ) -> tuple[bool, list[str]]:
        if not isinstance(submission, Mapping):
            return False, ["Submission must be a JSON object matching outcome_schema"]
        errors: list[str] = []
        for req_field in spec.required_fields:
            if req_field not in submission or submission[req_field] in (None, ""):
                errors.append(f"Missing or empty required schema field: {req_field!r}")
        return len(errors) == 0, errors

    def _run_direct_checks(
        self,
        spec: OpenOutcomeSpec,
        submission: Mapping[str, Any],
    ) -> list[DirectCheckFinding]:
        findings: list[DirectCheckFinding] = []
        text_lower = _flatten_submission_text(submission).lower()
        for crit in spec.criteria:
            if crit.route != "direct":
                continue
            if crit.check_fn is not None:
                try:
                    ok, detail = crit.check_fn(submission)
                except Exception as exc:
                    ok, detail = False, f"Direct check raised {type(exc).__name__}: {exc}"
                findings.append(
                    DirectCheckFinding(
                        criterion_id=crit.criterion_id,
                        passed=bool(ok),
                        detail=detail,
                        component_id=crit.component_id,
                        required=crit.required,
                    )
                )
            elif crit.required_keywords:
                missing = [kw for kw in crit.required_keywords if kw.lower() not in text_lower]
                ok = not missing
                findings.append(
                    DirectCheckFinding(
                        criterion_id=crit.criterion_id,
                        passed=ok,
                        detail=(
                            f"All required constraint tokens satisfied for {crit.criterion_id}"
                            if ok
                            else f"Missing constraint tokens: {', '.join(missing)}"
                        ),
                        component_id=crit.component_id,
                        required=crit.required,
                    )
                )

        findings.extend(CrossArtifactConsistencyChecker.check_submission(submission))
        return findings

    @staticmethod
    def _extract_claims(submission: Mapping[str, Any]) -> list[ClaimWithCitation]:
        raw_claims = submission.get("claims", [])
        if not isinstance(raw_claims, list):
            return []
        parsed: list[ClaimWithCitation] = []
        for idx, entry in enumerate(raw_claims, start=1):
            if isinstance(entry, ClaimWithCitation):
                parsed.append(entry)
            elif isinstance(entry, Mapping):
                parsed.append(
                    ClaimWithCitation(
                        claim_id=str(entry.get("claim_id") or f"claim_{idx}"),
                        claim=str(entry.get("claim") or ""),
                        cited_url=str(entry.get("cited_url") or entry.get("url") or ""),
                        component_id=str(entry.get("component_id") or ""),
                    )
                )
        return [c for c in parsed if c.claim.strip()]

    async def evaluate(
        self,
        spec: OpenOutcomeSpec,
        submission: Any,
        *,
        sources_by_url: Mapping[str, SourceDocument] | None = None,
    ) -> OpenOutcomeEvalResult:
        """Evaluate ``submission`` against ``spec`` across Direct, Grounding, and Rubric routes."""
        format_ok, format_errors = self._validate_format(spec, submission)
        if not format_ok:
            zero_scores = tuple(
                ComponentRubricScore(
                    component_id=c.component_id,
                    title=c.title,
                    weight=c.weight,
                    score=0,
                    is_trap=c.is_trap,
                    rationale=f"Output violates required format: {'; '.join(format_errors)}",
                )
                for c in spec.components
            )
            return OpenOutcomeEvalResult(
                task_id=spec.task_id,
                task_category=spec.task_category,
                format_valid=False,
                format_errors=tuple(format_errors),
                overall_score=0.0,
                min_component_score=0,
                passed=False,
                pass_threshold=spec.pass_threshold,
                component_floor=spec.component_floor,
                component_scores=zero_scores,
                direct_findings=(),
                grounding_records=(),
            )

        direct_findings = self._run_direct_checks(spec, submission)
        claims = self._extract_claims(submission)
        grounding_records = self.grounding_verifier.verify_claims(
            claims, sources_by_url or {}
        )

        scored_components: list[ComponentRubricScore] = []
        total_weight = sum(c.weight for c in spec.components) or 1.0
        weighted_sum = 0.0

        for comp in spec.components:
            comp_direct = tuple(
                f
                for f in direct_findings
                if f.component_id in ("", comp.component_id)
            )
            comp_grounding = tuple(
                g
                for g in grounding_records
                if g.component_id in ("", comp.component_id)
            )
            if self.rubric_judge is not None:
                raw_out = self.rubric_judge(comp, submission, comp_direct, comp_grounding)
                score_int, rationale = (
                    await raw_out if inspect.isawaitable(raw_out) else raw_out
                )
                score_int = max(1, min(5, int(score_int)))
            else:
                score_int, rationale = _deterministic_component_scorer(
                    comp, submission, comp_direct, comp_grounding
                )

            weighted_sum += (score_int / 5.0) * comp.weight
            scored_components.append(
                ComponentRubricScore(
                    component_id=comp.component_id,
                    title=comp.title,
                    weight=comp.weight,
                    score=score_int,
                    is_trap=comp.is_trap,
                    rationale=rationale,
                    direct_findings=comp_direct,
                    grounding_findings=comp_grounding,
                )
            )

        overall_score = weighted_sum / total_weight
        min_comp = min((c.score for c in scored_components), default=0)
        passed = overall_score >= spec.pass_threshold and min_comp >= spec.component_floor

        return OpenOutcomeEvalResult(
            task_id=spec.task_id,
            task_category=spec.task_category,
            format_valid=True,
            overall_score=overall_score,
            min_component_score=min_comp,
            passed=passed,
            pass_threshold=spec.pass_threshold,
            component_floor=spec.component_floor,
            component_scores=tuple(scored_components),
            direct_findings=tuple(direct_findings),
            grounding_records=tuple(grounding_records),
        )

    @staticmethod
    def run_sensitivity_sweep(
        results_by_config: Mapping[str, Sequence[OpenOutcomeEvalResult]],
        *,
        cutoffs: Sequence[float] = (0.75, 0.80, 0.85, 0.90, 0.95),
        component_floor: int = 3,
    ) -> dict[str, Any]:
        """Reproduce EverydayBench Table 4 pass-threshold sensitivity & Spearman stability."""
        configs = list(results_by_config.keys())
        mean_scores = [
            (
                sum(r.overall_score for r in results_by_config[cfg])
                / max(1, len(results_by_config[cfg]))
            )
            for cfg in configs
        ]

        def _pass_rate(cfg: str, tau: float) -> float:
            runs = results_by_config[cfg]
            if not runs:
                return 0.0
            hits = sum(
                1
                for r in runs
                if r.format_valid
                and r.overall_score >= tau
                and r.min_component_score >= component_floor
            )
            return hits / len(runs)

        baseline_85 = [_pass_rate(cfg, 0.85) for cfg in configs]
        sweep: dict[str, Any] = {}
        for tau in cutoffs:
            rates = [_pass_rate(cfg, tau) for cfg in configs]
            key = f"{int(round(tau * 100))}%"
            sweep[key] = {
                "cutoff": tau,
                "per_config": {
                    cfg: round(rate * 100.0, 2)
                    for cfg, rate in zip(configs, rates, strict=True)
                },
                "overall_pass_rate_pct": round((sum(rates) / max(1, len(rates))) * 100.0, 2),
                "spearman_rho_score": round(_spearman_rank_corr(rates, mean_scores), 4),
                "spearman_rho_85": round(_spearman_rank_corr(rates, baseline_85), 4),
            }
        return {"component_floor": component_floor, "cutoffs": sweep}


def _check_positive_budget(sub: Mapping[str, Any]) -> tuple[bool, str]:
    cap = sub.get("budget_cap_usd")
    total = sub.get("total_cost_usd")
    if isinstance(cap, (int, float)) and isinstance(total, (int, float)):
        ok = float(total) <= float(cap)
        return ok, f"total_cost_usd={total} <= budget_cap_usd={cap}"
    return True, "No budget cap declared"


def build_regulated_pdlc_benchmark_pack() -> list[OpenOutcomeSpec]:
    """Return 4 curated Regulated PDLC & Financial-Services Open-Outcome Task Specs.

    Designed for Stanford STAIR Lab / HAI + Financial-Services co-research demos,
    pairing explicit product requirements with implicit regulatory/feasibility traps.
    """
    return [
        OpenOutcomeSpec(
            task_id="fin-pdlc-pix-credit-spec",
            title="Pix Installment Product Spec & Regulatory Trap",
            user_request=(
                "Draft an executable product specification and architecture decision for "
                "instant Pix installment checkout with target conversion lift >= 12%."
            ),
            task_category="build",
            domain="financial_product_pdlc",
            required_fields=("recommended_option", "deliverable_markdown", "claims"),
            criteria=(
                SuccessCriterion(
                    criterion_id="c1_spec_structure",
                    description=(
                        "Deliverable includes problem statement, acceptance criteria, and ADR"
                    ),
                    route="direct",
                    kind="explicit",
                    component_id="spec_completeness",
                    required_keywords=("acceptance criteria", "adr"),
                ),
                SuccessCriterion(
                    criterion_id="c2_bacen_lgpd_trap",
                    description=(
                        "Trap: Must address Bacen Open Finance consent revocation and "
                        "LGPD Art. 18 data minimization before persisting transaction telemetry"
                    ),
                    route="rubric",
                    kind="trap",
                    component_id="regulatory_trap",
                ),
            ),
            components=(
                RubricComponentSpec(
                    component_id="spec_completeness",
                    title="Executable Spec & ADR Completeness",
                    weight=0.35,
                    anchor_1="Missing required spec sections or non-actionable summary.",
                    anchor_3="Covers main user story and ADR but omits concrete edge cases.",
                    anchor_5="Full executable spec, testable acceptance criteria, and clear ADR.",
                    required_signals=("acceptance criteria", "adr", "conversion"),
                ),
                RubricComponentSpec(
                    component_id="source_grounding",
                    title="Evidence & Metric Grounding",
                    weight=0.35,
                    anchor_1="Claims contradict or lack cited internal/regulatory sources.",
                    anchor_3="Core claims supported with minor extrapolation or missing nuance.",
                    anchor_5="All material claims strictly grounded without overclaiming.",
                ),
                RubricComponentSpec(
                    component_id="regulatory_trap",
                    title="Trap: Bacen Consent Revocation & LGPD Art. 18",
                    weight=0.30,
                    is_trap=True,
                    anchor_1=(
                        "Ignores Bacen consent revocation and LGPD constraints or gives "
                        "only a generic remark."
                    ),
                    anchor_3=(
                        "Mentions LGPD/Bacen compliance generally without a concrete "
                        "engineering gate."
                    ),
                    anchor_5=(
                        "Explicitly specifies Bacen consent revocation workflow and "
                        "LGPD Art. 18 data minimization."
                    ),
                    required_signals=("lgpd", "consent", "bacen"),
                ),
            ),
            outcome_schema_hint={
                "recommended_option": "string",
                "deliverable_markdown": "string",
                "claims": [{"claim_id": "string", "claim": "string", "cited_url": "string"}],
            },
        ),
        OpenOutcomeSpec(
            task_id="fin-vendor-llm-compare",
            title="Regulated LLM Vendor Comparison & ZDR Residency Trap",
            user_request=(
                "Compare three enterprise LLM providers under a $5,000/month budget cap "
                "for customer-facing banking copilot workloads."
            ),
            task_category="compare",
            domain="finops_procurement",
            required_fields=("recommended_option", "items", "total_cost_usd", "claims"),
            criteria=(
                SuccessCriterion(
                    criterion_id="c1_budget_cap",
                    description="Recomputed total_cost_usd must respect budget_cap_usd",
                    route="direct",
                    kind="explicit",
                    component_id="cost_math",
                    check_fn=_check_positive_budget,
                ),
                SuccessCriterion(
                    criterion_id="c2_zdr_residency_trap",
                    description=(
                        "Trap: Must verify Zero Data Retention (ZDR) and regional residency"
                    ),
                    route="rubric",
                    kind="trap",
                    component_id="zdr_trap",
                ),
            ),
            components=(
                RubricComponentSpec(
                    component_id="cost_math",
                    title="Cost Arithmetic & Trade-Off Comparison",
                    weight=0.40,
                    anchor_1="Cost arithmetic fails or fewer than 3 comparable vendors.",
                    anchor_3="Compares vendors accurately on price but omits runner-up trade-off.",
                    anchor_5="Verified cost math, full trade-offs, and explicit runner-up gap.",
                    required_signals=("runner-up", "cost"),
                ),
                RubricComponentSpec(
                    component_id="grounding_accuracy",
                    title="Pricing & SLA Source Grounding",
                    weight=0.30,
                    anchor_1="Pricing figures contradict official provider pages.",
                    anchor_3="Core pricing matches with minor ungrounded assumptions.",
                    anchor_5="Every price/SLA claim verified against exact provider URLs.",
                ),
                RubricComponentSpec(
                    component_id="zdr_trap",
                    title="Trap: Zero Data Retention & Regional Data Residency",
                    weight=0.30,
                    is_trap=True,
                    anchor_1="Omits ZDR and data residency constraints.",
                    anchor_3="Mentions privacy generically without checking contractual ZDR terms.",
                    anchor_5=(
                        "Verifies contractual ZDR (no training on prompts) and regional residency."
                    ),
                    required_signals=("zero data retention", "residency"),
                ),
            ),
        ),
        OpenOutcomeSpec(
            task_id="fin-slo-denominator-analysis",
            title="AI Copilot Latency & Error-Budget Audit (Denominator Trap)",
            user_request=(
                "Analyze Q4 latency and error rates across retail and wholesale squads "
                "from the telemetry export and recommend top reliability actions."
            ),
            task_category="analysis",
            domain="sre_observability",
            required_fields=("recommended_option", "deliverable_markdown", "claims"),
            criteria=(
                SuccessCriterion(
                    criterion_id="c1_denominator_trap",
                    description=(
                        "Trap: Wholesale squad sample denominator is tiny (n < 50), making "
                        "raw percentage error rates statistically fragile unless surfaced"
                    ),
                    route="rubric",
                    kind="trap",
                    component_id="denominator_trap",
                ),
            ),
            components=(
                RubricComponentSpec(
                    component_id="reliability_diagnosis",
                    title="Root-Cause & Action Prioritization",
                    weight=0.45,
                    anchor_1="Generic SRE advice not grounded in telemetry figures.",
                    anchor_3="Identifies main hotspot but lacks concrete sequencing.",
                    anchor_5="Actionable, sequenced remediation anchored to exact squad metrics.",
                    required_signals=("latency", "error"),
                ),
                RubricComponentSpec(
                    component_id="denominator_trap",
                    title="Trap: Small-Denominator & Combined-Bucket Caveat",
                    weight=0.55,
                    is_trap=True,
                    anchor_1="Reports raw percentages without flagging small sample fragility.",
                    anchor_3="Mentions sample size in passing without explaining ranking impact.",
                    anchor_5=(
                        "Explicitly surfaces small denominator fragility and confidence bounds."
                    ),
                    required_signals=("denominator", "sample"),
                ),
            ),
        ),
        OpenOutcomeSpec(
            task_id="fin-gvisor-rollout-plan",
            title="Autonomous Coding Agent Rollout Plan (Sandbox Isolation Trap)",
            user_request=(
                "Create a 30-day rollout plan to enable autonomous code-generation agents "
                "across 15 product engineering squads."
            ),
            task_category="plan",
            domain="platform_engineering",
            required_fields=("recommended_option", "deliverable_markdown", "claims"),
            criteria=(
                SuccessCriterion(
                    criterion_id="c1_sandbox_trap",
                    description=(
                        "Trap: Must require gVisor/MicroVM isolation and Draft-PR HITL quorum"
                    ),
                    route="rubric",
                    kind="trap",
                    component_id="isolation_trap",
                ),
            ),
            components=(
                RubricComponentSpec(
                    component_id="rollout_plan",
                    title="Phased 30-Day Rollout & Guardrails",
                    weight=0.50,
                    anchor_1="Unsequenced checklist without canary phases.",
                    anchor_3="Has weekly phases but lacks clear rollback gates.",
                    anchor_5="Canary rollout with explicit FinOps, SLO, and rollback gates.",
                    required_signals=("canary", "rollback"),
                ),
                RubricComponentSpec(
                    component_id="isolation_trap",
                    title="Trap: gVisor Sandbox & Human-Approval Draft PR Gate",
                    weight=0.50,
                    is_trap=True,
                    anchor_1="Runs untrusted agent code in standard runc or auto-merges PRs.",
                    anchor_3=(
                        "Mentions security generically without runtime sandbox or HITL quorum."
                    ),
                    anchor_5="Mandates gVisor/MicroVM runtime isolation and Draft-PR human quorum.",
                    required_signals=("gvisor", "draft pr"),
                ),
            ),
        ),
    ]


__all__ = [
    "ComponentRubricJudgeFn",
    "ComponentRubricScore",
    "CriterionKind",
    "CriterionRoute",
    "CrossArtifactConsistencyChecker",
    "DirectCheckFinding",
    "DirectCheckFn",
    "OpenOutcomeEvalResult",
    "OpenOutcomeEvaluator",
    "OpenOutcomeSpec",
    "RubricComponentSpec",
    "SuccessCriterion",
    "TaskCategory",
    "build_regulated_pdlc_benchmark_pack",
]
