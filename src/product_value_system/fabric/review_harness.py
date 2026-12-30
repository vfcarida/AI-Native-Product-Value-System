"""Loop 3 — Lightweight Read-Only AI Review Harness (W10-05 / Uber Slide 18).

Implements a strict read-only 5-tool harness (``Read``, ``Grep``, ``CodeSearch``,
``LoadSkill``, ``SubmitFindings`` — zero shell, zero file writes, zero git
checkout) running 3 progressive stages (General -> Global Skills -> Team Skills),
filtering strictly to **changed lines** parsed from unified diffs, ordering by
severity without fake numeric confidence scores, and recording developer
``up``/``down`` feedback to prune noisy rules.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from product_value_system.fabric.config_as_code import (
    FactoryConfigLoader,
    FactoryRepoConfig,
    ResolvedFactoryContext,
)
from product_value_system.security.secret_detector import HybridSecretDetector

SEVERITY_ORDER: dict[str, int] = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

SPECIALIZED_REVIEW_ROLES: tuple[str, ...] = (
    "root_cause",
    "simplicity_anti_overengineering",
    "blast_radius",
)

_HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")

_BUILTIN_GENERAL_CHECKS: tuple[tuple[str, str, re.Pattern[str], str, str], ...] = (
    (
        "general.dynamic-exec",
        "critical",
        re.compile(r"\b(?:eval|exec)\s*\("),
        "Unsafe dynamic code execution",
        "Replace eval()/exec() with ast.literal_eval() or an explicit dispatch table.",
    ),
    (
        "general.shell-injection",
        "critical",
        re.compile(r"subprocess\.\w+\([^)]*shell\s*=\s*True"),
        "Subprocess invocation with shell=True",
        "Pass an argv list with shell=False to prevent shell command injection.",
    ),
    (
        "general.unsafe-yaml",
        "high",
        re.compile(r"\byaml\.load\s*\((?![^)]*Loader\s*=\s*(?:yaml\.)?SafeLoader)"),
        "Unsafe yaml.load() without SafeLoader",
        "Use yaml.safe_load() instead of yaml.load().",
    ),
    (
        "general.bare-except",
        "medium",
        re.compile(r"^\s*except\s*:\s*$"),
        "Bare except clause masks system exceptions",
        "Catch specific exception classes (e.g., ValueError, OSError) instead of bare except.",
    ),
    (
        "general.sql-fstring",
        "high",
        re.compile(r"(?i)execute\(\s*f['\"].*(?:select|insert|update|delete)\b"),
        "Possible SQL injection via formatted string query",
        "Use parameterized SQL placeholders instead of f-strings.",
    ),
)

ExternalReviewerFn = Callable[
    [dict[str, str], ResolvedFactoryContext, "ReadOnlyCodeToolBox"],
    Awaitable[list["ReviewHarnessFinding"]],
]


@dataclass(frozen=True)
class ReviewHarnessBudget:
    """Time and tool-call guardrails for bounded review harness execution."""

    max_duration_seconds: float = 480.0
    max_tool_calls: int = 25
    wrap_up_ratio: float = 0.8

    def should_wrap_up(self, elapsed_seconds: float, tool_calls: int) -> bool:
        """Return ``True`` when the harness reaches 80% of its time or call budget."""
        time_limit = self.max_duration_seconds * self.wrap_up_ratio
        call_limit = max(1, int(self.max_tool_calls * self.wrap_up_ratio))
        return elapsed_seconds >= time_limit or tool_calls >= call_limit

    def is_exhausted(self, elapsed_seconds: float, tool_calls: int) -> bool:
        """Return ``True`` when hard time or tool-call ceiling has been reached."""
        return elapsed_seconds >= self.max_duration_seconds or tool_calls >= self.max_tool_calls


@dataclass(frozen=True)
class ReviewHarnessFinding:
    """Severity-ordered code review finding (intentionally omits fake confidence scores)."""

    finding_id: str
    stage: str
    rule_id: str
    severity: str
    file_path: str
    line: int
    title: str
    message: str
    remediation: str = ""
    code_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize finding without any synthetic numeric confidence field."""
        return {
            "finding_id": self.finding_id,
            "stage": self.stage,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "file_path": self.file_path,
            "line": self.line,
            "title": self.title,
            "message": self.message,
            "remediation": self.remediation,
            "code_excerpt": self.code_excerpt,
        }


@dataclass(frozen=True)
class ReviewFeedbackRecord:
    """Developer ``up``/``down`` vote recorded against a review finding/rule."""

    finding_id: str
    rule_id: str
    vote: str
    reviewer_id: str
    comment: str = ""
    recorded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize feedback record to a JSON-safe dictionary."""
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "vote": self.vote,
            "reviewer_id": self.reviewer_id,
            "comment": self.comment,
            "recorded_at": self.recorded_at,
        }


@dataclass(frozen=True)
class ReviewHarnessReport:
    """Structured output of a 3-stage Read-Only AI Review Harness execution."""

    repo: str
    pr_number: int
    commit_sha: str
    stages_executed: tuple[str, ...]
    findings: tuple[ReviewHarnessFinding, ...]
    dropped_out_of_diff_count: int
    tool_calls_used: int
    duration_ms: float
    wrapped_up_early: bool = False
    skills_loaded: tuple[str, ...] = ()

    @property
    def blocking_count(self) -> int:
        """Return count of ``critical`` or ``high`` severity findings."""
        return sum(1 for f in self.findings if f.severity in {"critical", "high"})

    def to_dict(self) -> dict[str, Any]:
        """Serialize full review report to a JSON-safe dictionary."""
        return {
            "repo": self.repo,
            "pr_number": self.pr_number,
            "commit_sha": self.commit_sha,
            "stages_executed": list(self.stages_executed),
            "total_findings": len(self.findings),
            "blocking_findings": self.blocking_count,
            "dropped_out_of_diff_count": self.dropped_out_of_diff_count,
            "tool_calls_used": self.tool_calls_used,
            "duration_ms": round(self.duration_ms, 2),
            "wrapped_up_early": self.wrapped_up_early,
            "skills_loaded": list(self.skills_loaded),
            "findings": [f.to_dict() for f in self.findings],
        }


class ReadOnlyCodeToolBox:
    """Strictly 5-tool read-only toolbox (no shell, no writes, no git checkout)."""

    ALLOWED_TOOLS: frozenset[str] = frozenset(
        {"Read", "Grep", "CodeSearch", "LoadSkill", "SubmitFindings"}
    )

    def __init__(
        self,
        repo_root: Path | str,
        *,
        repo_config: FactoryRepoConfig | None = None,
        budget: ReviewHarnessBudget | None = None,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.repo_config = repo_config
        self.budget = budget or ReviewHarnessBudget()
        self.tool_calls_used = 0
        self.submitted_findings: list[ReviewHarnessFinding] = []
        self._started_at = time.monotonic()

    def _consume_budget(self, tool_name: str) -> None:
        if tool_name not in self.ALLOWED_TOOLS:
            raise PermissionError(
                f"Tool '{tool_name}' is forbidden in ReadOnlyCodeToolBox; "
                f"allowed={sorted(self.ALLOWED_TOOLS)}"
            )
        elapsed = time.monotonic() - self._started_at
        if self.budget.is_exhausted(elapsed, self.tool_calls_used):
            raise RuntimeError("ReviewHarnessBudget exhausted")
        self.tool_calls_used += 1

    def _safe_path(self, rel_path: str) -> Path:
        norm = rel_path.replace("\\", "/")
        if norm.startswith("/") or ".." in PurePosixPath(norm).parts:
            raise PermissionError(f"Path traversal denied: '{rel_path}'")
        candidate = (self.repo_root / norm).resolve()
        try:
            candidate.relative_to(self.repo_root)
        except ValueError as exc:
            raise PermissionError(f"Path escapes repository root: '{rel_path}'") from exc
        return candidate

    def invoke(self, tool_name: str, **kwargs: Any) -> Any:
        """Dispatch one of the 5 allowed read-only tools and reject everything else."""
        self._consume_budget(tool_name)
        if tool_name == "Read":
            return self._tool_read(
                str(kwargs.get("path", "")),
                start_line=int(kwargs.get("start_line", 1)),
                end_line=int(kwargs.get("end_line", 200)),
            )
        if tool_name == "Grep":
            return self._tool_grep(
                str(kwargs.get("pattern", "")),
                glob=str(kwargs.get("glob", "*.py")),
            )
        if tool_name == "CodeSearch":
            return self._tool_code_search(str(kwargs.get("query", "")))
        if tool_name == "LoadSkill":
            return self._tool_load_skill(str(kwargs.get("skill_name", "")))
        return self._tool_submit_findings(kwargs.get("findings") or [])

    def _tool_read(self, rel_path: str, *, start_line: int, end_line: int) -> str:
        target = self._safe_path(rel_path)
        if not target.is_file():
            return ""
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        lo = max(0, start_line - 1)
        hi = min(len(lines), max(lo, end_line))
        return "\n".join(f"{idx}: {text}" for idx, text in enumerate(lines[lo:hi], start=lo + 1))

    def _tool_grep(self, pattern: str, *, glob: str) -> list[dict[str, Any]]:
        if not pattern:
            return []
        rx = re.compile(pattern)
        matches: list[dict[str, Any]] = []
        for path in sorted(self.repo_root.rglob(glob)):
            if not path.is_file() or any(p.startswith(".") for p in path.parts):
                continue
            rel = path.relative_to(self.repo_root).as_posix()
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1
            ):
                if rx.search(line):
                    matches.append({"file": rel, "line": lineno, "text": line.strip()[:160]})
                    if len(matches) >= 50:
                        return matches
        return matches

    def _tool_code_search(self, query: str) -> list[str]:
        tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{3,}", query)]
        if not tokens:
            return []
        hits: list[str] = []
        for path in sorted(self.repo_root.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx", ".md", ".yaml"}:
                continue
            rel = path.relative_to(self.repo_root).as_posix()
            if any(part.startswith(".") and part != ".pvs" for part in PurePosixPath(rel).parts):
                continue
            text = (rel + " " + path.read_text(encoding="utf-8", errors="ignore")[:2000]).lower()
            if any(tok in text for tok in tokens):
                hits.append(rel)
                if len(hits) >= 25:
                    break
        return hits

    def _tool_load_skill(self, skill_name: str) -> str:
        if self.repo_config is None:
            return ""
        for skill in self.repo_config.skills:
            if skill.name.lower() == skill_name.strip().lower():
                return skill.instructions
        return ""

    def _tool_submit_findings(self, findings: Sequence[ReviewHarnessFinding]) -> int:
        self.submitted_findings.extend(findings)
        return len(self.submitted_findings)


def parse_unified_diff_added_lines(patch: str) -> list[tuple[int, str]]:
    """Extract ``(new_line_number, line_text)`` pairs strictly from added hunk lines."""
    added: list[tuple[int, str]] = []
    current_line = 0
    in_hunk = False
    for raw in patch.splitlines():
        hunk_match = _HUNK_HEADER_RE.match(raw)
        if hunk_match:
            current_line = int(hunk_match.group(1))
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            added.append((current_line, raw[1:]))
            current_line += 1
        elif raw.startswith("-"):
            continue
        else:
            current_line += 1
    return added


def _finding_id(rule_id: str, file_path: str, line: int) -> str:
    digest = hashlib.sha256(f"{rule_id}:{file_path}:{line}".encode()).hexdigest()[:12]
    return f"rf_{digest}"


class ReadOnlyReviewHarness:
    """Three-stage changed-lines-only PR review harness with feedback tracking."""

    def __init__(
        self,
        *,
        config_loader: FactoryConfigLoader | None = None,
        budget: ReviewHarnessBudget | None = None,
        external_reviewer: ExternalReviewerFn | None = None,
        tricorder_fp_threshold: float = 0.10,
        tricorder_min_samples: int = 10,
    ) -> None:
        self.config_loader = config_loader or FactoryConfigLoader()
        self.budget = budget or ReviewHarnessBudget()
        self.external_reviewer = external_reviewer
        self.tricorder_fp_threshold = float(tricorder_fp_threshold)
        self.tricorder_min_samples = max(2, int(tricorder_min_samples))
        self._secret_detector = HybridSecretDetector(use_ml=False)
        self._feedback: list[ReviewFeedbackRecord] = []

    @staticmethod
    def verify_cross_family_independence(
        generator_model_family: str,
        reviewer_model_family: str,
        *,
        isolated_reviewer_identity: str = "",
    ) -> tuple[bool, str]:
        """Verify reviewer uses a distinct model family (or isolated agent identity)."""
        gen = generator_model_family.strip().lower()
        rev = reviewer_model_family.strip().lower()
        if gen and rev and gen != rev:
            return True, f"Cross-family independent review verified ({gen} vs {rev})"
        if isolated_reviewer_identity.strip():
            return (
                True,
                f"Isolated reviewer identity '{isolated_reviewer_identity}' verified",
            )
        return (
            False,
            f"Same-family reviewer ({gen or 'unknown'}) shares blind spots with generator; "
            "use a distinct model family or isolated reviewer identity",
        )

    @staticmethod
    def adversarial_self_check(
        findings: Sequence[ReviewHarnessFinding],
        added_by_file: dict[str, list[tuple[int, str]]],
    ) -> list[ReviewHarnessFinding]:
        """Filter candidate findings lacking grounded line/content support pre-comment."""
        verified: list[ReviewHarnessFinding] = []
        line_map: dict[tuple[str, int], str] = {
            (path, ln): txt for path, lines in added_by_file.items() for ln, txt in lines
        }
        for item in findings:
            src_line = line_map.get((item.file_path, item.line))
            if src_line is None or not src_line.strip():
                continue
            if item.title.strip() and item.message.strip():
                verified.append(item)
        return verified

    def tricorder_disabled_rules(self) -> set[str]:
        """Return rule IDs auto-disabled for exceeding Tricorder effective FP threshold."""
        summary = self.feedback_summary()
        return set(summary.get("tricorder_auto_disabled_rules", []))

    async def review_pr(
        self,
        *,
        repo: str,
        pr_number: int,
        commit_sha: str,
        file_patches: dict[str, str],
        repo_root: Path | str | None = None,
    ) -> ReviewHarnessReport:
        """Run General -> Global Skills -> Team Skills review on changed PR lines only."""
        started = time.perf_counter()
        root = Path(repo_root).resolve() if repo_root is not None else Path.cwd()
        repo_cfg = self.config_loader.load(root)
        changed_paths = sorted(file_patches.keys())
        resolved = repo_cfg.resolve_for_paths(changed_paths)
        toolbox = ReadOnlyCodeToolBox(root, repo_config=repo_cfg, budget=self.budget)

        added_by_file: dict[str, list[tuple[int, str]]] = {
            path: parse_unified_diff_added_lines(patch) for path, patch in file_patches.items()
        }
        changed_line_index: dict[str, set[int]] = {
            path: {ln for ln, _ in lines} for path, lines in added_by_file.items()
        }

        raw_findings: list[ReviewHarnessFinding] = []
        stages_executed: list[str] = []
        skills_loaded: list[str] = []
        wrapped_up = False

        # Stage 1: General Review + Wave 18 Anthropic Anti-Shortcut & AST Assertion Guards
        stages_executed.append("general")
        raw_findings.extend(self._run_stage_general(added_by_file))
        raw_findings.extend(self._run_stage_verification_guards(file_patches))
        if self.external_reviewer is not None:
            raw_findings.extend(await self.external_reviewer(file_patches, resolved, toolbox))

        # Stage 2: Global Skills (LoadSkill via ReadOnlyCodeToolBox)
        if not self._should_wrap_up(started, toolbox):
            stages_executed.append("global_skills")
            skill_findings, loaded = self._run_stage_global_skills(
                added_by_file, resolved, toolbox
            )
            raw_findings.extend(skill_findings)
            skills_loaded.extend(loaded)
        else:
            wrapped_up = True

        # Stage 3: Team Skills & .pvs/review-rules.yaml
        if not wrapped_up and not self._should_wrap_up(started, toolbox):
            stages_executed.append("team_skills")
            raw_findings.extend(self._run_stage_team_rules(added_by_file, resolved))
        elif not wrapped_up:
            wrapped_up = True

        disabled_rules = self.tricorder_disabled_rules()
        active_raw = [f for f in raw_findings if f.rule_id not in disabled_rules]
        filtered, dropped = self._filter_changed_lines_and_dedupe(
            active_raw, changed_line_index
        )
        filtered = self.adversarial_self_check(filtered, added_by_file)
        ordered = tuple(
            sorted(
                filtered,
                key=lambda f: (
                    SEVERITY_ORDER.get(f.severity.lower(), 99),
                    f.file_path,
                    f.line,
                    f.rule_id,
                ),
            )
        )
        if ordered and not self.budget.is_exhausted(
            time.perf_counter() - started, toolbox.tool_calls_used
        ):
            toolbox.invoke("SubmitFindings", findings=ordered)

        return ReviewHarnessReport(
            repo=repo,
            pr_number=pr_number,
            commit_sha=commit_sha,
            stages_executed=tuple(stages_executed),
            findings=ordered,
            dropped_out_of_diff_count=dropped,
            tool_calls_used=toolbox.tool_calls_used,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            wrapped_up_early=wrapped_up,
            skills_loaded=tuple(skills_loaded),
        )

    def _should_wrap_up(self, started: float, toolbox: ReadOnlyCodeToolBox) -> bool:
        return self.budget.should_wrap_up(time.perf_counter() - started, toolbox.tool_calls_used)

    def _run_stage_general(
        self, added_by_file: dict[str, list[tuple[int, str]]]
    ) -> list[ReviewHarnessFinding]:
        findings: list[ReviewHarnessFinding] = []
        for path, lines in added_by_file.items():
            for lineno, text in lines:
                for rule_id, severity, rx, title, remediation in _BUILTIN_GENERAL_CHECKS:
                    if rx.search(text):
                        findings.append(
                            ReviewHarnessFinding(
                                finding_id=_finding_id(rule_id, path, lineno),
                                stage="general",
                                rule_id=rule_id,
                                severity=severity,
                                file_path=path,
                                line=lineno,
                                title=title,
                                message=f"{title} detected on changed line {lineno}.",
                                remediation=remediation,
                                code_excerpt=text.strip()[:160],
                            )
                        )
                if self._secret_detector.detect(text):
                    findings.append(
                        ReviewHarnessFinding(
                            finding_id=_finding_id("general.hardcoded-secret", path, lineno),
                            stage="general",
                            rule_id="general.hardcoded-secret",
                            severity="critical",
                            file_path=path,
                            line=lineno,
                            title="Potential hardcoded secret in diff",
                            message="Sensitive credential pattern matched on added line.",
                            remediation=(
                                "Move secrets to environment variables or AWS Secrets Manager."
                            ),
                            code_excerpt="[REDACTED]",
                        )
                    )
        return findings

    @staticmethod
    def _run_stage_verification_guards(
        file_patches: dict[str, str],
    ) -> list[ReviewHarnessFinding]:
        """Run Anthropic Assertion Integrity & Anti-Shortcut guards on PR diffs."""
        from product_value_system.fabric.verification_guards import VerificationGuardSuite

        report = VerificationGuardSuite.evaluate_patches(file_patches)
        return [
            ReviewHarnessFinding(
                finding_id=_finding_id(v.rule_id, v.file_path, v.line),
                stage="general",
                rule_id=v.rule_id,
                severity=v.severity,
                file_path=v.file_path,
                line=v.line,
                title=v.title,
                message=v.message,
                remediation=v.remediation,
                code_excerpt=v.excerpt,
            )
            for v in report.all_violations
        ]

    def _run_stage_global_skills(
        self,
        added_by_file: dict[str, list[tuple[int, str]]],
        resolved: ResolvedFactoryContext,
        toolbox: ReadOnlyCodeToolBox,
    ) -> tuple[list[ReviewHarnessFinding], list[str]]:
        findings: list[ReviewHarnessFinding] = []
        loaded: list[str] = []
        for skill in resolved.skills:
            body = str(toolbox.invoke("LoadSkill", skill_name=skill.name))
            loaded.append(skill.name)
            forbidden = re.findall(r"(?im)^forbid_pattern:\s*(.+)$", body)
            for raw_rx in forbidden:
                rx = re.compile(raw_rx.strip())
                for path, lines in added_by_file.items():
                    for lineno, text in lines:
                        if rx.search(text):
                            rid = f"skill.{skill.name}"
                            findings.append(
                                ReviewHarnessFinding(
                                    finding_id=_finding_id(rid, path, lineno),
                                    stage="global_skills",
                                    rule_id=rid,
                                    severity="high",
                                    file_path=path,
                                    line=lineno,
                                    title=f"Skill '{skill.name}' policy violation",
                                    message=(
                                        skill.description
                                        or f"Matched forbidden pattern {raw_rx}"
                                    ),
                                    remediation=f"Review skill '{skill.name}' guidance.",
                                    code_excerpt=text.strip()[:160],
                                )
                            )
        return findings, loaded

    def _run_stage_team_rules(
        self,
        added_by_file: dict[str, list[tuple[int, str]]],
        resolved: ResolvedFactoryContext,
    ) -> list[ReviewHarnessFinding]:
        findings: list[ReviewHarnessFinding] = []
        for rule in resolved.review_rules:
            if not rule.pattern:
                continue
            rx = re.compile(rule.pattern)
            for path, lines in added_by_file.items():
                for lineno, text in lines:
                    if rx.search(text):
                        findings.append(
                            ReviewHarnessFinding(
                                finding_id=_finding_id(rule.rule_id, path, lineno),
                                stage="team_skills",
                                rule_id=rule.rule_id,
                                severity=rule.severity.lower(),
                                file_path=path,
                                line=lineno,
                                title=rule.title or f"Team review rule '{rule.rule_id}'",
                                message=(
                                    rule.guidance
                                    or f"Matched team rule pattern '{rule.pattern}'."
                                ),
                                remediation=rule.guidance,
                                code_excerpt=text.strip()[:160],
                            )
                        )
        return findings

    @staticmethod
    def _filter_changed_lines_and_dedupe(
        raw_findings: Sequence[ReviewHarnessFinding],
        changed_line_index: dict[str, set[int]],
    ) -> tuple[list[ReviewHarnessFinding], int]:
        kept: list[ReviewHarnessFinding] = []
        seen: set[tuple[str, str, int]] = set()
        dropped = 0
        for item in raw_findings:
            allowed_lines = changed_line_index.get(item.file_path, set())
            if item.line not in allowed_lines:
                dropped += 1
                continue
            dedupe_key = (item.rule_id, item.file_path, item.line)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            kept.append(item)
        return kept, dropped

    def record_feedback(
        self,
        *,
        finding_id: str,
        rule_id: str,
        vote: str,
        reviewer_id: str,
        comment: str = "",
    ) -> ReviewFeedbackRecord:
        """Record developer ``up``, ``down``, or ``ignored`` feedback on a review finding."""
        normalized = vote.strip().lower()
        if normalized not in {"up", "down", "ignored"}:
            raise ValueError("Feedback vote must be 'up', 'down', or 'ignored'")
        rec = ReviewFeedbackRecord(
            finding_id=finding_id,
            rule_id=rule_id,
            vote=normalized,
            reviewer_id=reviewer_id,
            comment=comment,
        )
        self._feedback.append(rec)
        return rec

    def feedback_summary(self) -> dict[str, Any]:
        """Aggregate feedback per rule and flag Tricorder (<10% effective FP) auto-disables."""
        by_rule: dict[str, dict[str, int]] = {}
        for rec in self._feedback:
            bucket = by_rule.setdefault(rec.rule_id, {"up": 0, "down": 0, "ignored": 0})
            bucket[rec.vote] += 1

        rules_report: dict[str, dict[str, Any]] = {}
        prune_candidates: list[str] = []
        tricorder_disabled: list[str] = []
        total_votes = len(self._feedback)
        total_fp = 0
        for rule_id, counts in sorted(by_rule.items()):
            total = counts["up"] + counts["down"] + counts["ignored"]
            down_ratio = counts["down"] / total if total else 0.0
            fp_count = counts["down"] + counts["ignored"]
            total_fp += fp_count
            effective_fp = fp_count / total if total else 0.0
            should_prune = total >= 2 and down_ratio > 0.5
            auto_disabled = (
                total >= self.tricorder_min_samples
                and effective_fp > self.tricorder_fp_threshold
            )
            if should_prune:
                prune_candidates.append(rule_id)
            if auto_disabled:
                tricorder_disabled.append(rule_id)
            rules_report[rule_id] = {
                "up": counts["up"],
                "down": counts["down"],
                "ignored": counts["ignored"],
                "total": total,
                "down_ratio": round(down_ratio, 3),
                "effective_fp_rate": round(effective_fp, 3),
                "prune_candidate": should_prune,
                "tricorder_auto_disabled": auto_disabled,
            }
        overall_fp = (total_fp / total_votes) if total_votes else 0.0
        return {
            "total_votes": total_votes,
            "overall_effective_fp_rate": round(overall_fp, 4),
            "tricorder_fp_threshold": self.tricorder_fp_threshold,
            "rules": rules_report,
            "prune_candidates": prune_candidates,
            "tricorder_auto_disabled_rules": tricorder_disabled,
        }


__all__ = [
    "ExternalReviewerFn",
    "ReadOnlyCodeToolBox",
    "ReadOnlyReviewHarness",
    "ReviewFeedbackRecord",
    "ReviewHarnessBudget",
    "ReviewHarnessFinding",
    "ReviewHarnessReport",
    "SEVERITY_ORDER",
    "SPECIALIZED_REVIEW_ROLES",
    "parse_unified_diff_added_lines",
]
