"""Condition-branch coverage analyzer and JSON/HTML reporter for Cedar policies (W5-03)."""

from __future__ import annotations

import html
import json
import logging
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.policy.cedar_parser import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    ParsedPolicy,
    _normalize_expr,
    parse_cedar_policies,
)
from product_value_system.policy.engine import AuthorizationDecision

logger = logging.getLogger(__name__)


def _norm_cond(condition: str) -> str:
    return _normalize_expr(condition)


@dataclass
class ConditionCoverage:
    """True/false evaluation counters for one atomic policy guard condition."""

    policy_id: str
    condition: str
    line_number: int = 0
    true_count: int = 0
    false_count: int = 0
    source_file: str | None = None

    @property
    def is_covered(self) -> bool:
        """Return ``True`` only when the condition evaluated to both ``True`` and ``False``."""
        return self.true_count > 0 and self.false_count > 0

    @property
    def missing_label(self) -> str | None:
        """Return the missing label attribute for ``ConditionCoverage``.

        Returns:
            str | None: Computed result of ``missing_label``.
        """
        if self.true_count == 0 and self.false_count == 0:
            return f"{self.condition} (never evaluated)"
        if self.false_count == 0:
            return f"{self.condition} (never False)"
        if self.true_count == 0:
            return f"{self.condition} (never True)"
        return None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ConditionCoverage`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "policy_id": self.policy_id,
            "condition": self.condition,
            "line_number": self.line_number,
            "true_count": self.true_count,
            "false_count": self.false_count,
            "covered": self.is_covered,
            "missing": self.missing_label,
            "source_file": self.source_file,
        }


@dataclass
class CoverageReport:
    """Snapshot of policy condition coverage suitable for assertions and CI artifacts."""

    total_policies: int
    total_conditions: int
    covered_conditions: int
    coverage_percent: float
    untested_conditions: list[str] = field(default_factory=list)
    per_policy: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    tracked_files: list[str] = field(default_factory=list)
    generated_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CoverageReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "total_policies": self.total_policies,
            "total_conditions": self.total_conditions,
            "covered_conditions": self.covered_conditions,
            "coverage_percent": round(self.coverage_percent, 2),
            "untested_conditions": list(self.untested_conditions),
            "per_policy": dict(self.per_policy),
            "errors": list(self.errors),
            "tracked_files": list(self.tracked_files),
            "generated_at": self.generated_at,
        }

    def to_json(self, *, indent: int = 2) -> str:
        """Render the coverage report as UTF-8 JSON."""
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    def to_html(self) -> str:
        """Render a self-contained HTML report highlighting covered and uncovered branches."""
        rows: list[str] = []
        for policy_id in sorted(self.per_policy.keys()):
            for entry in self.per_policy[policy_id]:
                status = "COVERED" if entry["covered"] else (entry["missing"] or "UNCOVERED")
                css = "covered" if entry["covered"] else "uncovered"
                rows.append(
                    f'<tr class="{css}">'
                    f"<td>{html.escape(policy_id)}</td>"
                    f"<td>{int(entry['line_number'])}</td>"
                    f"<td><code>{html.escape(str(entry['condition']))}</code></td>"
                    f"<td>{int(entry['true_count'])}</td>"
                    f"<td>{int(entry['false_count'])}</td>"
                    f"<td>{html.escape(str(status))}</td>"
                    "</tr>"
                )
        err_block = ""
        if self.errors:
            items = "".join(f"<li>{html.escape(e)}</li>" for e in self.errors)
            err_block = f"<h2>Instrumentation Warnings</h2><ul>{items}</ul>"
        pct = f"{self.coverage_percent:.1f}%"
        return (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<title>Cedar Policy Coverage Report</title>"
            "<style>body{font-family:sans-serif;margin:24px;}table{border-collapse:collapse;width:100%;}"
            "th,td{border:1px solid #ccc;padding:6px 10px;text-align:left;}"
            "tr.covered{background:#e6f4ea;}tr.uncovered{background:#fce8e6;}</style>"
            "</head><body>"
            "<h1>Cedar Policy Condition Coverage</h1>"
            f"<p><strong>Coverage: {pct}</strong> "
            f"({self.covered_conditions}/{self.total_conditions} conditions across "
            f"{self.total_policies} policies) — generated {html.escape(self.generated_at)}</p>"
            "<table><thead><tr><th>Policy ID</th><th>Line</th><th>Condition</th>"
            "<th>True</th><th>False</th><th>Status</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
            f"{err_block}</body></html>"
        )

    def save_json(self, output_path: Path | str) -> Path:
        """Persist JSON coverage report, creating parent directories if needed."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_json(), encoding="utf-8")
        return target

    def save_html(self, output_path: Path | str) -> Path:
        """Persist HTML coverage report, creating parent directories if needed."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_html(), encoding="utf-8")
        return target


class PolicyCoverageAnalyzer:
    """Thread-safe tracker measuring dual-outcome (True/False) Cedar condition coverage."""

    def __init__(
        self,
        policy_dir: Path | str = "policies",
        *,
        policy_files: Sequence[Path | str] | None = None,
    ) -> None:
        self.policy_dir = Path(policy_dir)
        self._explicit_files = [Path(p) for p in policy_files] if policy_files is not None else None
        self._lock = threading.RLock()
        self._tracking = False
        self._records: dict[tuple[str, str], ConditionCoverage] = {}
        self._policies: dict[str, ParsedPolicy] = {}
        self._evaluators: dict[Path, CedarPolicyEvaluator] = {}
        self._errors: list[str] = []
        self._tracked_files: list[str] = []
        self._load_catalog()

    @property
    def is_tracking(self) -> bool:
        """Return the is tracking attribute for ``PolicyCoverageAnalyzer``.

        Returns:
            bool: Computed result of ``is_tracking``.
        """
        with self._lock:
            return self._tracking

    def _discover_files(self) -> list[Path]:
        if self._explicit_files is not None:
            return list(self._explicit_files)
        if not self.policy_dir.exists():
            return []
        return sorted(self.policy_dir.glob("*.cedar"))

    def _load_catalog(self) -> None:
        with self._lock:
            self._records.clear()
            self._policies.clear()
            self._evaluators.clear()
            self._errors.clear()
            self._tracked_files.clear()
            for file_path in self._discover_files():
                try:
                    text = file_path.read_text(encoding="utf-8")
                    parsed = parse_cedar_policies(
                        text, source_name=file_path.stem, source_file=str(file_path)
                    )
                    self._tracked_files.append(str(file_path))
                    self._evaluators[file_path.resolve()] = CedarPolicyEvaluator(
                        text,
                        source_name=file_path.stem,
                        source_file=str(file_path),
                    )
                    for pol in parsed:
                        self._policies[pol.policy_id] = pol
                        for cond in pol.conditions:
                            key = (pol.policy_id, _norm_cond(cond.expression))
                            self._records[key] = ConditionCoverage(
                                policy_id=pol.policy_id,
                                condition=_norm_cond(cond.expression),
                                line_number=cond.line_number,
                                source_file=str(file_path),
                            )
                except Exception as exc:  # EH-1.1: never crash tests on instrumentation failure
                    msg = f"Failed to parse policy file '{file_path}': {exc}"
                    logger.warning("policy.coverage.parse_warning %s", msg)
                    self._errors.append(msg)

    def reset(self) -> None:
        """Clear all accumulated condition evaluation counters and reload policy catalog."""
        self._load_catalog()

    def start_tracking(self) -> None:
        """Begin recording condition evaluation outcomes."""
        with self._lock:
            self._tracking = True

    def record_evaluation(self, policy_id: str, condition: str, result: bool) -> None:
        """Record a single atomic condition outcome when tracking is active."""
        try:
            norm = _norm_cond(condition)
            if not policy_id or not norm:
                return
            with self._lock:
                if not self._tracking:
                    return
                key = (policy_id, norm)
                entry = self._records.get(key)
                if entry is None:
                    entry = ConditionCoverage(policy_id=policy_id, condition=norm)
                    self._records[key] = entry
                if result:
                    entry.true_count += 1
                else:
                    entry.false_count += 1
        except Exception as exc:  # pragma: no cover - EH-1.1 defensive isolation
            logger.warning("policy.coverage.record_error error=%s", exc)
            with self._lock:
                self._errors.append(f"record_evaluation error: {exc}")

    def evaluate_policy_file(
        self,
        policy_path: Path | str,
        request: AuthorizationRequest,
    ) -> AuthorizationDecision:
        """Evaluate ``request`` against ``policy_path``, recording coverage if active."""
        resolved = Path(policy_path).resolve()
        with self._lock:
            evaluator = self._evaluators.get(resolved)
        if evaluator is None:
            text = resolved.read_text(encoding="utf-8")
            evaluator = CedarPolicyEvaluator(
                text, source_name=resolved.stem, source_file=str(resolved)
            )
            with self._lock:
                self._evaluators[resolved] = evaluator
        callback = self.record_evaluation if self.is_tracking else None
        return evaluator.evaluate_policies(request, coverage_callback=callback)

    def build_report(self) -> CoverageReport:
        """Snapshot the current coverage state without toggling tracking."""
        with self._lock:
            per_policy: dict[str, list[dict[str, Any]]] = {}
            untested: list[str] = []
            covered = 0
            for key in sorted(self._records.keys()):
                rec = self._records[key]
                per_policy.setdefault(rec.policy_id, []).append(rec.to_dict())
                if rec.is_covered:
                    covered += 1
                else:
                    label = rec.missing_label
                    if label is not None:
                        untested.append(label)
            total_conditions = len(self._records)
            policy_ids = set(self._policies.keys()) | set(per_policy.keys())
            pct = (covered / total_conditions * 100.0) if total_conditions > 0 else 100.0
            return CoverageReport(
                total_policies=len(policy_ids),
                total_conditions=total_conditions,
                covered_conditions=covered,
                coverage_percent=pct,
                untested_conditions=untested,
                per_policy=per_policy,
                errors=list(self._errors),
                tracked_files=list(self._tracked_files),
            )

    def stop_tracking(self) -> CoverageReport:
        """Stop recording condition evaluations and return the resulting :class:`CoverageReport`."""
        with self._lock:
            self._tracking = False
        return self.build_report()

    def get_coverage_percent(self) -> float:
        """Return current dual-outcome condition coverage percentage (``0.0``–``100.0``)."""
        return self.build_report().coverage_percent

    def get_untested_conditions(self) -> list[str]:
        """Return diagnostic strings for conditions missing True, False, or any evaluation."""
        return self.build_report().untested_conditions

    def annotate_policy_file(self, policy_path: Path | str, output_path: Path | str) -> Path:
        """Write an annotated copy of ``policy_path`` marking covered/partial/uncovered lines."""
        src = Path(policy_path)
        dst = Path(output_path)
        resolved = str(src)
        by_line: dict[int, list[ConditionCoverage]] = {}
        with self._lock:
            for rec in self._records.values():
                if rec.line_number <= 0:
                    continue
                if rec.source_file is None or Path(rec.source_file).resolve() == src.resolve():
                    by_line.setdefault(rec.line_number, []).append(rec)

        annotated_lines = [f"// Coverage annotation for {resolved}"]
        for lineno, line in enumerate(src.read_text(encoding="utf-8").splitlines(), start=1):
            entries = by_line.get(lineno)
            if not entries:
                tag = "           "
            elif all(e.is_covered for e in entries):
                tag = "[COVERED]  "
            elif all(e.true_count == 0 and e.false_count == 0 for e in entries):
                tag = "[UNCOVERED]"
            elif any(e.true_count > 0 and e.false_count == 0 for e in entries):
                tag = "[PARTIAL:T]"
            else:
                tag = "[PARTIAL:F]"
            annotated_lines.append(f"{lineno:4d} {tag} | {line}")

        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(annotated_lines) + "\n", encoding="utf-8")
        return dst


__all__ = [
    "ConditionCoverage",
    "CoverageReport",
    "PolicyCoverageAnalyzer",
]
