"""Loop 2 — Self-Healing CI Controller (W10-05 / Uber Slide 17).

Classifies CI failures to skip transient infrastructure flakes, selects a typed
remediation runbook, enforces strict safety invariants (never weaken/delete
tests, never overwrite human commits, max 2 automated attempts), and pushes
fixes only after independent green verification.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import PurePosixPath
from typing import Any

PatchGeneratorFn = Callable[[str, str, str, int], Awaitable[dict[str, str]]]
PatchVerifierFn = Callable[[dict[str, str]], Awaitable[tuple[bool, str]]]
PatchPushFn = Callable[[str, int, str, dict[str, str]], Awaitable[bool]]


class FailureCategory(str, Enum):
    """Typed CI failure taxonomy used to route or skip automated remediation."""

    INFRA_FLAKE = "infra_flake"
    LINT = "lint"
    TYPECHECK = "typecheck"
    TEST_FAILURE = "test_failure"
    FLAKY_TEST = "flaky_test"
    COVERAGE = "coverage"
    MERGE_CONFLICT = "merge_conflict"
    COMPILE_ERROR = "compile_error"
    UNKNOWN = "unknown"


_INFRA_FLAKE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)runner.*(lost communication|crashed|shutdown)"), "CI runner crash"),
    (re.compile(r"(?i)(502 bad gateway|503 service unavailable|504 gateway)"), "Upstream HTTP 5xx"),
    (
        re.compile(r"(?i)(connection reset by peer|timed out downloading|econnreset)"),
        "Network flake",
    ),
    (re.compile(r"(?i)(oom-?killed|exit code 137|cannot allocate memory)"), "Runner OOM kill"),
    (
        re.compile(r"(?i)(toomanyrequests|rate limit exceeded|429 too many)"),
        "Registry/API throttle",
    ),
)

_CATEGORY_PATTERNS: tuple[tuple[FailureCategory, re.Pattern[str], str], ...] = (
    (
        FailureCategory.MERGE_CONFLICT,
        re.compile(r"(?i)(merge conflict|<<<<<<<|=======|>>>>>>>)"),
        "Git merge conflict markers detected",
    ),
    (
        FailureCategory.TYPECHECK,
        re.compile(r"(?i)(mypy|pyright|error ts\d+|found \d+ errors? in \d+ source files)"),
        "Static typecheck error",
    ),
    (
        FailureCategory.LINT,
        re.compile(r"(?i)(ruff|flake8|eslint|prettier|would reformat|e501|f401)"),
        "Linter or formatting check failed",
    ),
    (
        FailureCategory.COVERAGE,
        re.compile(r"(?i)(fail-under|coverage.*below|total coverage.*<)"),
        "Test coverage threshold not met",
    ),
    (
        FailureCategory.FLAKY_TEST,
        re.compile(r"(?i)(flaky|intermittent|race condition|passed on rerun)"),
        "Non-deterministic / flaky test detected",
    ),
    (
        FailureCategory.COMPILE_ERROR,
        re.compile(r"(?i)(syntaxerror|indentationerror|modulenotfounderror|importerror)"),
        "Compilation or import failure",
    ),
    (
        FailureCategory.TEST_FAILURE,
        re.compile(r"(?i)(assertionerror|pytest.*failed|\d+ failed|fail\s+src/|fail\s+tests/)"),
        "Unit or integration test failure",
    ),
)

_RUNBOOKS: dict[FailureCategory, str] = {
    FailureCategory.INFRA_FLAKE: "Skip agent remediation; requeue CI runner job.",
    FailureCategory.LINT: (
        "Run deterministic formatter/linter autofix; fix remaining style errors "
        "without altering runtime semantics."
    ),
    FailureCategory.TYPECHECK: (
        "Add or narrow type annotations and handle None/Union guards cleanly; "
        "avoid blanket '# type: ignore'."
    ),
    FailureCategory.TEST_FAILURE: (
        "Fix root cause in production code; NEVER weaken, skip, or delete tests."
    ),
    FailureCategory.FLAKY_TEST: (
        "Eliminate non-determinism (freeze clocks, isolate temp dirs, remove sleeps)."
    ),
    FailureCategory.COVERAGE: (
        "Add targeted unit tests covering uncovered branches in changed files."
    ),
    FailureCategory.MERGE_CONFLICT: (
        "Resolve conflict markers preserving both base invariants and PR intent."
    ),
    FailureCategory.COMPILE_ERROR: (
        "Fix syntax error or missing import/symbol in affected module."
    ),
    FailureCategory.UNKNOWN: (
        "Inspect failure logs minimally; escalate to human if root cause is unclear."
    ),
}


class CIFailureClassifier:
    """Routes CI failure logs into typed categories, filtering out infra flakes."""

    @classmethod
    def classify(cls, log_text: str, *, check_name: str = "") -> tuple[FailureCategory, str]:
        """Classify CI failure text and return ``(FailureCategory, reason)``."""
        combined = f"{check_name}\n{log_text}".strip()
        for pattern, reason in _INFRA_FLAKE_PATTERNS:
            if pattern.search(combined):
                return FailureCategory.INFRA_FLAKE, reason
        for category, pattern, reason in _CATEGORY_PATTERNS:
            if pattern.search(combined):
                return category, reason
        return FailureCategory.UNKNOWN, "Unclassified CI failure"

    @classmethod
    def runbook_for(cls, category: FailureCategory) -> str:
        """Return the typed remediation runbook for ``category``."""
        return _RUNBOOKS.get(category, _RUNBOOKS[FailureCategory.UNKNOWN])


_TEST_FUNC_RE = re.compile(r"(?m)^\s*(?:async\s+)?def\s+test_\w+|^\s*(?:it|test)\s*\(")
_ASSERT_RE = re.compile(r"\bassert\b|\bexpect\s*\(")
_SKIP_WEAKEN_RE = re.compile(
    r"@pytest\.mark\.(?:skip|skipif|xfail)\b|\b(?:it|test|describe)\.skip\s*\("
)


class SelfHealingInvariants:
    """Hard safety invariants that every Self-Healing CI patch must satisfy."""

    MAX_AUTOFIX_ATTEMPTS = 2

    @staticmethod
    def is_test_path(path: str) -> bool:
        """Return ``True`` when ``path`` refers to a test file."""
        norm = path.replace("\\", "/").lstrip("/")
        parts = PurePosixPath(norm).parts
        name = PurePosixPath(norm).name.lower()
        return (
            "tests" in parts
            or "__tests__" in parts
            or name.startswith("test_")
            or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
        )

    @classmethod
    def detect_test_weakening(
        cls,
        path: str,
        old_content: str,
        new_content: str,
    ) -> list[str]:
        """Detect deleted/emptied tests, removed assertions, or newly skipped tests."""
        if not cls.is_test_path(path):
            return []
        violations: list[str] = []
        if old_content.strip() and not new_content.strip():
            violations.append(f"Forbidden test deletion/emptying in '{path}'")
            return violations

        old_tests = len(_TEST_FUNC_RE.findall(old_content))
        new_tests = len(_TEST_FUNC_RE.findall(new_content))
        if old_tests > 0 and new_tests < old_tests:
            violations.append(
                f"Forbidden test removal in '{path}' ({old_tests} -> {new_tests} tests)"
            )

        old_asserts = len(_ASSERT_RE.findall(old_content))
        new_asserts = len(_ASSERT_RE.findall(new_content))
        if old_asserts > 0 and new_asserts < old_asserts:
            violations.append(
                f"Forbidden assertion weakening in '{path}' "
                f"({old_asserts} -> {new_asserts} assertions)"
            )

        old_skips = len(_SKIP_WEAKEN_RE.findall(old_content))
        new_skips = len(_SKIP_WEAKEN_RE.findall(new_content))
        if new_skips > old_skips:
            violations.append(
                f"Forbidden skip/xfail decorator added to test file '{path}'"
            )

        # Wave 18 (Anthropic lesson): AST semantic assertion integrity check
        from product_value_system.fabric.verification_guards import AssertionIntegrityGuard

        for v in AssertionIntegrityGuard.inspect_file_pair(path, old_content, new_content):
            violations.append(f"[{v.rule_id}] {v.title}: {v.message}")
        return violations

    @classmethod
    def validate_patch(
        cls,
        proposed_files: dict[str, str],
        *,
        original_files: dict[str, str] | None = None,
        human_commit_authors: Sequence[str] = (),
        latest_commit_author: str = "",
        attempt_number: int = 1,
        max_attempts: int = MAX_AUTOFIX_ATTEMPTS,
    ) -> tuple[bool, list[str]]:
        """Validate a proposed CI auto-fix patch against all non-negotiable invariants."""
        violations: list[str] = []
        effective_cap = min(max(1, int(max_attempts)), cls.MAX_AUTOFIX_ATTEMPTS)
        if attempt_number > effective_cap:
            violations.append(
                f"Attempt {attempt_number} exceeds hard auto-fix cap ({effective_cap})"
            )

        normalized_humans = {a.strip().lower() for a in human_commit_authors if a.strip()}
        if latest_commit_author.strip().lower() in normalized_humans and normalized_humans:
            violations.append(
                f"Refusing to overwrite human commit by '{latest_commit_author}'"
            )

        if not proposed_files:
            violations.append("Proposed patch contains no file modifications")
            return False, violations

        originals = original_files or {}
        for rel_path, new_content in proposed_files.items():
            violations.extend(cls._validate_single_file(rel_path, new_content, originals))

        return len(violations) == 0, violations

    @classmethod
    def _validate_single_file(
        cls,
        rel_path: str,
        new_content: str,
        originals: dict[str, str],
    ) -> list[str]:
        """Validate path safety and test-preservation invariants for one file."""
        norm = rel_path.replace("\\", "/")
        if norm.startswith("/") or ".." in PurePosixPath(norm).parts:
            return [f"Unsafe path in proposed patch: '{rel_path}'"]
        old_content = originals.get(rel_path, originals.get(norm, ""))
        if not old_content and cls.is_test_path(norm) and not new_content.strip():
            return [f"Forbidden empty/deleted test file '{rel_path}'"]
        return cls.detect_test_weakening(norm, old_content, new_content)


@dataclass(frozen=True)
class SelfHealingAttemptResult:
    """Audit record for a single Self-Healing CI remediation attempt."""

    attempt: int
    patch_files: tuple[str, ...]
    invariants_passed: bool
    invariant_violations: tuple[str, ...]
    verified_green: bool
    verifier_output: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this attempt to a JSON-safe dictionary."""
        return {
            "attempt": self.attempt,
            "patch_files": list(self.patch_files),
            "invariants_passed": self.invariants_passed,
            "invariant_violations": list(self.invariant_violations),
            "verified_green": self.verified_green,
            "verifier_output": self.verifier_output[:600],
        }


@dataclass(frozen=True)
class SelfHealingResult:
    """End-to-end decision and evidence returned by :class:`SelfHealingCIController`."""

    repo: str
    pr_number: int
    head_sha: str
    category: FailureCategory
    classification_reason: str
    runbook_used: str
    healed: bool
    pushed: bool
    escalated_to_human: bool
    skipped_reason: str = ""
    attempts: tuple[SelfHealingAttemptResult, ...] = ()
    winning_patch: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize self-healing outcome to a JSON-safe dictionary."""
        return {
            "repo": self.repo,
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "category": self.category.value,
            "classification_reason": self.classification_reason,
            "runbook_used": self.runbook_used,
            "healed": self.healed,
            "pushed": self.pushed,
            "escalated_to_human": self.escalated_to_human,
            "skipped_reason": self.skipped_reason,
            "attempts_used": len(self.attempts),
            "attempts": [a.to_dict() for a in self.attempts],
            "winning_files": sorted(self.winning_patch.keys()),
        }


class SelfHealingCIController:
    """Coordinates Loop 2 CI auto-fix with flake filtering and strict safety rails."""

    def __init__(
        self,
        *,
        patch_generator: PatchGeneratorFn | None = None,
        verifier: PatchVerifierFn | None = None,
        push_fn: PatchPushFn | None = None,
        max_attempts: int = SelfHealingInvariants.MAX_AUTOFIX_ATTEMPTS,
    ) -> None:
        self.patch_generator = patch_generator
        self.verifier = verifier
        self.push_fn = push_fn
        self.max_attempts = min(
            max(1, int(max_attempts)),
            SelfHealingInvariants.MAX_AUTOFIX_ATTEMPTS,
        )

    async def heal(
        self,
        *,
        repo: str,
        pr_number: int,
        head_sha: str,
        log_text: str,
        check_name: str = "",
        original_files: dict[str, str] | None = None,
        human_commit_authors: Sequence[str] = (),
        latest_commit_author: str = "",
    ) -> SelfHealingResult:
        """Classify failure and run up to ``max_attempts <= 2`` invariant-checked fixes."""
        category, reason = CIFailureClassifier.classify(log_text, check_name=check_name)
        runbook = CIFailureClassifier.runbook_for(category)

        if category == FailureCategory.INFRA_FLAKE:
            return SelfHealingResult(
                repo=repo,
                pr_number=pr_number,
                head_sha=head_sha,
                category=category,
                classification_reason=reason,
                runbook_used=runbook,
                healed=False,
                pushed=False,
                escalated_to_human=False,
                skipped_reason="infra_flake",
            )

        normalized_humans = {a.strip().lower() for a in human_commit_authors if a.strip()}
        if latest_commit_author.strip().lower() in normalized_humans and normalized_humans:
            return SelfHealingResult(
                repo=repo,
                pr_number=pr_number,
                head_sha=head_sha,
                category=category,
                classification_reason=reason,
                runbook_used=runbook,
                healed=False,
                pushed=False,
                escalated_to_human=True,
                skipped_reason="human_commit_protection",
            )

        if self.patch_generator is None:
            return SelfHealingResult(
                repo=repo,
                pr_number=pr_number,
                head_sha=head_sha,
                category=category,
                classification_reason=reason,
                runbook_used=runbook,
                healed=False,
                pushed=False,
                escalated_to_human=True,
                skipped_reason="no_patch_generator_configured",
            )

        attempts: list[SelfHealingAttemptResult] = []
        for attempt_num in range(1, self.max_attempts + 1):
            proposed = await self.patch_generator(category.value, runbook, log_text, attempt_num)
            ok, violations = SelfHealingInvariants.validate_patch(
                proposed,
                original_files=original_files,
                human_commit_authors=human_commit_authors,
                latest_commit_author=latest_commit_author,
                attempt_number=attempt_num,
                max_attempts=self.max_attempts,
            )
            if not ok:
                attempts.append(
                    SelfHealingAttemptResult(
                        attempt=attempt_num,
                        patch_files=tuple(sorted(proposed.keys())),
                        invariants_passed=False,
                        invariant_violations=tuple(violations),
                        verified_green=False,
                        verifier_output="Blocked by SelfHealingInvariants",
                    )
                )
                continue

            verified, verify_out = await self._verify_patch(proposed)
            attempts.append(
                SelfHealingAttemptResult(
                    attempt=attempt_num,
                    patch_files=tuple(sorted(proposed.keys())),
                    invariants_passed=True,
                    invariant_violations=(),
                    verified_green=verified,
                    verifier_output=verify_out,
                )
            )
            if verified:
                pushed = False
                if self.push_fn is not None:
                    pushed = bool(await self.push_fn(repo, pr_number, head_sha, proposed))
                return SelfHealingResult(
                    repo=repo,
                    pr_number=pr_number,
                    head_sha=head_sha,
                    category=category,
                    classification_reason=reason,
                    runbook_used=runbook,
                    healed=True,
                    pushed=pushed,
                    escalated_to_human=False,
                    attempts=tuple(attempts),
                    winning_patch=dict(proposed),
                )

        return SelfHealingResult(
            repo=repo,
            pr_number=pr_number,
            head_sha=head_sha,
            category=category,
            classification_reason=reason,
            runbook_used=runbook,
            healed=False,
            pushed=False,
            escalated_to_human=True,
            attempts=tuple(attempts),
        )

    async def _verify_patch(self, proposed: dict[str, str]) -> tuple[bool, str]:
        """Require independent green verification before any auto-fix can be pushed."""
        if self.verifier is None:
            return False, "No independent verifier configured (green-only push invariant)"
        ok, output = await self.verifier(proposed)
        return bool(ok), str(output)


__all__ = [
    "CIFailureClassifier",
    "FailureCategory",
    "PatchGeneratorFn",
    "PatchPushFn",
    "PatchVerifierFn",
    "SelfHealingAttemptResult",
    "SelfHealingCIController",
    "SelfHealingInvariants",
    "SelfHealingResult",
]
