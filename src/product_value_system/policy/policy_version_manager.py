"""Semantic versioning and golden-dataset breaking-change detection for Cedar policies (W5-03)."""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from product_value_system.policy.cedar_parser import (
    VERSION_COMMENT_RE,
    AuthorizationRequest,
    CedarPolicyEvaluator,
    extract_policy_version,
    parse_cedar_policies,
)
from product_value_system.policy.engine import Decision

logger = logging.getLogger(__name__)


class VersionChange(str, Enum):
    """Semantic version increment level recommended for a Cedar policy revision."""

    NONE = "none"
    PATCH = "patch"
    MINOR = "minor"
    MAJOR = "major"


_BUMP_RANK: dict[VersionChange, int] = {
    VersionChange.NONE: 0,
    VersionChange.PATCH: 1,
    VersionChange.MINOR: 2,
    VersionChange.MAJOR: 3,
}


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse ``MAJOR.MINOR.PATCH`` string into a 3-integer tuple."""
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Invalid semantic version string: {version!r}")
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def compute_next_version(version: str, bump: VersionChange) -> str:
    """Return the incremented SemVer string for ``bump``."""
    major, minor, patch = parse_semver(version)
    if bump == VersionChange.MAJOR:
        return f"{major + 1}.0.0"
    if bump == VersionChange.MINOR:
        return f"{major}.{minor + 1}.0"
    if bump == VersionChange.PATCH:
        return f"{major}.{minor}.{patch + 1}"
    return f"{major}.{minor}.{patch}"


def observed_bump(old_version: str, new_version: str) -> VersionChange:
    """Classify the actual bump applied between ``old_version`` and ``new_version``."""
    old_t = parse_semver(old_version)
    new_t = parse_semver(new_version)
    if new_t <= old_t:
        return VersionChange.NONE
    if new_t[0] > old_t[0]:
        return VersionChange.MAJOR
    if new_t[1] > old_t[1]:
        return VersionChange.MINOR
    return VersionChange.PATCH


def _canonical_policy_body(text: str) -> str:
    without_version = VERSION_COMMENT_RE.sub("", text)
    lines = []
    for line in without_version.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if stripped:
            lines.append(" ".join(stripped.split()))
    return " ".join(lines)


@dataclass
class PolicyChangeReport:
    """Diff report comparing authorization outcomes of two Cedar policy versions."""

    old_version: str
    new_version: str
    recommended_bump: VersionChange
    breaking_changes: list[str] = field(default_factory=list)
    permissive_changes: list[str] = field(default_factory=list)
    authorization_changes: list[dict[str, Any]] = field(default_factory=list)
    added_rules: list[str] = field(default_factory=list)
    removed_rules: list[str] = field(default_factory=list)
    total_requests_evaluated: int = 0
    changelog: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``PolicyChangeReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "old_version": self.old_version,
            "new_version": self.new_version,
            "recommended_bump": self.recommended_bump.value,
            "breaking_changes": list(self.breaking_changes),
            "permissive_changes": list(self.permissive_changes),
            "authorization_changes": list(self.authorization_changes),
            "added_rules": list(self.added_rules),
            "removed_rules": list(self.removed_rules),
            "total_requests_evaluated": self.total_requests_evaluated,
            "changelog": self.changelog,
        }


EvaluatorFactory = Callable[[str], CedarPolicyEvaluator]


class PolicyVersionManager:
    """Tracks ``// @version`` headers and classifies breaking vs. additive Cedar diffs."""

    def __init__(
        self,
        policy_path: Path | str,
        golden_dataset_path: Path | str,
        *,
        evaluator_factory: EvaluatorFactory | None = None,
    ) -> None:
        self.policy_path = Path(policy_path)
        self.golden_dataset_path = Path(golden_dataset_path)
        self._evaluator_factory: EvaluatorFactory = evaluator_factory or (
            lambda text: CedarPolicyEvaluator(text, source_name=self.policy_path.stem)
        )

    def get_current_version(self, policy_path: Path | str | None = None) -> str:
        """Read ``// @version X.Y.Z`` from disk; returns ``'0.0.0'`` when absent (EH-3.1)."""
        target = Path(policy_path) if policy_path is not None else self.policy_path
        if not target.is_file():
            return "0.0.0"
        return extract_policy_version(target.read_text(encoding="utf-8"))

    def load_golden_requests(self) -> list[dict[str, Any]]:
        """Load JSONL authorization requests; fails loudly on missing or corrupt rows (EH-3.2)."""
        if not self.golden_dataset_path.is_file():
            raise FileNotFoundError(
                f"Golden authorization dataset not found: {self.golden_dataset_path}"
            )
        records: list[dict[str, Any]] = []
        for lineno, raw in enumerate(
            self.golden_dataset_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not raw.strip():
                continue
            try:
                item = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Malformed JSON in {self.golden_dataset_path}:{lineno}: {exc}"
                ) from exc
            if not isinstance(item, dict) or not {"principal", "action", "resource"}.issubset(item):
                raise ValueError(
                    f"Golden record at {self.golden_dataset_path}:{lineno} missing required keys"
                )
            records.append(item)
        if not records:
            raise ValueError(f"Golden dataset is empty: {self.golden_dataset_path}")
        return records

    def detect_breaking_changes(
        self,
        old_policy: str,
        new_policy: str,
        *,
        strict_privilege_escalation: bool = False,
    ) -> PolicyChangeReport:
        """Compare ``old_policy`` and ``new_policy`` across the golden authorization dataset.

        ``ALLOW -> DENY`` transitions (access revocations) are always classified as breaking
        (``MAJOR``). ``DENY -> ALLOW`` transitions (newly granted access) are recorded in
        ``permissive_changes`` and classified as ``MINOR`` unless
        ``strict_privilege_escalation=True`` upgrades them to ``MAJOR``.
        """
        old_ver = extract_policy_version(old_policy)
        new_ver = extract_policy_version(new_policy)
        try:
            old_parsed = parse_cedar_policies(old_policy, source_name=self.policy_path.stem)
            new_parsed = parse_cedar_policies(new_policy, source_name=self.policy_path.stem)
            old_eval = self._evaluator_factory(old_policy)
            new_eval = self._evaluator_factory(new_policy)
            records = self.load_golden_requests()
        except Exception as exc:
            logger.error("policy.version.comparison_failed error=%s", exc)
            raise

        breaking: list[str] = []
        permissive: list[str] = []
        auth_changes: list[dict[str, Any]] = []

        for idx, item in enumerate(records, start=1):
            req_id = str(item.get("id", f"row_{idx:03d}"))
            req = AuthorizationRequest.from_dict(item)
            old_dec = old_eval.evaluate_policies(req).decision
            new_dec = new_eval.evaluate_policies(req).decision
            if old_dec == new_dec:
                continue
            entry = {
                "id": req_id,
                "request": req.to_dict(),
                "old_decision": old_dec.value.upper(),
                "new_decision": new_dec.value.upper(),
            }
            auth_changes.append(entry)
            summary = (
                f"[{req_id}] {req.principal.id} -> {req.action} on {req.resource.id}: "
                f"{old_dec.value.upper()} -> {new_dec.value.upper()}"
            )
            if old_dec == Decision.ALLOW and new_dec == Decision.DENY:
                breaking.append(f"Access revoked {summary}")
            else:
                permissive.append(f"Access granted {summary}")
                if strict_privilege_escalation:
                    breaking.append(f"Privilege expanded {summary}")

        old_ids = {p.policy_id for p in old_parsed}
        new_ids = {p.policy_id for p in new_parsed}
        added_rules = sorted(new_ids - old_ids)
        removed_rules = sorted(old_ids - new_ids)

        if breaking:
            bump = VersionChange.MAJOR
        elif permissive or len(new_parsed) > len(old_parsed):
            bump = VersionChange.MINOR
        elif _canonical_policy_body(old_policy) != _canonical_policy_body(new_policy):
            bump = VersionChange.PATCH
        else:
            bump = VersionChange.NONE

        report = PolicyChangeReport(
            old_version=old_ver,
            new_version=new_ver,
            recommended_bump=bump,
            breaking_changes=breaking,
            permissive_changes=permissive,
            authorization_changes=auth_changes,
            added_rules=added_rules,
            removed_rules=removed_rules,
            total_requests_evaluated=len(records),
        )
        report.changelog = self.generate_changelog(report)
        return report

    def recommend_version_bump(self, change_report: PolicyChangeReport) -> VersionChange:
        """Return the recommended :class:`VersionChange` derived from ``change_report``."""
        if change_report.breaking_changes:
            return VersionChange.MAJOR
        if change_report.permissive_changes or change_report.added_rules:
            return VersionChange.MINOR
        return change_report.recommended_bump

    def bump_version(self, policy_path: Path | str, bump_type: VersionChange) -> str:
        """Increment ``// @version`` inside ``policy_path`` and return the updated version."""
        target = Path(policy_path)
        content = target.read_text(encoding="utf-8")
        current = extract_policy_version(content)
        updated = compute_next_version(current, bump_type)
        header = f"// @version {updated}"
        if VERSION_COMMENT_RE.search(content):
            new_content = VERSION_COMMENT_RE.sub(header, content, count=1)
        else:
            new_content = f"{header}\n{content}"
        target.write_text(new_content, encoding="utf-8")
        return updated

    def generate_changelog(self, change_report: PolicyChangeReport) -> str:
        """Format a concise Markdown changelog describing policy access differences."""
        suggested = compute_next_version(change_report.old_version, change_report.recommended_bump)
        lines = [
            f"## Policy Diff ({change_report.old_version} -> {change_report.new_version})",
            f"- **Recommended bump:** `{change_report.recommended_bump.value.upper()}` "
            f"(suggested `{suggested}`)",
            f"- **Requests evaluated:** {change_report.total_requests_evaluated}",
            f"- **Decision flips:** {len(change_report.authorization_changes)} "
            f"({len(change_report.breaking_changes)} breaking, "
            f"{len(change_report.permissive_changes)} permissive)",
        ]
        if change_report.breaking_changes:
            lines.append("### Breaking Changes")
            lines.extend(f"- {item}" for item in change_report.breaking_changes[:20])
        if change_report.permissive_changes:
            lines.append("### Permissive / Additive Access Changes")
            lines.extend(f"- {item}" for item in change_report.permissive_changes[:20])
        if not change_report.breaking_changes and not change_report.permissive_changes:
            lines.append("- No authorization decision changes detected across golden dataset.")
        return "\n".join(lines)

    def check_version_compliance(
        self,
        old_policy: str,
        new_policy: str,
        *,
        strict_privilege_escalation: bool = False,
        require_version_comment: bool = True,
    ) -> tuple[bool, str, PolicyChangeReport]:
        """Verify that ``new_policy`` bumped ``// @version`` sufficiently for CI enforcement."""
        report = self.detect_breaking_changes(
            old_policy,
            new_policy,
            strict_privilege_escalation=strict_privilege_escalation,
        )
        if require_version_comment and not VERSION_COMMENT_RE.search(new_policy):
            return (
                False,
                "Policy is missing required '// @version X.Y.Z' header comment.",
                report,
            )
        actual = observed_bump(report.old_version, report.new_version)
        required = report.recommended_bump
        if _BUMP_RANK[actual] < _BUMP_RANK[required]:
            suggested = compute_next_version(report.old_version, required)
            return (
                False,
                f"Policy change requires a {required.value.upper()} version bump "
                f"(old={report.old_version}, current={report.new_version}, expected>={suggested}).",
                report,
            )
        return (
            True,
            f"Version bump compliant ({report.old_version} -> {report.new_version}, "
            f"required={required.value}).",
            report,
        )

    def get_policy_lineage(self, *, limit: int = 10) -> list[dict[str, str]]:
        """Link recent git commits modifying ``self.policy_path`` with commit metadata (FR-4.8)."""
        if not self.policy_path.exists():
            return []
        try:
            proc = subprocess.run(
                [
                    "git",
                    "log",
                    f"-n{max(1, int(limit))}",
                    "--pretty=format:%H|%ad|%s",
                    "--date=short",
                    "--",
                    str(self.policy_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0:
            return []
        lineage: list[dict[str, str]] = []
        for line in proc.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                lineage.append({"commit": parts[0], "date": parts[1], "subject": parts[2]})
        return lineage


__all__ = [
    "EvaluatorFactory",
    "PolicyChangeReport",
    "PolicyVersionManager",
    "VersionChange",
    "compute_next_version",
    "observed_bump",
    "parse_semver",
]
