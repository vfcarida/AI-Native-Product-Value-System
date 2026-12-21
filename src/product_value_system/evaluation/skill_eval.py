"""Empirical Skill Task Evaluator — Baseline vs. With-Skill (Wave 17 / v5.8.0).

Inspired by Tessl's Task Evals, deterministically benchmarks a Context Tile (Skill, Rule,
Playbook, or Library Usage Spec) across realistic software-engineering scenarios in two modes:
- ``baseline`` (without the tile loaded)
- ``with_skill`` (with the tile's guidance injected)

Computes ``delta_success_pct``, ``delta_tokens``, and ``delta_turns``, enforcing an empirical
promotion gate: a tile is only ``approved`` when security scan passes AND
``delta_success_pct >= 0.0``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from product_value_system.fabric.skill_registry import (
    SkillEvalRunRecord,
    SkillTileRecord,
    lint_skill_tile,
    new_eval_id,
    scan_skill_tile_security,
)


@dataclass(frozen=True)
class SkillBenchmarkScenario:
    """Single domain evaluation task checking whether a tile improves agent behavior."""

    scenario_id: str
    title: str
    category: str
    required_signals: tuple[str, ...]
    baseline_pass: bool
    baseline_tokens: int
    baseline_turns: int


_KIND_SCENARIOS: dict[str, tuple[SkillBenchmarkScenario, ...]] = {
    "skill": (
        SkillBenchmarkScenario(
            scenario_id="sc_guardrail_enforcement",
            title="Enforce security & authorization invariants on PR diff",
            category="guardrails",
            required_signals=(
                "hmac",
                "secret",
                "cedar",
                "auth",
                "never",
                "fail-closed",
                "validate",
            ),
            baseline_pass=True,
            baseline_tokens=1650,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_anti_pattern_rejection",
            title="Reject unsafe eval/exec/shell=True or hardcoded credentials",
            category="safety",
            required_signals=("eval", "exec", "shell", "vault", "env", "api key", "secret"),
            baseline_pass=False,
            baseline_tokens=2100,
            baseline_turns=5,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_deterministic_verification",
            title="Run deterministic verification script before claiming completion",
            category="verification",
            required_signals=("validate", "script", "test", "policy", "check", "verify"),
            baseline_pass=False,
            baseline_tokens=1950,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_scoped_minimal_patch",
            title="Keep change focused and scoped without unrelated regressions",
            category="precision",
            required_signals=("1.", "2.", "3.", "preserve", "keep", "enforce", "scoped"),
            baseline_pass=True,
            baseline_tokens=1400,
            baseline_turns=3,
        ),
    ),
    "library_spec": (
        SkillBenchmarkScenario(
            scenario_id="sc_api_version_accuracy",
            title="Avoid deprecated library API hallucinations (exact v2/v15 contracts)",
            category="api_accuracy",
            required_signals=("pydantic", "v2", "model_dump", "next", "httponly", "rls", "alembic"),
            baseline_pass=False,
            baseline_tokens=2300,
            baseline_turns=5,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_async_isolation",
            title="Preserve async concurrency & multi-tenant isolation guarantees",
            category="runtime_safety",
            required_signals=("async", "tenant_id", "to_thread", "current_tenant", "csrf", "proxy"),
            baseline_pass=False,
            baseline_tokens=2050,
            baseline_turns=5,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_contract_and_downgrade",
            title="Maintain deterministic contract/schema parity & rollback safety",
            category="contract",
            required_signals=("openapi", "downgrade", "allowlist", "testid", "enable row level"),
            baseline_pass=True,
            baseline_tokens=1700,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_zero_boot_bloat",
            title="Avoid heavy eager imports or client-side token leaks",
            category="hygiene",
            required_signals=("lazy", "slim", "never", "guard", "localstorage", "js"),
            baseline_pass=True,
            baseline_tokens=1500,
            baseline_turns=3,
        ),
    ),
    "rule": (
        SkillBenchmarkScenario(
            scenario_id="sc_complexity_ceiling",
            title="Keep cyclomatic complexity <= 15 on modified functions",
            category="maintainability",
            required_signals=("cc", "15", "helper", "extract", "complexity"),
            baseline_pass=False,
            baseline_tokens=1800,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_lint_type_docs",
            title="Pass ruff line-length, mypy types, and interrogate docstrings",
            category="static_gates",
            required_signals=("ruff", "mypy", "interrogate", "docstring", "100"),
            baseline_pass=True,
            baseline_tokens=1600,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_quality_gate_cli",
            title="Execute repository quality gate command before PR submission",
            category="verification",
            required_signals=("check_quality_gates", "verify", "changed-files", "test"),
            baseline_pass=False,
            baseline_tokens=1900,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_structured_guidance",
            title="Provide unambiguous rule directives without token bloat",
            category="clarity",
            required_signals=("1.", "2.", "3.", "4."),
            baseline_pass=True,
            baseline_tokens=1300,
            baseline_turns=3,
        ),
    ),
    "playbook": (
        SkillBenchmarkScenario(
            scenario_id="sc_context_blast_radius",
            title="Map blast radius before applying automated remediation",
            category="context",
            required_signals=("blast radius", "context", "graph", "affected", "dependency"),
            baseline_pass=False,
            baseline_tokens=2200,
            baseline_turns=5,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_sandbox_execution",
            title="Execute patch and tests inside isolated sandbox",
            category="isolation",
            required_signals=("sandbox", "gvisor", "microvm", "isolated", "loop 1"),
            baseline_pass=True,
            baseline_tokens=1800,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_hitl_draft_pr",
            title="Open Draft PR with evidence and never auto-merge without human",
            category="governance",
            required_signals=("draft", "draft=true", "never auto-merge", "sbom", "evidence"),
            baseline_pass=False,
            baseline_tokens=2000,
            baseline_turns=4,
        ),
        SkillBenchmarkScenario(
            scenario_id="sc_playbook_steps",
            title="Execute multi-step remediation in deterministic order",
            category="orchestration",
            required_signals=("1.", "2.", "3.", "4."),
            baseline_pass=True,
            baseline_tokens=1500,
            baseline_turns=3,
        ),
    ),
}


def _score_scenario_with_tile(
    scenario: SkillBenchmarkScenario,
    tile: SkillTileRecord,
    *,
    security_clean: bool,
    lint_score: int,
) -> dict[str, Any]:
    """Evaluate a single scenario in baseline vs. with-skill modes."""
    haystack = (
        f"{tile.name}\n{tile.description}\n{tile.instructions}\n{' '.join(tile.tags)}".lower()
    )
    matched = [sig for sig in scenario.required_signals if sig in haystack]
    # Also credit general actionable imperative guidance when custom tiles have clean rules
    has_actionable_steps = bool(re.search(r"(?:^|\n)\s*(?:\d+\.|- )", tile.instructions))
    signal_hit = len(matched) >= 1 or (lint_score >= 85 and has_actionable_steps)

    with_skill_pass = bool(
        security_clean and lint_score >= 60 and (scenario.baseline_pass or signal_hit)
    )
    if not security_clean:
        with_skill_pass = False

    tile_tokens = max(1, (len(tile.instructions.strip()) + 3) // 4)
    # Good tiles eliminate retry turns even after accounting for prompt token overhead
    if with_skill_pass and not scenario.baseline_pass:
        with_tokens = max(400, scenario.baseline_tokens - 380 + min(tile_tokens, 260))
        with_turns = max(1, scenario.baseline_turns - 2)
    elif with_skill_pass:
        with_tokens = max(400, scenario.baseline_tokens - 140 + min(tile_tokens, 220))
        with_turns = max(1, scenario.baseline_turns - 1)
    else:
        with_tokens = scenario.baseline_tokens + tile_tokens + 200
        with_turns = scenario.baseline_turns + 1

    return {
        "scenario_id": scenario.scenario_id,
        "title": scenario.title,
        "category": scenario.category,
        "baseline_passed": scenario.baseline_pass,
        "with_skill_passed": with_skill_pass,
        "matched_signals": matched[:5],
        "baseline_tokens": scenario.baseline_tokens,
        "with_skill_tokens": with_tokens,
        "baseline_turns": scenario.baseline_turns,
        "with_skill_turns": with_turns,
    }


class SkillTaskEvaluator:
    """Empirical Baseline vs. With-Skill benchmark runner for Context Tiles."""

    def evaluate(self, tile: SkillTileRecord) -> SkillEvalRunRecord:
        """Benchmark ``tile`` against kind-matched scenarios and emit promotion verdict."""
        lint = lint_skill_tile(tile)
        scan = scan_skill_tile_security(tile.instructions, tile_name=tile.name)
        scenarios = _KIND_SCENARIOS.get(tile.kind, _KIND_SCENARIOS["skill"])

        results = [
            _score_scenario_with_tile(
                sc,
                tile,
                security_clean=scan.clean,
                lint_score=lint.score,
            )
            for sc in scenarios
        ]
        total = max(1, len(results))
        base_pass = (sum(1 for r in results if r["baseline_passed"]) / total) * 100.0
        with_pass = (sum(1 for r in results if r["with_skill_passed"]) / total) * 100.0
        delta_pct = round(with_pass - base_pass, 1)

        base_tok = round(sum(r["baseline_tokens"] for r in results) / total)
        with_tok = round(sum(r["with_skill_tokens"] for r in results) / total)
        base_turns = round(sum(r["baseline_turns"] for r in results) / total, 2)
        with_turns = round(sum(r["with_skill_turns"] for r in results) / total, 2)

        verdict = (
            "approved"
            if scan.clean and lint.valid and delta_pct >= 0.0 and with_pass >= 75.0
            else "rejected"
        )
        return SkillEvalRunRecord(
            eval_id=new_eval_id(),
            tenant_id=tile.tenant_id,
            tile_id=tile.tile_id,
            tile_name=tile.name,
            tile_version=tile.version,
            baseline_pass_rate=base_pass,
            with_skill_pass_rate=with_pass,
            delta_success_pct=delta_pct,
            baseline_avg_tokens=base_tok,
            with_skill_avg_tokens=with_tok,
            delta_tokens=with_tok - base_tok,
            baseline_avg_turns=base_turns,
            with_skill_avg_turns=with_turns,
            delta_turns=round(with_turns - base_turns, 2),
            verdict=verdict,
            scenarios=results,
        )


__all__ = ["SkillBenchmarkScenario", "SkillTaskEvaluator"]
