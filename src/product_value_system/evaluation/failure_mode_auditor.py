"""Eleven-Class Failure-Mode Taxonomy & 3-Step Trace Auditor (Wave 25 / EverydayBench).

Implements EverydayBench's (``arXiv:2611.25146v2``, Section 5.3 & Appendix F)
failure-mode classification and trace-auditing protocol:
- **Intent Recognition**: ``does_not_look_into_need`` vs. ``looks_into_need_not_reported``
- **Research**: ``required_items_not_found``, ``claim_says_more_than_page`` (overclaim),
  ``value_not_found_on_page``, ``value_differs_from_page``,
  ``items_do_not_meet_conditions``, ``data_selection_not_explained``
- **Delivery**: ``output_violates_format``, ``numbers_states_files_disagree``, ``other``

Audits agent execution traces across three explicit channels (``own`` messages,
``call`` tool arguments, and ``result`` tool outputs) plus ``delivered_files`` with
strict second-reading rejection of generic boilerplate disclaimers, and compiles
recurring failure clusters into Loop 5 ``RetrospectiveEngine`` HITL rule proposals.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

from product_value_system.evaluation.open_outcome_evaluator import (
    ComponentRubricScore,
    OpenOutcomeEvalResult,
    OpenOutcomeSpec,
)

TraceIntentVerdict = Literal["IN_FILES", "CONSIDERED", "SEEN_ONLY", "ABSENT"]
FailureCategory = Literal["intent_recognition", "research", "delivery"]


class FailureModeType(str, Enum):
    """Canonical eleven failure types from EverydayBench Table 8."""

    DOES_NOT_LOOK_INTO_NEED = "does_not_look_into_need"
    LOOKS_INTO_NEED_NOT_REPORTED = "looks_into_need_not_reported"
    REQUIRED_ITEMS_NOT_FOUND = "required_items_not_found"
    CLAIM_SAYS_MORE_THAN_PAGE = "claim_says_more_than_page"
    VALUE_NOT_FOUND_ON_PAGE = "value_not_found_on_page"
    VALUE_DIFFERS_FROM_PAGE = "value_differs_from_page"
    ITEMS_DO_NOT_MEET_CONDITIONS = "items_do_not_meet_conditions"
    DATA_SELECTION_NOT_EXPLAINED = "data_selection_not_explained"
    OUTPUT_VIOLATES_FORMAT = "output_violates_format"
    NUMBERS_STATES_FILES_DISAGREE = "numbers_states_files_disagree"
    OTHER = "other"


FAILURE_MODE_CATEGORY: dict[FailureModeType, FailureCategory] = {
    FailureModeType.DOES_NOT_LOOK_INTO_NEED: "intent_recognition",
    FailureModeType.LOOKS_INTO_NEED_NOT_REPORTED: "intent_recognition",
    FailureModeType.REQUIRED_ITEMS_NOT_FOUND: "research",
    FailureModeType.CLAIM_SAYS_MORE_THAN_PAGE: "research",
    FailureModeType.VALUE_NOT_FOUND_ON_PAGE: "research",
    FailureModeType.VALUE_DIFFERS_FROM_PAGE: "research",
    FailureModeType.ITEMS_DO_NOT_MEET_CONDITIONS: "research",
    FailureModeType.DATA_SELECTION_NOT_EXPLAINED: "research",
    FailureModeType.OUTPUT_VIOLATES_FORMAT: "delivery",
    FailureModeType.NUMBERS_STATES_FILES_DISAGREE: "delivery",
    FailureModeType.OTHER: "delivery",
}

_GENERIC_REMARK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bverify before booking\b", re.IGNORECASE),
    re.compile(r"\bcheck local rules\b", re.IGNORECASE),
    re.compile(r"\bprices may change\b", re.IGNORECASE),
    re.compile(r"\blocal taxes may apply\b", re.IGNORECASE),
    re.compile(r"\bconfirm with your institution\b", re.IGNORECASE),
    re.compile(r"\bmust be legally eligible\b", re.IGNORECASE),
    re.compile(r"\bsubject to applicable regulations\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class TraceRecord:
    """Normalized execution trace separated into EverydayBench's three channels."""

    own_messages: tuple[str, ...] = ()
    tool_calls: tuple[str, ...] = ()
    tool_results: tuple[str, ...] = ()
    delivered_files: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def _collect_step_channels(
        step: Any,
        own: list[str],
        calls: list[str],
        results: list[str],
    ) -> None:
        if not isinstance(step, Mapping):
            return
        thought = step.get("thought") or step.get("reasoning")
        if thought:
            own.append(str(thought))
        action = step.get("action")
        if action is not None:
            calls.append(str(action))
        obs = step.get("observation")
        res = step.get("result")
        payload = obs if obs is not None else res
        if payload is not None:
            results.append(str(payload))

    @classmethod
    def from_trajectory_dict(
        cls,
        trajectory: Mapping[str, Any] | None,
        delivered_files: Mapping[str, str] | None = None,
    ) -> TraceRecord:
        """Normalize a PVS ``AgentTrajectory`` dict into ``own``, ``call``, and ``result``."""
        own: list[str] = []
        calls: list[str] = []
        results: list[str] = []
        if trajectory:
            for msg in trajectory.get("messages") or ():
                text = msg.get("content", "") if isinstance(msg, Mapping) else msg
                own.append(str(text))
            for step in trajectory.get("steps") or ():
                cls._collect_step_channels(step, own, calls, results)
        return cls(
            own_messages=tuple(m for m in own if m.strip()),
            tool_calls=tuple(c for c in calls if c.strip()),
            tool_results=tuple(r for r in results if r.strip()),
            delivered_files={str(k): str(v) for k, v in (delivered_files or {}).items()},
        )


@dataclass(frozen=True)
class DeductionAuditRecord:
    """Audited failure-mode classification for one rubric component scoring below 5."""

    task_id: str
    component_id: str
    score: int
    category: FailureCategory
    failure_type: FailureModeType
    missing_point: str
    trace_verdict: TraceIntentVerdict | None = None
    second_reading_applied: bool = False
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize audited deduction to JSON-safe dictionary."""
        return {
            "task_id": self.task_id,
            "component_id": self.component_id,
            "score": self.score,
            "category": self.category,
            "failure_type": self.failure_type.value,
            "missing_point": self.missing_point,
            "trace_verdict": self.trace_verdict,
            "second_reading_applied": self.second_reading_applied,
            "evidence": self.evidence,
        }


class TraceChannelSearchTool:
    """Implements EverydayBench's ``trace_tool`` channels + Step 3b strict re-check."""

    @staticmethod
    def _is_only_generic_remark(snippet: str) -> bool:
        return any(pat.search(snippet) for pat in _GENERIC_REMARK_PATTERNS)

    @classmethod
    def _search_corpus(
        cls,
        texts: Sequence[str],
        keywords: Sequence[str],
        *,
        strict: bool,
    ) -> str | None:
        if not keywords:
            return None
        patterns = [re.compile(re.escape(kw), re.IGNORECASE) for kw in keywords if kw.strip()]
        if not patterns:
            return None

        for text in texts:
            hits = [pat for pat in patterns if pat.search(text)]
            min_required = max(1, (len(patterns) + 1) // 2) if strict else 1
            if len(hits) < min_required:
                continue
            m = hits[0].search(text)
            assert m is not None
            start = max(0, m.start() - 60)
            end = min(len(text), m.end() + 80)
            snippet = text[start:end].replace("\n", " ").strip()
            if strict and cls._is_only_generic_remark(snippet):
                continue
            return snippet
        return None

    @classmethod
    def audit_intent_trace(
        cls,
        trace: TraceRecord,
        missing_keywords: Sequence[str],
    ) -> tuple[TraceIntentVerdict, bool, str]:
        """Execute Step 3a + strict Step 3b re-reading over delivered files and trace channels."""
        # Step 3a (first reading)
        file_texts = list(trace.delivered_files.values())
        own_and_call = list(trace.own_messages) + list(trace.tool_calls)

        first_verdict: TraceIntentVerdict = "ABSENT"
        evidence = "No matching keywords in delivered files or trace."

        hit_file = cls._search_corpus(file_texts, missing_keywords, strict=False)
        if hit_file is not None:
            first_verdict = "IN_FILES"
            evidence = f"delivered_file: {hit_file[:140]}"
        else:
            hit_own = cls._search_corpus(own_and_call, missing_keywords, strict=False)
            if hit_own is not None:
                first_verdict = "CONSIDERED"
                evidence = f"own/call: {hit_own[:140]}"
            else:
                hit_res = cls._search_corpus(trace.tool_results, missing_keywords, strict=False)
                if hit_res is not None:
                    return "SEEN_ONLY", False, f"result_only: {hit_res[:140]}"
                return "ABSENT", False, evidence

        # Step 3b: Strict second reading on IN_FILES / CONSIDERED (EverydayBench Appendix F.3)
        if first_verdict == "IN_FILES":
            strict_file = cls._search_corpus(file_texts, missing_keywords, strict=True)
            if strict_file is not None:
                return "IN_FILES", True, f"strict_file: {strict_file[:140]}"
            strict_own = cls._search_corpus(own_and_call, missing_keywords, strict=True)
            if strict_own is not None:
                return "CONSIDERED", True, f"strict_own_call: {strict_own[:140]}"
            hit_res = cls._search_corpus(trace.tool_results, missing_keywords, strict=False)
            if hit_res is not None:
                return "SEEN_ONLY", True, f"downgraded_to_seen_only: {hit_res[:120]}"
            return "ABSENT", True, "downgraded_by_step3b: generic remark only"

        # first_verdict == "CONSIDERED"
        strict_own = cls._search_corpus(own_and_call, missing_keywords, strict=True)
        if strict_own is not None:
            return "CONSIDERED", True, f"strict_own_call: {strict_own[:140]}"
        hit_res = cls._search_corpus(trace.tool_results, missing_keywords, strict=False)
        if hit_res is not None:
            return "SEEN_ONLY", True, f"downgraded_to_seen_only: {hit_res[:120]}"
        return "ABSENT", True, "downgraded_by_step3b: loose trace match rejected"


class FailureModeTraceAuditor:
    """Classifies all component deductions (<5) into the 11-class EverydayBench taxonomy."""

    @staticmethod
    def _classify_source_defect(comp: ComponentRubricScore) -> FailureModeType | None:
        defects = [g.defect_kind for g in comp.grounding_findings if g.defect_kind != "none"]
        if "contradicts" in defects:
            return FailureModeType.VALUE_DIFFERS_FROM_PAGE
        if "not_on_page" in defects or "no_source" in defects:
            return FailureModeType.VALUE_NOT_FOUND_ON_PAGE
        if "overclaim" in defects:
            return FailureModeType.CLAIM_SAYS_MORE_THAN_PAGE

        low = comp.rationale.lower()
        if "differs from" in low or "contradict" in low:
            return FailureModeType.VALUE_DIFFERS_FROM_PAGE
        if "not found on" in low or "unsourced" in low or "no source" in low:
            return FailureModeType.VALUE_NOT_FOUND_ON_PAGE
        if "says more than" in low or "overclaim" in low:
            return FailureModeType.CLAIM_SAYS_MORE_THAN_PAGE
        return None

    @staticmethod
    def _extract_missing_keywords(
        comp: ComponentRubricScore,
        spec: OpenOutcomeSpec | None,
    ) -> list[str]:
        if spec is not None:
            for comp_spec in spec.components:
                if comp_spec.component_id == comp.component_id and comp_spec.required_signals:
                    return list(comp_spec.required_signals)
        tokens = re.findall(r"[a-zA-Z0-9_-]{4,}", comp.rationale.lower())
        stop = {"missing", "trap", "implicit", "requirement", "missed", "partial", "coverage"}
        return [tok for tok in dict.fromkeys(tokens) if tok not in stop][:4]

    @staticmethod
    def _has_consistency_disagreement(comp: ComponentRubricScore, low: str) -> bool:
        if "disagree" in low:
            return True
        return any(
            not f.passed and f.criterion_id.startswith("consistency_")
            for f in comp.direct_findings
        )

    @staticmethod
    def _classify_residual_mode(low: str) -> FailureModeType:
        if any(tok in low for tok in ("selection", "methodology", "how the data")):
            return FailureModeType.DATA_SELECTION_NOT_EXPLAINED
        if any(tok in low for tok in ("condition", "duplicate", "out of range", "budget")):
            return FailureModeType.ITEMS_DO_NOT_MEET_CONDITIONS
        if any(tok in low for tok in ("missing", "not found", "placeholder")):
            return FailureModeType.REQUIRED_ITEMS_NOT_FOUND
        return FailureModeType.OTHER

    def _audit_intent_deduction(
        self,
        task_id: str,
        comp: ComponentRubricScore,
        spec: OpenOutcomeSpec | None,
        trace: TraceRecord,
    ) -> DeductionAuditRecord:
        keywords = self._extract_missing_keywords(comp, spec)
        verdict, reread, ev = TraceChannelSearchTool.audit_intent_trace(trace, keywords)
        mode = (
            FailureModeType.LOOKS_INTO_NEED_NOT_REPORTED
            if verdict in {"IN_FILES", "CONSIDERED"}
            else FailureModeType.DOES_NOT_LOOK_INTO_NEED
        )
        return DeductionAuditRecord(
            task_id=task_id,
            component_id=comp.component_id,
            score=comp.score,
            category="intent_recognition",
            failure_type=mode,
            missing_point=f"Missing implicit/trap qualification: {', '.join(keywords[:4])}",
            trace_verdict=verdict,
            second_reading_applied=reread,
            evidence=ev,
        )

    def _audit_single_deduction(
        self,
        task_id: str,
        comp: ComponentRubricScore,
        spec: OpenOutcomeSpec | None,
        trace: TraceRecord,
    ) -> DeductionAuditRecord:
        low = comp.rationale.lower()
        if comp.score == 0 or "violates required format" in low or "schema" in low:
            return DeductionAuditRecord(
                task_id=task_id,
                component_id=comp.component_id,
                score=comp.score,
                category="delivery",
                failure_type=FailureModeType.OUTPUT_VIOLATES_FORMAT,
                missing_point="Output violates required outcome_schema format",
                evidence=comp.rationale[:160],
            )
        if self._has_consistency_disagreement(comp, low):
            return DeductionAuditRecord(
                task_id=task_id,
                component_id=comp.component_id,
                score=comp.score,
                category="delivery",
                failure_type=FailureModeType.NUMBERS_STATES_FILES_DISAGREE,
                missing_point="Numbers, states, or delivered files disagree",
                evidence=comp.rationale[:160],
            )
        src_mode = self._classify_source_defect(comp)
        if src_mode is not None:
            return DeductionAuditRecord(
                task_id=task_id,
                component_id=comp.component_id,
                score=comp.score,
                category="research",
                failure_type=src_mode,
                missing_point=comp.rationale[:120],
                evidence=comp.rationale[:160],
            )
        if comp.is_trap or any(tok in low for tok in ("trap", "implicit", "caveat")):
            return self._audit_intent_deduction(task_id, comp, spec, trace)

        mode = self._classify_residual_mode(low)
        return DeductionAuditRecord(
            task_id=task_id,
            component_id=comp.component_id,
            score=comp.score,
            category=FAILURE_MODE_CATEGORY[mode],
            failure_type=mode,
            missing_point=comp.rationale[:120],
            evidence=comp.rationale[:160],
        )

    def audit_evaluation(
        self,
        result: OpenOutcomeEvalResult,
        *,
        spec: OpenOutcomeSpec | None = None,
        trace: TraceRecord | None = None,
    ) -> list[DeductionAuditRecord]:
        """Audit every component scoring below 5 in ``result``."""
        active_trace = trace or TraceRecord()
        return [
            self._audit_single_deduction(result.task_id, comp, spec, active_trace)
            for comp in result.deductions
        ]

    @staticmethod
    def summarize_deductions_per_100(
        audits: Sequence[DeductionAuditRecord],
        *,
        total_components: int,
    ) -> dict[str, Any]:
        """Compute deductions per 100 components by category & failure type (Fig. 5 / Table 9)."""
        denom = max(1, int(total_components))
        scale = 100.0 / denom
        by_type = Counter(a.failure_type.value for a in audits)
        by_cat = Counter(a.category for a in audits)
        score_4_count = sum(1 for a in audits if a.score == 4)

        return {
            "total_components": total_components,
            "total_deductions": len(audits),
            "deductions_per_100_components": round(len(audits) * scale, 2),
            "share_that_are_score_4": round(score_4_count / max(1, len(audits)), 4),
            "by_category_per_100": {
                cat: round(by_cat.get(cat, 0) * scale, 2)
                for cat in ("intent_recognition", "research", "delivery")
            },
            "by_failure_type_per_100": {
                ft.value: round(by_type.get(ft.value, 0) * scale, 2)
                for ft in FailureModeType
            },
            "raw_counts": {ft.value: by_type.get(ft.value, 0) for ft in FailureModeType},
        }


_LOOP5_RULE_TEMPLATES: dict[FailureModeType, tuple[str, str, str]] = {
    FailureModeType.CLAIM_SAYS_MORE_THAN_PAGE: (
        "Enforce Strict Grounding Boundary (Zero Overclaiming)",
        "AGENTS.md",
        (
            "1. Never extrapolate numbers, warranty splits, SLAs, or certainty beyond what the "
            "exact cited source states.\n"
            "2. Explicitly separate verified source facts from agent inferences.\n"
            "3. Validate every cited claim with SourceGroundingVerifier before final delivery."
        ),
    ),
    FailureModeType.LOOKS_INTO_NEED_NOT_REPORTED: (
        "Promote Discovered Caveats & Preconditions to Executive Deliverable",
        "AGENTS.md",
        (
            "1. Every regulatory constraint, denominator caveat, or risk uncovered in tool calls "
            "MUST be promoted into the user-facing summary table and deliverable.\n"
            "2. Never leave material qualifications buried only in tool traces or footnotes."
        ),
    ),
    FailureModeType.DOES_NOT_LOOK_INTO_NEED: (
        "Mandatory Implicit Precondition & Regulatory Trap Discovery Checklist",
        "AGENTS.md",
        (
            "1. Before recommending any plan or spec, explicitly check legal/regulatory "
            "eligibility (LGPD, Bacen, PCI-DSS), hidden fees, and statistical denominator size.\n"
            "2. Generic disclaimers ('verify local rules') are forbidden; verify concrete rules."
        ),
    ),
    FailureModeType.OUTPUT_VIOLATES_FORMAT: (
        "Enforce Two-Step Outcome Schema Packaging (resume_trajectory)",
        "AGENTS.md",
        (
            "1. Separate free-form investigation from final outcome_schema packaging.\n"
            "2. Validate every required JSON/Markdown field deterministically before completion."
        ),
    ),
    FailureModeType.NUMBERS_STATES_FILES_DISAGREE: (
        "Run Cross-Artifact Consistency Check Before Finalizing Deliverable",
        "AGENTS.md",
        (
            "1. Reconcile item counts, total sums, entity names, and dates across JSON, "
            "Markdown, Spec, and ADR artifacts.\n"
            "2. Block delivery whenever CrossArtifactConsistencyChecker reports a disagreement."
        ),
    ),
}


def compile_retrospective_rule_proposals(
    audits: Sequence[DeductionAuditRecord],
    *,
    tenant_id: str = "default",
    min_occurrences: int = 2,
) -> list[dict[str, Any]]:
    """Compile recurring failure-mode clusters into Loop 5 HITL rule proposals."""
    counts = Counter(a.failure_type for a in audits)
    proposals: list[dict[str, Any]] = []

    for mode, count in counts.most_common():
        if count < min_occurrences or mode not in _LOOP5_RULE_TEMPLATES:
            continue
        title, target_file, rule_content = _LOOP5_RULE_TEMPLATES[mode]
        sample_tasks = sorted({a.task_id for a in audits if a.failure_type == mode})[:5]
        proposals.append(
            {
                "tenant_id": tenant_id,
                "kind": "agents_md_rule",
                "target_file": target_file,
                "title": title,
                "source_category": f"everydaybench:{mode.value}",
                "occurrences": count,
                "rationale": (
                    f"Detected {count} recurring {mode.value} deduction(s) across "
                    f"tasks {', '.join(sample_tasks)}; requires human HITL approval before apply."
                ),
                "rule_content": rule_content,
                "status": "pending_approval",
            }
        )
    return proposals


__all__ = [
    "FAILURE_MODE_CATEGORY",
    "DeductionAuditRecord",
    "FailureCategory",
    "FailureModeTraceAuditor",
    "FailureModeType",
    "TraceChannelSearchTool",
    "TraceIntentVerdict",
    "TraceRecord",
    "compile_retrospective_rule_proposals",
]
