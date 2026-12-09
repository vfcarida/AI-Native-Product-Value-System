#!/usr/bin/env python3
"""Validate golden dataset quality: JSONL format, schema, duplicates, stratification, and PII.

Uses the W1-02 ``HybridSecretDetector`` (Presidio + regex fast-path) so zero
``DeprecationWarning`` messages are emitted.

Usage:
    python scripts/validate_golden_dataset.py \
        --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
        --check-duplicates \
        --check-pii \
        --check-format \
        --check-stratification
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from product_value_system.security.hybrid_secret_detector import (  # noqa: E402
    HybridSecretDetector as PresidioHybridSecretDetector,
)

DEFAULT_DATASET = REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "product_value_v1.jsonl"
REQUIRED_TOP_KEYS: frozenset[str] = frozenset({
    "schema_version",
    "id",
    "input",
    "expected_output",
    "metadata",
})
REQUIRED_META_KEYS: frozenset[str] = frozenset({
    "category",
    "difficulty",
    "stratum",
    "coverage",
    "expected_pass_judges",
    "created_at",
})
VALID_STRATA: frozenset[str] = frozenset({"happy_path", "edge_cases", "adversarial"})
VALID_DIFFICULTIES: frozenset[str] = frozenset({"easy", "medium", "hard"})
DEFAULT_CATEGORY_MINS: dict[str, int] = {
    "comparison": 80,
    "calculation": 60,
    "prioritization": 50,
    "risk_assessment": 30,
    "edge_cases": 20,
    "adversarial": 10,
}
DEFAULT_STRATA_TARGETS: dict[str, float] = {
    "happy_path": 0.60,
    "edge_cases": 0.30,
    "adversarial": 0.10,
}


@dataclass
class ValidationReport:
    """Structured outcome of golden dataset quality checks."""

    dataset_path: str
    sample_count: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pii_findings_count: int = 0
    duplicate_ids: list[str] = field(default_factory=list)
    duplicate_queries: list[str] = field(default_factory=list)
    categories: dict[str, int] = field(default_factory=dict)
    strata: dict[str, int] = field(default_factory=dict)
    difficulties: dict[str, int] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_path": self.dataset_path,
            "is_valid": self.is_valid,
            "sample_count": self.sample_count,
            "pii_findings_count": self.pii_findings_count,
            "duplicate_ids": self.duplicate_ids,
            "duplicate_queries_count": len(self.duplicate_queries),
            "categories": self.categories,
            "strata": self.strata,
            "difficulties": self.difficulties,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def validate_dataset(
    dataset_path: str | Path,
    *,
    check_format: bool = True,
    check_duplicates: bool = True,
    check_pii: bool = True,
    check_stratification: bool = False,
    use_ml_pii: bool = False,
    min_samples: int = 250,
    stratification_tolerance: float = 0.03,
) -> ValidationReport:
    """Run comprehensive validation checks on a JSONL golden dataset."""
    path = Path(dataset_path)
    report = ValidationReport(dataset_path=str(path))
    if not path.is_file():
        report.errors.append(f"Dataset file not found: {path}")
        return report

    records: list[tuple[int, dict[str, Any], str]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                report.errors.append(f"Line {line_num}: invalid JSON ({exc.msg})")
                continue
            if not isinstance(parsed, dict):
                report.errors.append(f"Line {line_num}: expected JSON object")
                continue
            records.append((line_num, parsed, stripped))

    report.sample_count = len(records)
    if not records:
        report.errors.append("Dataset contains zero valid JSONL records")
        return report

    if check_format:
        for line_num, rec, _ in records:
            missing_top = sorted(REQUIRED_TOP_KEYS - set(rec.keys()))
            if missing_top:
                report.errors.append(
                    f"Line {line_num}: missing top-level keys: {', '.join(missing_top)}"
                )
                continue
            if not isinstance(rec["input"], dict) or not str(rec["input"].get("query", "")).strip():
                report.errors.append(
                    f"Line {line_num} ({rec['id']}): input.query must be non-empty"
                )
            if not isinstance(rec["expected_output"], dict) or not rec["expected_output"]:
                report.errors.append(
                    f"Line {line_num} ({rec['id']}): expected_output must be a non-empty object"
                )
            meta = rec.get("metadata")
            if not isinstance(meta, dict):
                report.errors.append(f"Line {line_num} ({rec['id']}): metadata must be an object")
                continue
            missing_meta = sorted(REQUIRED_META_KEYS - set(meta.keys()))
            if missing_meta:
                report.errors.append(
                    f"Line {line_num} ({rec['id']}): missing metadata keys: "
                    f"{', '.join(missing_meta)}"
                )
            if meta.get("stratum") not in VALID_STRATA:
                report.errors.append(
                    f"Line {line_num} ({rec['id']}): invalid stratum {meta.get('stratum')!r}"
                )
            if meta.get("difficulty") not in VALID_DIFFICULTIES:
                report.errors.append(
                    f"Line {line_num} ({rec['id']}): invalid difficulty {meta.get('difficulty')!r}"
                )

    if check_duplicates:
        seen_ids: set[str] = set()
        seen_queries: set[str] = set()
        for line_num, rec, _ in records:
            sid = str(rec.get("id", ""))
            if sid in seen_ids:
                report.duplicate_ids.append(sid)
                report.errors.append(f"Line {line_num}: duplicate sample id {sid!r}")
            seen_ids.add(sid)
            q_norm = " ".join(str((rec.get("input") or {}).get("query", "")).lower().split())
            if q_norm and q_norm in seen_queries:
                report.duplicate_queries.append(q_norm[:80])
                report.errors.append(f"Line {line_num} ({sid}): duplicate query detected")
            seen_queries.add(q_norm)

    if check_pii:
        detector = PresidioHybridSecretDetector(
            confidence_threshold=0.75,
            enable_ml=use_ml_pii,
        )
        for line_num, rec, raw_line in records:
            findings = detector.detect(raw_line)
            if findings:
                report.pii_findings_count += len(findings)
                entities = sorted({f.entity_type for f in findings})
                report.errors.append(
                    f"Line {line_num} ({rec.get('id')}): PII/secret detected: {', '.join(entities)}"
                )

    cats = Counter(str((rec.get("metadata") or {}).get("category", "")) for _, rec, _ in records)
    strata = Counter(str((rec.get("metadata") or {}).get("stratum", "")) for _, rec, _ in records)
    diffs = Counter(str((rec.get("metadata") or {}).get("difficulty", "")) for _, rec, _ in records)
    report.categories = dict(sorted(cats.items()))
    report.strata = dict(sorted(strata.items()))
    report.difficulties = dict(sorted(diffs.items()))

    if check_stratification:
        if report.sample_count < min_samples:
            report.errors.append(
                f"Sample count {report.sample_count} below minimum required {min_samples}"
            )
        for cat, min_req in DEFAULT_CATEGORY_MINS.items():
            actual = cats.get(cat, 0)
            if actual < min_req:
                report.errors.append(
                    f"Category {cat!r} has {actual} samples (minimum required: {min_req})"
                )
        for stratum, target_ratio in DEFAULT_STRATA_TARGETS.items():
            actual_ratio = strata.get(stratum, 0) / report.sample_count
            if abs(actual_ratio - target_ratio) > stratification_tolerance:
                report.errors.append(
                    f"Stratum {stratum!r} ratio {actual_ratio:.2%} deviates from target "
                    f"{target_ratio:.2%} (tolerance ±{stratification_tolerance:.2%})"
                )

    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate a W2-01 JSONL golden dataset.")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET), help="Path to JSONL dataset")
    parser.add_argument("--check-format", action="store_true", help="Validate JSONL & schema")
    parser.add_argument(
        "--check-duplicates", action="store_true", help="Check duplicate IDs/queries"
    )
    parser.add_argument("--check-pii", action="store_true", help="Scan for PII & secrets")
    parser.add_argument(
        "--check-stratification",
        action="store_true",
        help="Verify >=250 samples, category minimums, and 60/30/10 stratification",
    )
    parser.add_argument(
        "--use-ml",
        action="store_true",
        help="Enable full Presidio + spaCy NLP during PII scanning",
    )
    parser.add_argument("--min-samples", type=int, default=250, help="Minimum sample count")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # If no individual flag specified, run all standard checks
    any_flag = (
        args.check_format or args.check_duplicates or args.check_pii or args.check_stratification
    )
    report = validate_dataset(
        args.dataset,
        check_format=args.check_format or not any_flag,
        check_duplicates=args.check_duplicates or not any_flag,
        check_pii=args.check_pii or not any_flag,
        check_stratification=args.check_stratification or not any_flag,
        use_ml_pii=args.use_ml,
        min_samples=args.min_samples,
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        status = "VALID" if report.is_valid else "INVALID"
        print(f"[{status}] {report.dataset_path} ({report.sample_count} samples)")
        print(f"  Categories:   {report.categories}")
        print(f"  Strata:       {report.strata}")
        print(f"  Difficulties: {report.difficulties}")
        print(f"  PII findings: {report.pii_findings_count}")
        for err in report.errors:
            print(f"  [ERROR] {err}", file=sys.stderr)
        for warn in report.warnings:
            print(f"  [WARN]  {warn}")

    return 0 if report.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
