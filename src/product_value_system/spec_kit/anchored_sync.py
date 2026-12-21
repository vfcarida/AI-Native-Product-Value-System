"""Spec-Anchored Hybrid Sync, Clarifying Interview Gate & spec-driven-eval (Wave 17 / v5.8.0).

Bridges ``spec_kit/`` (Git-versioned Markdown specs under ``docs/specs/``), the Control Plane
``/specs`` database, and ``drift/detector.py`` without locking developers out of direct code edits:
1. **Clarifying Interview Gate**: inspects spec gaps and generates structured clarifying questions
   (failure modes, SLOs, multi-tenant security, UX edge states) before decomposition; applies
   user answers directly back into the Spec.
2. **``spec-driven-eval``**: scores a PR diff, changed files, or implementation summary criterion
   by criterion against every Acceptance Criterion, surfacing drift warnings and ship verdicts.
3. **Spec-Anchored Hybrid Sync**: exports DB Specs to ``docs/specs/SPEC-<slug>.md`` (validated by
   ``SpecValidator``) or imports manual Git Markdown edits back into the DB Spec.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from product_value_system.persistence.delivery_store import ProductSpecRecord

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "must",
        "should",
        "when",
        "then",
        "given",
        "para",
        "com",
        "sem",
        "uma",
        "que",
        "como",
        "todos",
        "todas",
        "pelo",
        "pela",
        "mais",
        "menos",
        "retornar",
        "preservar",
        "registrar",
        "garantir",
        "concluída",
        "principal",
        "obrigatória",
        "estrito",
        "mensagem",
        "acionável",
        "operação",
        "evento",
        "estado",
        "corromper",
        "trilha",
        "escopo",
        "failure",
        "modes",
        "security",
        "tenancy",
    }
)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", text.lower())
    slug = re.sub(r"[\s_-]+", "-", slug).strip("-")
    return slug[:48] or "spec"


def _extract_keywords(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z0-9_-]{3,}", text.lower())
    seen: list[str] = []
    for tok in tokens:
        if tok in _STOPWORDS or tok.isdigit():
            continue
        if tok not in seen:
            seen.append(tok)
    return seen


def generate_spec_interview(spec: ProductSpecRecord) -> dict[str, Any]:
    """Generate targeted clarifying questions closing ambiguities before build decomposition."""
    combined = (
        f"{spec.title}\n{spec.problem_statement}\n" + "\n".join(spec.acceptance_criteria)
    ).lower()
    questions: list[dict[str, str]] = []

    if len(spec.problem_statement.strip()) < 60:
        questions.append(
            {
                "question_id": "q_user_outcome",
                "category": "value_outcome",
                "question": (
                    "Qual é o impacto mensurável esperado (ex.: redução de latência, "
                    "conversão ou redução de erros) e qual persona sofre a dor atual?"
                ),
                "why_it_matters": (
                    "Evita construir escopo sem métrica causal validável em /outcomes."
                ),
                "suggested_answer": (
                    "Reduzir o tempo de conclusão do fluxo principal em 35% mantendo taxa "
                    "de erro abaixo de 0.5% para usuários autenticados."
                ),
            }
        )

    if not any(
        k in combined for k in ("error", "fail", "retry", "rollback", "erro", "falha", "timeout")
    ):
        questions.append(
            {
                "question_id": "q_failure_modes",
                "category": "resilience",
                "question": (
                    "Como o sistema deve degradar em caso de timeout, falha parcial de "
                    "dependência externa ou entrada inválida?"
                ),
                "why_it_matters": (
                    "Agentes autônomos frequentemente implementam apenas o happy path."
                ),
                "suggested_answer": (
                    "Retornar erro estruturado 4xx/503 com mensagem acionável, preservar "
                    "idempotência e registrar evento de falha sem corromper estado."
                ),
            }
        )

    if not any(
        k in combined for k in ("p95", "ms", "second", "slo", "latency", "latência", "segundo")
    ):
        questions.append(
            {
                "question_id": "q_slo_latency",
                "category": "performance_slo",
                "question": (
                    "Qual o orçamento de latência (p95) ou limite de custo/tokens aceitável?"
                ),
                "why_it_matters": "Define critério objetivo para Loop 1 e canary SLO gates.",
                "suggested_answer": (
                    "Operação principal concluída com latência p95 <= 300ms e auditada."
                ),
            }
        )

    if not any(
        k in combined for k in ("tenant", "rbac", "auth", "permission", "hmac", "cedar", "audit")
    ):
        questions.append(
            {
                "question_id": "q_security_tenancy",
                "category": "security_rbac",
                "question": (
                    "Quais papéis RBAC têm permissão de escrita e como o isolamento "
                    "multi-tenant (tenant_id / RLS) deve ser garantido?"
                ),
                "why_it_matters": "Previne vazamento cross-tenant e violações OWASP LLM/API.",
                "suggested_answer": (
                    "Escopo estrito por tenant_id (PostgreSQL RLS + SQLite), permissão "
                    "runs:write obrigatória e trilha de auditoria HMAC."
                ),
            }
        )

    if len([s for s in spec.ux_states if s.strip()]) < 4:
        questions.append(
            {
                "question_id": "q_ux_edge_states",
                "category": "ux_states",
                "question": (
                    "Quais estados de interface (loading, empty, error, accessibility, mobile) "
                    "são obrigatórios para aprovação de Design?"
                ),
                "why_it_matters": (
                    "Garante que PRs de frontend cubram estados de borda desde o dia 1."
                ),
                "suggested_answer": "loading, empty, error, accessibility, mobile",
            }
        )

    readiness = "ready_for_decomposition" if len(questions) <= 1 else "clarification_recommended"
    return {
        "spec_id": spec.spec_id,
        "readiness": readiness,
        "question_count": len(questions),
        "questions": questions,
    }


def apply_interview_answers(
    spec: ProductSpecRecord, answers: dict[str, str]
) -> tuple[ProductSpecRecord, list[str]]:
    """Enrich ``spec`` in-place using structured answers from the Clarifying Interview Gate."""
    applied: list[str] = []
    for q_id, raw_val in answers.items():
        val = str(raw_val or "").strip()
        if not val:
            continue
        if q_id == "q_user_outcome":
            prefix = spec.problem_statement.strip()
            spec.problem_statement = f"{prefix}\n\nResultado mensurável: {val}".strip()
            applied.append("Enriched problem_statement with measurable user outcome.")
        elif q_id == "q_ux_edge_states":
            parsed_states = [s.strip().lower() for s in re.split(r"[,;\n]+", val) if s.strip()]
            for st in parsed_states:
                if st not in spec.ux_states:
                    spec.ux_states.append(st)
            applied.append(f"Updated ux_states ({len(spec.ux_states)} documented).")
        else:
            label = q_id.replace("q_", "").replace("_", " ").title()
            criterion = f"[{label}] {val}"
            if criterion not in spec.acceptance_criteria:
                spec.acceptance_criteria.append(criterion)
                applied.append(f"Added acceptance criterion from '{q_id}'.")
    return spec, applied


def _detect_tests_in_pr(files: list[str], corpus: str) -> bool:
    """Return True when the PR includes automated test files or test assertions."""
    has_test_file = any("test" in f.lower() or ".spec." in f.lower() for f in files)
    has_test_code = any(sig in corpus for sig in ("def test_", "expect(", "assert "))
    return has_test_file or has_test_code


def _evaluate_single_criterion(
    idx: int, crit: str, corpus: str, *, has_tests: bool
) -> dict[str, Any]:
    """Score one Acceptance Criterion against PR diff/files/summary evidence."""
    kws = _extract_keywords(crit)[:8]
    matched = [k for k in kws if k in corpus]
    ratio = (len(matched) / len(kws)) if kws else (1.0 if corpus.strip() else 0.0)
    score = round(min(100.0, ratio * 95.0 + (25.0 if has_tests and matched else 0.0)), 1)

    if ratio >= 0.40 or (has_tests and (ratio >= 0.22 or len(matched) >= 2)):
        status = "pass"
    elif ratio >= 0.15 or len(matched) >= 1:
        status = "partial"
    else:
        status = "fail"

    test_note = " + automated tests detected." if has_tests else " (no tests detected)."
    return {
        "criterion_index": idx,
        "criterion": crit,
        "status": status,
        "score": score,
        "matched_keywords": matched[:6],
        "evidence": f"Matched {len(matched)}/{len(kws)} spec terms{test_note}",
    }


def _collect_eval_warnings(
    *,
    has_tests: bool,
    failed: int,
    files: list[str],
    diff_text: str,
    implementation_summary: str,
) -> list[str]:
    """Build actionable drift warnings from spec-driven-eval metrics."""
    warnings: list[str] = []
    if not has_tests:
        warnings.append(
            "No unit or E2E test changes detected in PR diff to lock acceptance criteria."
        )
    if failed > 0:
        warnings.append(
            f"{failed} acceptance criterion(s) lack direct evidence in changed files/diff."
        )
    if not files and not diff_text.strip() and not implementation_summary.strip():
        warnings.append("Empty PR payload submitted for spec-driven-eval.")
    return warnings


def _summarize_criteria_results(
    criteria_results: list[dict[str, Any]], *, has_tests: bool
) -> tuple[int, int, int, float, str]:
    """Aggregate pass/partial/fail counts, average score, and ship recommendation."""
    counts = {"pass": 0, "partial": 0, "fail": 0}
    total_score = 0.0
    for row in criteria_results:
        counts[str(row["status"])] += 1
        total_score += float(row["score"])
    overall = round(total_score / max(1, len(criteria_results)), 1)
    failed = counts["fail"]
    if failed == 0 and overall >= 65.0 and has_tests:
        rec = "ship"
    elif overall >= 40.0 and failed <= 1:
        rec = "needs_work"
    else:
        rec = "blocked"
    return counts["pass"], counts["partial"], failed, overall, rec


def evaluate_spec_driven_pr(
    spec: ProductSpecRecord,
    *,
    diff_text: str = "",
    changed_files: list[str] | None = None,
    implementation_summary: str = "",
) -> dict[str, Any]:
    """Evaluate a PR diff / summary criterion-by-criterion against Spec Acceptance Criteria."""
    files = [f.strip() for f in (changed_files or []) if f and f.strip()]
    corpus = f"{implementation_summary}\n{' '.join(files)}\n{diff_text}".lower()
    has_tests = _detect_tests_in_pr(files, corpus)
    criteria = spec.acceptance_criteria or [f"Deliver core scope for {spec.title}"]

    criteria_results = [
        _evaluate_single_criterion(idx, crit, corpus, has_tests=has_tests)
        for idx, crit in enumerate(criteria, start=1)
    ]
    passed, partial, failed, overall_score, recommendation = _summarize_criteria_results(
        criteria_results, has_tests=has_tests
    )
    drift_warnings = _collect_eval_warnings(
        has_tests=has_tests,
        failed=failed,
        files=files,
        diff_text=diff_text,
        implementation_summary=implementation_summary,
    )
    return {
        "spec_id": spec.spec_id,
        "spec_title": spec.title,
        "spec_compliance_score": overall_score,
        "passed_count": passed,
        "partial_count": partial,
        "failed_count": failed,
        "has_tests": has_tests,
        "recommendation": recommendation,
        "criteria_results": criteria_results,
        "drift_warnings": drift_warnings,
    }


def render_spec_markdown(spec: ProductSpecRecord) -> str:
    """Render a Control Plane ``ProductSpecRecord`` as Spec-Kit Git Markdown."""
    ac_lines = [
        f"- [ ] **AC-{idx}**: {crit}" for idx, crit in enumerate(spec.acceptance_criteria, start=1)
    ] or ["- [ ] **AC-1**: Define measurable acceptance criteria."]
    ux_list = ", ".join(spec.ux_states) if spec.ux_states else "loading, empty, error"
    return (
        f"# SPEC: {spec.title}\n\n"
        f"- **Spec ID**: `{spec.spec_id}`\n"
        f"- **Status**: `{spec.status}`\n"
        f"- **Completeness Score**: `{spec.completeness_score:.0f}/100`\n"
        f"- **UX Prototype**: {spec.ux_prototype_url or 'N/A'}\n"
        f"- **UX States**: {ux_list}\n\n"
        "## Problem Statement\n\n"
        f"{spec.problem_statement or 'Describe customer pain point and target outcome.'}\n\n"
        "## Acceptance Criteria\n\n" + "\n".join(ac_lines) + "\n"
    )


def _parse_markdown_updates(markdown: str) -> dict[str, Any]:
    """Extract editable title, problem_statement, and acceptance criteria from Git Markdown."""
    title_match = re.search(r"^#\s+(?:SPEC:\s*)?(.+)$", markdown, re.MULTILINE)
    prob_match = re.search(
        r"##\s+Problem Statement\s*\r?\n+(.*?)(?=\r?\n##\s+|\Z)", markdown, re.DOTALL
    )
    criteria = [
        re.sub(r"^\*\*AC-\d+\*\*:\s*", "", m.group(1).strip())
        for m in re.finditer(r"^\s*-\s+\[[ xX]\]\s+(.+)$", markdown, re.MULTILINE)
    ]
    return {
        "title": title_match.group(1).strip() if title_match else None,
        "problem_statement": prob_match.group(1).strip() if prob_match else None,
        "acceptance_criteria": criteria,
    }


def sync_spec_with_git_markdown(
    spec: ProductSpecRecord,
    *,
    repo_root: Path | str,
    direction: str = "export_to_git",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Bidirectionally synchronize a DB Spec with ``docs/specs/SPEC-<slug>.md``."""
    root = Path(repo_root).resolve()
    rel_path = f"docs/specs/SPEC-{_slugify(spec.title)}.md"
    target = root / rel_path
    rendered = render_spec_markdown(spec)

    if direction == "import_from_git":
        if not target.exists():
            return {
                "direction": direction,
                "dry_run": dry_run,
                "file_path": rel_path,
                "exists_in_git": False,
                "synced": False,
                "drift_status": "missing_in_git",
                "imported_fields": {},
                "markdown_preview": rendered,
            }
        git_md = target.read_text(encoding="utf-8")
        parsed = _parse_markdown_updates(git_md)
        if not dry_run:
            if parsed["title"]:
                spec.title = parsed["title"]
            if parsed["problem_statement"]:
                spec.problem_statement = parsed["problem_statement"]
            if parsed["acceptance_criteria"]:
                spec.acceptance_criteria = parsed["acceptance_criteria"]
        return {
            "direction": direction,
            "dry_run": dry_run,
            "file_path": rel_path,
            "exists_in_git": True,
            "synced": not dry_run,
            "drift_status": "in_sync" if git_md.strip() == rendered.strip() else "git_modified",
            "imported_fields": parsed,
            "markdown_preview": git_md,
        }

    existed = target.exists()
    existing_md = target.read_text(encoding="utf-8") if existed else ""
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    drift_status = (
        "in_sync"
        if existed and existing_md.strip() == rendered.strip()
        else ("updated" if not dry_run else ("drifted" if existed else "new_file"))
    )
    return {
        "direction": "export_to_git",
        "dry_run": dry_run,
        "file_path": rel_path,
        "exists_in_git": existed or (not dry_run),
        "synced": not dry_run,
        "drift_status": drift_status,
        "markdown_preview": rendered,
    }


__all__ = [
    "apply_interview_answers",
    "evaluate_spec_driven_pr",
    "generate_spec_interview",
    "render_spec_markdown",
    "sync_spec_with_git_markdown",
]
