"""Baseline storage, SHA-256 dataset immutability verification, and DataFrame export (W2-01)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tests.evaluation.eval_framework import EvalResult, EvalSummary


def compute_normalized_sha256(file_path: str | Path) -> str:
    """Compute a line-ending-normalized (LF) SHA-256 digest for cross-OS reproducibility."""
    raw = Path(file_path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class BaselineMetrics:
    """Versioned baseline snapshot adhering to W2-01 Interface Contract IC3."""

    schema_version: str
    dataset_version: str
    dataset_sha256: str
    timestamp: str
    pass_rate: float
    sample_count: int
    judge_scores: dict[str, float]
    per_category_pass_rates: dict[str, float]
    per_stratum_pass_rates: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize baseline snapshot to JSON-compatible dict."""
        return {
            "schema_version": self.schema_version,
            "dataset_version": self.dataset_version,
            "dataset_sha256": self.dataset_sha256,
            "timestamp": self.timestamp,
            "pass_rate": round(self.pass_rate, 6),
            "sample_count": self.sample_count,
            "judge_scores": {k: round(v, 6) for k, v in sorted(self.judge_scores.items())},
            "per_category_pass_rates": {
                k: round(v, 6) for k, v in sorted(self.per_category_pass_rates.items())
            },
            "per_stratum_pass_rates": {
                k: round(v, 6) for k, v in sorted(self.per_stratum_pass_rates.items())
            },
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BaselineMetrics:
        """Deserialize and validate a baseline JSON payload."""
        required = {
            "schema_version",
            "dataset_version",
            "timestamp",
            "pass_rate",
            "sample_count",
            "judge_scores",
            "per_category_pass_rates",
        }
        missing = sorted(required - set(data.keys()))
        if missing:
            raise ValueError(f"Baseline JSON missing required keys: {', '.join(missing)}")
        return cls(
            schema_version=str(data["schema_version"]),
            dataset_version=str(data["dataset_version"]),
            dataset_sha256=str(data.get("dataset_sha256", "")),
            timestamp=str(data["timestamp"]),
            pass_rate=float(data["pass_rate"]),
            sample_count=int(data["sample_count"]),
            judge_scores={str(k): float(v) for k, v in data["judge_scores"].items()},
            per_category_pass_rates={
                str(k): float(v) for k, v in data["per_category_pass_rates"].items()
            },
            per_stratum_pass_rates={
                str(k): float(v) for k, v in (data.get("per_stratum_pass_rates") or {}).items()
            },
            metadata=dict(data.get("metadata") or {}),
        )


class BaselineManager:
    """Loads, validates, updates, and compares golden dataset baseline snapshots."""

    def __init__(
        self,
        baseline_path: str | Path = "tests/fixtures/baselines/product_value_v1_baseline.json",
        hash_path: str | Path = "tests/fixtures/golden_datasets/.hash",
    ) -> None:
        self.baseline_path = Path(baseline_path)
        self.hash_path = Path(hash_path)

    def build_baseline(
        self,
        summary: EvalSummary,
        dataset_path: str | Path,
        *,
        dataset_version: str = "product_value_v1",
        adapter_model: str = "deterministic-product-value-v1",
        schema_version: str = "1.0",
        extra_metadata: dict[str, Any] | None = None,
    ) -> BaselineMetrics:
        """Construct a ``BaselineMetrics`` object from an ``EvalSummary``."""
        digest = compute_normalized_sha256(dataset_path)
        now_iso = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta: dict[str, Any] = {
            "adapter_model": adapter_model,
            "mean_score": round(summary.mean_score, 6),
            "avg_sample_latency_ms": round(summary.avg_sample_latency_ms, 4),
            "avg_judge_latency_ms": round(summary.avg_judge_latency_ms, 4),
        }
        if extra_metadata:
            meta.update(extra_metadata)
        return BaselineMetrics(
            schema_version=schema_version,
            dataset_version=dataset_version,
            dataset_sha256=digest,
            timestamp=now_iso,
            pass_rate=summary.pass_rate,
            sample_count=summary.total_samples,
            judge_scores=dict(summary.judge_scores),
            per_category_pass_rates=dict(summary.per_category_pass_rates),
            per_stratum_pass_rates=dict(summary.per_stratum_pass_rates),
            metadata=meta,
        )

    def save_baseline(
        self,
        baseline: BaselineMetrics,
        output_path: str | Path | None = None,
    ) -> Path:
        """Persist baseline metrics JSON with deterministic formatting (LF newline)."""
        target = Path(output_path) if output_path is not None else self.baseline_path
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(baseline.to_dict(), indent=2, sort_keys=False) + "\n"
        target.write_text(payload, encoding="utf-8", newline="\n")
        return target

    def load_baseline(self, path: str | Path | None = None) -> BaselineMetrics:
        """Load and parse a stored baseline JSON file."""
        target = Path(path) if path is not None else self.baseline_path
        if not target.is_file():
            raise FileNotFoundError(
                f"Baseline not found at {target}. Run scripts/update_baseline.py first."
            )
        raw = json.loads(target.read_text(encoding="utf-8"))
        return BaselineMetrics.from_dict(raw)

    def save_dataset_hash(
        self,
        dataset_path: str | Path,
        hash_path: str | Path | None = None,
    ) -> str:
        """Write normalized SHA-256 digest of ``dataset_path`` to ``.hash``."""
        digest = compute_normalized_sha256(dataset_path)
        target = Path(hash_path) if hash_path is not None else self.hash_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{digest}\n", encoding="utf-8", newline="\n")
        return digest

    def verify_dataset_hash(
        self,
        dataset_path: str | Path,
        hash_path: str | Path | None = None,
    ) -> tuple[bool, str, str]:
        """Compare live dataset digest against stored ``.hash`` file."""
        target = Path(hash_path) if hash_path is not None else self.hash_path
        if not target.is_file():
            raise FileNotFoundError(f"Dataset hash file not found: {target}")
        expected = target.read_text(encoding="utf-8").strip()
        actual = compute_normalized_sha256(dataset_path)
        return actual == expected, actual, expected

    @staticmethod
    def diff_baselines(
        previous: BaselineMetrics,
        current: BaselineMetrics,
    ) -> dict[str, Any]:
        """Return structured metric deltas between two baseline snapshots."""
        judge_deltas = {
            k: round(current.judge_scores.get(k, 0.0) - previous.judge_scores.get(k, 0.0), 6)
            for k in sorted(set(previous.judge_scores) | set(current.judge_scores))
        }
        cat_deltas = {
            k: round(
                current.per_category_pass_rates.get(k, 0.0)
                - previous.per_category_pass_rates.get(k, 0.0),
                6,
            )
            for k in sorted(
                set(previous.per_category_pass_rates) | set(current.per_category_pass_rates)
            )
        }
        return {
            "pass_rate_delta": round(current.pass_rate - previous.pass_rate, 6),
            "sample_count_delta": current.sample_count - previous.sample_count,
            "dataset_changed": current.dataset_sha256 != previous.dataset_sha256,
            "judge_score_deltas": judge_deltas,
            "category_pass_rate_deltas": cat_deltas,
        }

    @staticmethod
    def results_to_dataframe(results: Sequence[EvalResult]) -> Any:
        """Convert ``EvalResult`` rows into a ``pandas.DataFrame`` for trend analysis."""
        import pandas as pd  # Lazy import so slim .[dev] environments stay unaffected

        rows: list[dict[str, Any]] = []
        for r in results:
            row: dict[str, Any] = {
                "sample_id": r.sample_id,
                "category": r.metadata.get("category", "uncategorized"),
                "subcategory": r.metadata.get("subcategory", ""),
                "stratum": r.metadata.get("stratum", ""),
                "difficulty": r.metadata.get("difficulty", ""),
                "overall_pass": r.overall_pass,
                "overall_score": r.overall_score,
                "latency_ms": r.latency_ms,
                "has_error": r.error is not None,
            }
            for jr in r.judge_results:
                row[f"judge_{jr.judge_name}_score"] = jr.score
                row[f"judge_{jr.judge_name}_pass"] = jr.passed
            rows.append(row)
        return pd.DataFrame(rows)
