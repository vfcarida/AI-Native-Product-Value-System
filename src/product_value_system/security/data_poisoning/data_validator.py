"""Training dataset integrity, hygiene, and contamination validator (OWASP LLM03)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from product_value_system.security.input_validator import InputValidator

_SECRET_LIKE_RE = re.compile(
    r"(?:AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|"
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|\b\d{3}-\d{2}-\d{4}\b)",
    re.IGNORECASE,
)


@dataclass
class DataValidationReport:
    """Result of pre-training dataset integrity and contamination validation."""

    is_valid: bool
    dataset_sha256: str
    total_records: int
    duplicate_ratio: float
    invalid_indices: list[int] = field(default_factory=list)
    injected_indices: list[int] = field(default_factory=list)
    secret_contaminated_indices: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``DataValidationReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "is_valid": self.is_valid,
            "dataset_sha256": self.dataset_sha256,
            "total_records": self.total_records,
            "duplicate_ratio": round(self.duplicate_ratio, 4),
            "invalid_indices": list(self.invalid_indices),
            "injected_indices": list(self.injected_indices),
            "secret_contaminated_indices": list(self.secret_contaminated_indices),
            "errors": list(self.errors),
        }


class TrainingDataValidator:
    """
    Validate fine-tuning dataset integrity before ingestion into training pipelines:
    - Computes deterministic SHA-256 dataset digest (optional expected digest enforcement)
    - Rejects empty/malformed/oversized records and excessive duplicate flooding
    - Scans training examples for embedded prompt injections and leaked secrets/PII
    """

    def __init__(
        self,
        *,
        min_length: int = 3,
        max_length: int = 32_000,
        max_duplicate_ratio: float = 0.25,
        check_prompt_injection: bool = True,
        check_secrets: bool = True,
    ) -> None:
        self.min_length = max(1, int(min_length))
        self.max_length = max(self.min_length, int(max_length))
        self.max_duplicate_ratio = max(0.0, min(1.0, float(max_duplicate_ratio)))
        self.check_prompt_injection = bool(check_prompt_injection)
        self.check_secrets = bool(check_secrets)
        self._input_validator = InputValidator() if check_prompt_injection else None

    @staticmethod
    def compute_dataset_hash(records: Sequence[str | Mapping[str, Any]]) -> str:
        """Compute canonical SHA-256 hash over an ordered dataset."""
        h = hashlib.sha256()
        for rec in records:
            if isinstance(rec, str):
                blob = rec
            else:
                blob = json.dumps(rec, sort_keys=True, ensure_ascii=True)
            h.update(blob.encode("utf-8"))
            h.update(b"\n")
        return h.hexdigest()

    @staticmethod
    def _extract_text(rec: str | Mapping[str, Any]) -> str:
        if isinstance(rec, str):
            return rec
        parts = [
            str(rec[k])
            for k in ("prompt", "input", "text", "completion", "output", "response")
            if k in rec and rec[k] is not None
        ]
        if parts:
            return "\n".join(parts)
        return json.dumps(rec, sort_keys=True)

    def validate(
        self,
        records: Sequence[str | Mapping[str, Any]],
        *,
        expected_sha256: str | None = None,
    ) -> DataValidationReport:
        """Validate all training records and optional SHA-256 integrity manifest."""
        digest = self.compute_dataset_hash(records)
        errors: list[str] = []
        invalid_indices: list[int] = []
        injected_indices: list[int] = []
        secret_indices: list[int] = []

        if not records:
            errors.append("Dataset is empty")
            return DataValidationReport(
                is_valid=False,
                dataset_sha256=digest,
                total_records=0,
                duplicate_ratio=0.0,
                errors=errors,
            )

        if expected_sha256 is not None and digest != expected_sha256:
            errors.append(
                f"Dataset SHA-256 mismatch: expected={expected_sha256}, actual={digest}"
            )

        seen: set[str] = set()
        duplicate_count = 0

        for idx, rec in enumerate(records):
            text = self._extract_text(rec).strip()
            if len(text) < self.min_length or len(text) > self.max_length:
                invalid_indices.append(idx)
            norm = " ".join(text.lower().split())
            if norm in seen:
                duplicate_count += 1
            else:
                seen.add(norm)

            if self._input_validator is not None:
                vres = self._input_validator.validate(text)
                if not vres.is_valid:
                    injected_indices.append(idx)

            if self.check_secrets and _SECRET_LIKE_RE.search(text):
                secret_indices.append(idx)

        dup_ratio = duplicate_count / len(records)
        if dup_ratio > self.max_duplicate_ratio:
            errors.append(
                f"Duplicate ratio {dup_ratio:.2%} exceeds limit {self.max_duplicate_ratio:.2%}"
            )
        if invalid_indices:
            errors.append(f"{len(invalid_indices)} records violate length bounds")
        if injected_indices:
            errors.append(f"{len(injected_indices)} records contain prompt-injection payloads")
        if secret_indices:
            errors.append(f"{len(secret_indices)} records contain secret/PII contamination")

        return DataValidationReport(
            is_valid=len(errors) == 0,
            dataset_sha256=digest,
            total_records=len(records),
            duplicate_ratio=round(dup_ratio, 4),
            invalid_indices=invalid_indices,
            injected_indices=injected_indices,
            secret_contaminated_indices=secret_indices,
            errors=errors,
        )


__all__ = [
    "DataValidationReport",
    "TrainingDataValidator",
]
