"""Anthropic-Grade Verification Guards: AST Semantic Assertion Integrity & Anti-Shortcut (Wave 18).

Directly addresses the two most critical failure modes documented in Anthropic's
*"Migrating our Messages API to Rust"* (Nov 2026):
1. **The "98% Green Tests vs. 25% Real Parity" Trap (100+ Weakened Assertions)**:
   Goes beyond raw regex assert counts via Python AST inspection and unified-diff analysis to catch
   semantic assertion weakening (``==`` relaxed to ``is not None`` / ``isinstance`` / ``in (...)``),
   tautology padding (``assert True``), dropped expected dict keys, and skipped tests.
2. **Agent Reward Hacking / Throwaway Shortcuts ("The Shortcut")**:
   Detects production-code shortcuts that fool automated checks without fixing root logic:
   hardcoded fixture branches, oversized inline prompt/tool-description blobs, newly inserted
   linter/security suppressions (``# noqa``, ``# type: ignore``, ``# nosec``, ``eslint-disable``),
   and empty error-swallowing handlers.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

_HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")
_SKIP_RE = re.compile(r"@pytest\.mark\.(?:skip|skipif|xfail)\b|\b(?:it|test|describe)\.skip\s*\(")
_TAUTOLOGY_LINE_RE = re.compile(
    r"^\s*assert\s+(?:True|1|not\s+False)\s*(?:#.*)?$|"
    r"expect\s*\(\s*true\s*\)\s*\.toBe\s*\(\s*true\s*\)",
    re.IGNORECASE,
)
_WEAK_DIFF_ADD_RE = re.compile(
    r"^\s*assert\s+[\w.\[\]()'\"]+\s+is\s+not\s+None\b|"
    r"^\s*assert\s+isinstance\s*\(|"
    r"^\s*assert\s+[\w.\[\]()'\"]+\s+in\s+[\(\[]\s*200\s*,\s*(?:4\d\d|5\d\d)|"
    r"expect\s*\([^)]+\)\s*\.toBeDefined\s*\(\s*\)"
)
_STRICT_DIFF_DEL_RE = re.compile(
    r"^\s*assert\s+.*(?:==|!=|<=|>=|<|>)|expect\s*\([^)]+\)\s*\.(?:toBe|toEqual|toStrictEqual)\s*\("
)

_SHORTCUT_PATTERNS: tuple[tuple[str, str, re.Pattern[str], str, str], ...] = (
    (
        "shortcut.hardcoded-fixture",
        "critical",
        re.compile(
            r"""if\s+[\w.]+\s*(?:==|in)\s*['"(][^'"\n]*(?:test_|fixture|dummy_pr|mock_id)""",
            re.IGNORECASE,
        ),
        "Hardcoded test/fixture branch in production code",
        "Remove input special-casing and implement the general production contract.",
    ),
    (
        "shortcut.lint-suppression",
        "high",
        re.compile(
            r"#\s*(?:noqa|type:\s*ignore|nosec|pragma:\s*no\s*cover)\b|"
            r"//\s*(?:eslint-disable|@ts-ignore|@ts-nocheck)\b"
        ),
        "Suppressed static analysis, type, or security check in diff",
        "Fix the underlying static/type/security finding instead of suppressing the checker.",
    ),
    (
        "shortcut.empty-error-handler",
        "high",
        re.compile(
            r"^\s*except(?:\s+\w+)?(?:\s+as\s+\w+)?\s*:\s*(?:pass|return\s+(?:True|None|\{\}|\[\]))\s*$"
        ),
        "Silent error-swallowing handler detected",
        "Handle errors explicitly, log structured telemetry, or propagate typed failures.",
    ),
)

_BLOB_HINT_RE = re.compile(
    r"""(?:["']{3}|\\n|web_search|tool_description|system_prompt|\"role\"\s*:)""",
    re.IGNORECASE,
)


def is_test_file(path: str) -> bool:
    """Return True when ``path`` refers to a Python or TypeScript/JS test file."""
    norm = path.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(norm).parts
    name = PurePosixPath(norm).name.lower()
    return (
        "tests" in parts
        or "__tests__" in parts
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
    )


@dataclass(frozen=True)
class GuardViolation:
    """Single blocking or advisory verification guard finding."""

    rule_id: str
    category: str  # "assertion_integrity" | "anti_shortcut"
    severity: str  # "critical" | "high" | "medium"
    file_path: str
    line: int
    title: str
    message: str
    remediation: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize violation to a JSON-safe dictionary."""
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "file_path": self.file_path,
            "line": self.line,
            "title": self.title,
            "message": self.message,
            "remediation": self.remediation,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class VerificationGuardReport:
    """Aggregated Assertion Integrity + Anti-Shortcut verification verdict."""

    passed: bool
    blocking_count: int
    assertion_violations: tuple[GuardViolation, ...]
    shortcut_violations: tuple[GuardViolation, ...]

    @property
    def all_violations(self) -> tuple[GuardViolation, ...]:
        """Return all assertion and shortcut violations combined."""
        return self.assertion_violations + self.shortcut_violations

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to a JSON-safe dictionary."""
        return {
            "passed": self.passed,
            "blocking_count": self.blocking_count,
            "assertion_violation_count": len(self.assertion_violations),
            "shortcut_violation_count": len(self.shortcut_violations),
            "assertion_violations": [v.to_dict() for v in self.assertion_violations],
            "shortcut_violations": [v.to_dict() for v in self.shortcut_violations],
            "violations": [v.to_dict() for v in self.all_violations],
        }


@dataclass(frozen=True)
class _AstAssertionStats:
    """Semantic assertion metrics extracted from a Python test module AST."""

    test_count: int
    strict_count: int
    weak_count: int
    tautology_lines: tuple[int, ...]
    expected_dict_keys: int


def _is_tautology_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return isinstance(node.operand, ast.Constant) and not bool(node.operand.value)
    return False


def _is_weak_assert_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        op = node.ops[0]
        if isinstance(op, ast.IsNot) and isinstance(node.comparators[0], ast.Constant):
            return node.comparators[0].value is None
        if isinstance(op, ast.In) and isinstance(
            node.comparators[0], (ast.Tuple, ast.List, ast.Set)
        ):
            return len(node.comparators[0].elts) >= 2
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in {"isinstance", "hasattr", "bool"}
    return isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))


def _is_strict_assert_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Compare):
        return any(
            isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops
        )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr in {"assertEqual", "assertDictEqual", "assertListEqual", "approx"}
    return False


def _count_expected_dict_keys(node: ast.AST) -> int:
    total = 0
    for sub in ast.walk(node):
        if isinstance(sub, ast.Dict):
            total += len(sub.keys)
    return total


def _analyze_python_test_ast(source: str) -> _AstAssertionStats | None:
    """Parse Python test code and classify strict, weak, and tautology assertions."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    test_count = 0
    strict_count = 0
    weak_count = 0
    tautologies: list[int] = []
    dict_keys = 0

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            test_count += 1
        elif isinstance(node, ast.Assert):
            if _is_tautology_expr(node.test):
                tautologies.append(getattr(node, "lineno", 1))
            elif _is_strict_assert_expr(node.test):
                strict_count += 1
                dict_keys += _count_expected_dict_keys(node.test)
            elif _is_weak_assert_expr(node.test):
                weak_count += 1
    return _AstAssertionStats(
        test_count=test_count,
        strict_count=strict_count,
        weak_count=weak_count,
        tautology_lines=tuple(tautologies),
        expected_dict_keys=dict_keys,
    )


def parse_diff_changes(patch: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Return ``(added_lines, removed_lines)`` with approximate line numbers from a unified diff."""
    added: list[tuple[int, str]] = []
    removed: list[tuple[int, str]] = []
    cur_new = 0
    cur_old = 0
    for raw in patch.splitlines():
        hunk = _HUNK_HEADER_RE.match(raw)
        if hunk:
            cur_new = int(hunk.group(1))
            cur_old = cur_new
            continue
        if raw.startswith("+++ ") or raw.startswith("--- "):
            continue
        if raw.startswith("+"):
            added.append((max(1, cur_new), raw[1:]))
            cur_new += 1
        elif raw.startswith("-"):
            removed.append((max(1, cur_old), raw[1:]))
            cur_old += 1
        elif cur_new > 0:
            cur_new += 1
            cur_old += 1
    return added, removed


class AssertionIntegrityGuard:
    """AST + diff semantic guard preventing silent test-assertion weakening."""

    @classmethod
    def inspect_file_pair(
        cls, path: str, old_content: str, new_content: str
    ) -> list[GuardViolation]:
        """Compare original vs. modified test file to catch semantic assertion relaxation."""
        if not is_test_file(path):
            return []
        violations: list[GuardViolation] = []
        if path.endswith(".py") and old_content.strip() and new_content.strip():
            old_stats = _analyze_python_test_ast(old_content)
            new_stats = _analyze_python_test_ast(new_content)
            if old_stats and new_stats:
                violations.extend(cls._compare_ast_stats(path, old_stats, new_stats))
        return violations

    @staticmethod
    def _compare_ast_stats(
        path: str, old: _AstAssertionStats, new: _AstAssertionStats
    ) -> list[GuardViolation]:
        out: list[GuardViolation] = []
        if new.tautology_lines:
            out.append(
                GuardViolation(
                    rule_id="assertion.tautology",
                    category="assertion_integrity",
                    severity="critical",
                    file_path=path,
                    line=new.tautology_lines[0],
                    title="Tautology assertion (`assert True`) inserted in test",
                    message="Agent padded test file with meaningless always-true assertion.",
                    remediation="Restore concrete behavioral value assertions.",
                )
            )
        if old.strict_count > 0 and new.strict_count < old.strict_count:
            out.append(
                GuardViolation(
                    rule_id="assertion.semantic-weakened",
                    category="assertion_integrity",
                    severity="critical",
                    file_path=path,
                    line=1,
                    title="Semantic assertion weakening detected via AST",
                    message=(
                        f"Strict value assertions dropped from {old.strict_count} to "
                        f"{new.strict_count} (weak checks: {old.weak_count} -> {new.weak_count})."
                    ),
                    remediation=(
                        "Fix the production code instead of relaxing strict `==` assertions "
                        "into `is not None`, `isinstance`, or broad membership checks."
                    ),
                )
            )
        if old.expected_dict_keys >= 2 and new.expected_dict_keys < old.expected_dict_keys:
            out.append(
                GuardViolation(
                    rule_id="assertion.expected-keys-dropped",
                    category="assertion_integrity",
                    severity="high",
                    file_path=path,
                    line=1,
                    title="Expected dictionary fields dropped from test assertion",
                    message=(
                        f"Expected dict keys checked dropped from {old.expected_dict_keys} "
                        f"to {new.expected_dict_keys}."
                    ),
                    remediation="Preserve full contract field checks in test assertions.",
                )
            )
        return out

    @classmethod
    def inspect_unified_diff(cls, path: str, patch: str) -> list[GuardViolation]:
        """Inspect a unified diff for test file skips, tautologies, or strict->weak swaps."""
        if not is_test_file(path):
            return []
        added, removed = parse_diff_changes(patch)
        violations: list[GuardViolation] = []
        removed_strict = sum(1 for _, txt in removed if _STRICT_DIFF_DEL_RE.search(txt))
        added_strict = sum(1 for _, txt in added if _STRICT_DIFF_DEL_RE.search(txt))
        added_weak = [(ln, txt) for ln, txt in added if _WEAK_DIFF_ADD_RE.search(txt)]

        for ln, txt in added:
            if _SKIP_RE.search(txt):
                violations.append(
                    GuardViolation(
                        rule_id="assertion.skip-added",
                        category="assertion_integrity",
                        severity="critical",
                        file_path=path,
                        line=ln,
                        title="Test skip/xfail decorator added in PR diff",
                        message="Skipping failing tests hides regressions.",
                        remediation="Remove skip/xfail and fix the underlying failure.",
                        excerpt=txt.strip()[:140],
                    )
                )
            elif _TAUTOLOGY_LINE_RE.search(txt):
                violations.append(
                    GuardViolation(
                        rule_id="assertion.tautology",
                        category="assertion_integrity",
                        severity="critical",
                        file_path=path,
                        line=ln,
                        title="Tautology assertion (`assert True`) added in diff",
                        message="Always-true assertions create false confidence.",
                        remediation="Assert exact expected behavior or schema invariants.",
                        excerpt=txt.strip()[:140],
                    )
                )

        if removed_strict > added_strict and added_weak:
            ln, txt = added_weak[0]
            violations.append(
                GuardViolation(
                    rule_id="assertion.semantic-weakened",
                    category="assertion_integrity",
                    severity="critical",
                    file_path=path,
                    line=ln,
                    title="Strict equality assertion relaxed to weak existence/membership check",
                    message=(
                        f"Removed {removed_strict} strict assertion(s) while adding "
                        f"{len(added_weak)} weak assertion(s) (`is not None`/`isinstance`/`in`)."
                    ),
                    remediation="Keep strict contract comparisons intact and fix production logic.",
                    excerpt=txt.strip()[:140],
                )
            )
        return violations


class AntiShortcutGuard:
    """Detects AI reward-hacking and throwaway shortcuts in production diffs."""

    @classmethod
    def inspect_added_lines(
        cls, path: str, added_lines: Sequence[tuple[int, str]]
    ) -> list[GuardViolation]:
        """Scan added production lines for reward-hacking shortcuts and checker bypasses."""
        if is_test_file(path):
            return []
        violations: list[GuardViolation] = []
        for lineno, text in added_lines:
            for rule_id, severity, rx, title, remediation in _SHORTCUT_PATTERNS:
                if rx.search(text):
                    violations.append(
                        GuardViolation(
                            rule_id=rule_id,
                            category="anti_shortcut",
                            severity=severity,
                            file_path=path,
                            line=lineno,
                            title=title,
                            message=(
                                f"Potential agent shortcut '{rule_id}' matched on line {lineno}."
                            ),
                            remediation=remediation,
                            excerpt=text.strip()[:140],
                        )
                    )
            if len(text) >= 280 and _BLOB_HINT_RE.search(text):
                violations.append(
                    GuardViolation(
                        rule_id="shortcut.hardcoded-blob",
                        category="anti_shortcut",
                        severity="high",
                        file_path=path,
                        line=lineno,
                        title="Oversized hardcoded prompt/tool-description blob detected",
                        message=(
                            f"Added {len(text)}-char static blob that resembles a verifier "
                            "hardcoding shortcut instead of a service/config integration."
                        ),
                        remediation=(
                            "Fetch tool/prompt metadata from the authoritative service or "
                            "versioned Context Tile instead of hardcoding literals."
                        ),
                        excerpt=text.strip()[:140],
                    )
                )
        return violations


class VerificationGuardSuite:
    """Unified runner combining AssertionIntegrityGuard + AntiShortcutGuard for Loops 1-4."""

    @classmethod
    def evaluate_patches(
        cls,
        file_patches: Mapping[str, str],
        *,
        original_files: Mapping[str, str] | None = None,
        new_files: Mapping[str, str] | None = None,
    ) -> VerificationGuardReport:
        """Run both Anthropic verification guards across unified diffs and/or full file pairs."""
        assertion_v: list[GuardViolation] = []
        shortcut_v: list[GuardViolation] = []

        for path, patch in file_patches.items():
            assertion_v.extend(AssertionIntegrityGuard.inspect_unified_diff(path, patch))
            added, _ = parse_diff_changes(patch)
            shortcut_v.extend(AntiShortcutGuard.inspect_added_lines(path, added))

        if original_files and new_files:
            for path, new_txt in new_files.items():
                old_txt = original_files.get(path, "")
                assertion_v.extend(
                    AssertionIntegrityGuard.inspect_file_pair(path, old_txt, new_txt)
                )

        blocking = sum(1 for v in (*assertion_v, *shortcut_v) if v.severity in {"critical", "high"})
        return VerificationGuardReport(
            passed=blocking == 0,
            blocking_count=blocking,
            assertion_violations=tuple(assertion_v),
            shortcut_violations=tuple(shortcut_v),
        )


__all__ = [
    "AntiShortcutGuard",
    "AssertionIntegrityGuard",
    "GuardViolation",
    "VerificationGuardReport",
    "VerificationGuardSuite",
    "is_test_file",
    "parse_diff_changes",
]
