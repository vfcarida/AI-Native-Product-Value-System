"""Gate 2 & Gate 4 — PoV 3-Gate Verification & Fail-Closed PR Readiness Gate (Wave 26A).

Implements two non-negotiable pre-PR verification contracts:
1. **PoV 3-Gate Contract** (DeepMind CodeMender / OpenAI Aardvark / PoVGen):
   eliminates the "clean rescan" illusion by requiring a reproducible Proof-of-Vulnerability
   that fails pre-patch, passes post-patch, preserves the existing test suite, and passes
   differential fuzzing inside an isolated secretless sandbox.
2. **Fail-Closed PR Readiness Gate** (AWS Kiro Crew pattern):
   consolidates all expected checks into one fail-closed verdict where *"nothing is red yet"*
   is NEVER treated as green — rejecting missing checks, skipped jobs, ``collected == 0``,
   shell maskers (``|| true``), empty diffs, and stale commit SHAs.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

CheckStatus = Literal["passed", "failed", "skipped", "pending", "missing", "error"]

_SHELL_MASKING_RE = re.compile(
    r"(?:\|\|\s*true\b|;\s*true\b|\|\|\s*exit\s+0\b|--allow-empty\b)",
    re.IGNORECASE,
)
_TEST_CHECK_KEYWORDS: tuple[str, ...] = (
    "test",
    "pytest",
    "vitest",
    "junit",
    "pbt",
    "jittest",
    "contract",
    "pov",
)

DEFAULT_EXPECTED_CHECKS_BY_TIER: dict[int, tuple[str, ...]] = {
    1: ("build", "unit_tests", "readonly_test_lock", "security_scan", "pact_contracts"),
    2: (
        "build",
        "unit_tests",
        "readonly_test_lock",
        "pov_three_gate",
        "jittest",
        "pact_contracts",
        "security_scan",
    ),
    3: (
        "build",
        "unit_tests",
        "readonly_test_lock",
        "pov_three_gate",
        "jittest",
        "security_pbt",
        "pact_contracts",
        "secondary_static_analysis",
        "security_scan",
    ),
}


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class PoVEvidence:
    """Reproducible Proof-of-Vulnerability evidence collected in an isolated sandbox."""

    pov_id: str
    finding_id: str
    commit_sha: str
    pov_payload_sha256: str
    fails_pre_patch: bool
    passes_post_patch: bool
    existing_suite_green: bool
    differential_fuzz_clean: bool = True
    differential_fuzz_cases: int = 100
    pre_patch_signal: str = ""
    post_patch_signal: str = ""
    sandbox_isolated: bool = True
    no_deploy_secrets: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize PoV evidence to a JSON-safe dictionary."""
        return {
            "pov_id": self.pov_id,
            "finding_id": self.finding_id,
            "commit_sha": self.commit_sha,
            "pov_payload_sha256": self.pov_payload_sha256,
            "fails_pre_patch": self.fails_pre_patch,
            "passes_post_patch": self.passes_post_patch,
            "existing_suite_green": self.existing_suite_green,
            "differential_fuzz_clean": self.differential_fuzz_clean,
            "differential_fuzz_cases": self.differential_fuzz_cases,
            "pre_patch_signal": self.pre_patch_signal,
            "post_patch_signal": self.post_patch_signal,
            "sandbox_isolated": self.sandbox_isolated,
            "no_deploy_secrets": self.no_deploy_secrets,
        }


@dataclass(frozen=True)
class PoVVerificationResult:
    """Verdict emitted by :class:`PoVVerificationContract`."""

    passed: bool
    gates_passed: dict[str, bool]
    blocking_reasons: tuple[str, ...]
    evidence_sha256: str
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize PoV verification verdict to a JSON-safe dictionary."""
        return {
            "passed": self.passed,
            "gates_passed": dict(self.gates_passed),
            "blocking_reasons": list(self.blocking_reasons),
            "evidence_sha256": self.evidence_sha256,
            "evaluated_at": self.evaluated_at,
        }


class PoVVerificationContract:
    """Enforces the 3-Gate PoV standard + secretless sandbox isolation."""

    @staticmethod
    def _digest_evidence(evidence: PoVEvidence) -> str:
        raw = json.dumps(evidence.to_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def verify(
        cls,
        evidence: PoVEvidence | None,
        *,
        expected_commit_sha: str,
        min_fuzz_cases: int = 50,
    ) -> PoVVerificationResult:
        """Verify all 3 PoV gates and sandbox invariants for ``expected_commit_sha``."""
        if evidence is None:
            return PoVVerificationResult(
                passed=False,
                gates_passed={
                    "pov_reproduced_pre_patch": False,
                    "pov_neutralized_post_patch": False,
                    "existing_suite_green": False,
                    "differential_fuzz_clean": False,
                    "sandbox_secretless": False,
                    "commit_sha_bound": False,
                },
                blocking_reasons=(
                    "Missing Proof-of-Vulnerability (PoV) evidence; clean rescan alone is invalid.",
                ),
                evidence_sha256="",
            )

        sha_ok = bool(expected_commit_sha) and evidence.commit_sha == expected_commit_sha
        payload_ok = len(evidence.pov_payload_sha256.strip()) >= 16
        sandbox_ok = evidence.sandbox_isolated and evidence.no_deploy_secrets
        fuzz_ok = (
            evidence.differential_fuzz_clean
            and evidence.differential_fuzz_cases >= min_fuzz_cases
        )
        gates = {
            "pov_reproduced_pre_patch": evidence.fails_pre_patch and payload_ok,
            "pov_neutralized_post_patch": evidence.passes_post_patch,
            "existing_suite_green": evidence.existing_suite_green,
            "differential_fuzz_clean": fuzz_ok,
            "sandbox_secretless": sandbox_ok,
            "commit_sha_bound": sha_ok,
        }
        reasons = [
            f"PoV gate failed: {gate_name}" for gate_name, ok in gates.items() if not ok
        ]
        return PoVVerificationResult(
            passed=len(reasons) == 0,
            gates_passed=gates,
            blocking_reasons=tuple(reasons),
            evidence_sha256=cls._digest_evidence(evidence),
        )


@dataclass(frozen=True)
class CheckRunSignal:
    """Normalized CI check signal evaluated by :class:`PRReadinessGate`."""

    name: str
    status: CheckStatus
    commit_sha: str
    tests_collected: int | None = None
    command: str = ""
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize CI check signal to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "status": self.status,
            "commit_sha": self.commit_sha,
            "tests_collected": self.tests_collected,
            "command": self.command,
            "duration_ms": round(self.duration_ms, 2),
        }


@dataclass(frozen=True)
class PRReadinessReport:
    """Single fail-closed PR Readiness verdict consolidating all expected checks."""

    ready: bool
    commit_sha: str
    expected_checks: tuple[str, ...]
    passed_checks: tuple[str, ...]
    missing_checks: tuple[str, ...]
    blocking_reasons: tuple[str, ...]
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize readiness verdict to a JSON-safe dictionary."""
        return {
            "ready": self.ready,
            "commit_sha": self.commit_sha,
            "expected_checks": list(self.expected_checks),
            "passed_checks": list(self.passed_checks),
            "missing_checks": list(self.missing_checks),
            "blocking_reasons": list(self.blocking_reasons),
            "evaluated_at": self.evaluated_at,
        }


class PRReadinessGate:
    """Fail-closed PR Readiness engine: every expected check must run and pass on head SHA."""

    @staticmethod
    def _is_test_check(name: str) -> bool:
        low = name.lower()
        return any(tok in low for tok in _TEST_CHECK_KEYWORDS)

    @classmethod
    def _validate_single_check(
        cls,
        signal: CheckRunSignal,
        expected_sha: str,
    ) -> list[str]:
        issues: list[str] = []
        if signal.commit_sha != expected_sha:
            issues.append(
                f"Check '{signal.name}' ran on stale SHA '{signal.commit_sha}' != '{expected_sha}'"
            )
        if signal.status != "passed":
            issues.append(f"Check '{signal.name}' status is '{signal.status}' (must be 'passed')")
        if signal.command and _SHELL_MASKING_RE.search(signal.command):
            issues.append(
                f"Check '{signal.name}' contains failure-masking shell pattern (`|| true`)"
            )
        if cls._is_test_check(signal.name) and signal.tests_collected == 0:
            issues.append(f"Test check '{signal.name}' reported collected == 0 (empty test run)")
        return issues

    @classmethod
    def evaluate(
        cls,
        *,
        commit_sha: str,
        changed_lines: int,
        expected_checks: Sequence[str],
        reported_checks: Sequence[CheckRunSignal],
    ) -> PRReadinessReport:
        """Return a single fail-closed readiness verdict bound to ``commit_sha``."""
        reasons: list[str] = []
        clean_sha = commit_sha.strip()
        if not clean_sha:
            reasons.append("Missing head commit_sha for PR Readiness verification")
        if changed_lines <= 0:
            reasons.append("Empty PR diff (changed_lines <= 0) rejected by fail-closed gate")

        expected = tuple(dict.fromkeys(c.strip() for c in expected_checks if c.strip()))
        by_name: dict[str, CheckRunSignal] = {c.name.strip(): c for c in reported_checks}
        passed: list[str] = []
        missing: list[str] = []

        for req_name in expected:
            sig = by_name.get(req_name)
            if sig is None:
                missing.append(req_name)
                reasons.append(f"Required expected check '{req_name}' did not report")
                continue
            check_issues = cls._validate_single_check(sig, clean_sha)
            if check_issues:
                reasons.extend(check_issues)
            else:
                passed.append(req_name)

        return PRReadinessReport(
            ready=len(reasons) == 0 and len(expected) > 0,
            commit_sha=clean_sha,
            expected_checks=expected,
            passed_checks=tuple(passed),
            missing_checks=tuple(missing),
            blocking_reasons=tuple(reasons),
        )


__all__ = [
    "CheckRunSignal",
    "CheckStatus",
    "DEFAULT_EXPECTED_CHECKS_BY_TIER",
    "PRReadinessGate",
    "PRReadinessReport",
    "PoVEvidence",
    "PoVVerificationContract",
    "PoVVerificationResult",
]
