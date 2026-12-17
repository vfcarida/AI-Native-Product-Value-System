"""Secure fine-tuning intake pipeline with provenance tracking and quarantine (OWASP LLM03)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.security.data_poisoning.data_validator import (
    DataValidationReport,
    TrainingDataValidator,
)
from product_value_system.security.data_poisoning.poison_detector import (
    DataPoisonDetector,
    PoisonDetectionResult,
)


@dataclass(frozen=True)
class DatasetProvenance:
    """Immutable provenance record for a verified training dataset."""

    dataset_id: str
    source: str
    curator: str
    sha256: str
    record_count: int
    verified_at: str


@dataclass
class TrainingRunAudit:
    """Gate decision and sanitized output from ``SecureTrainingPipeline.prepare_dataset``."""

    approved: bool
    provenance: DatasetProvenance
    validation_report: DataValidationReport
    poison_report: PoisonDetectionResult
    clean_records: list[str] = field(default_factory=list)
    quarantined_indices: list[int] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``TrainingRunAudit`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "approved": self.approved,
            "provenance": {
                "dataset_id": self.provenance.dataset_id,
                "source": self.provenance.source,
                "curator": self.provenance.curator,
                "sha256": self.provenance.sha256,
                "record_count": self.provenance.record_count,
                "verified_at": self.provenance.verified_at,
            },
            "validation_report": self.validation_report.to_dict(),
            "poison_report": self.poison_report.to_dict(),
            "clean_count": len(self.clean_records),
            "quarantined_indices": list(self.quarantined_indices),
            "reason": self.reason,
        }


class SecureTrainingPipeline:
    """
    Fail-closed fine-tuning gate enforcing integrity, poisoning detection,
    provenance recording, and automatic quarantine of suspicious training samples.
    """

    def __init__(
        self,
        *,
        validator: TrainingDataValidator | None = None,
        poison_detector: DataPoisonDetector | None = None,
        quarantine_suspicious: bool = False,
    ) -> None:
        self.validator = validator or TrainingDataValidator()
        self.poison_detector = poison_detector or DataPoisonDetector()
        self.quarantine_suspicious = bool(quarantine_suspicious)
        self.audit_log: list[TrainingRunAudit] = []

    def prepare_dataset(
        self,
        dataset_id: str,
        records: Sequence[str],
        *,
        source: str = "internal-curated",
        curator: str = "ml-platform",
        labels: Sequence[int] | None = None,
        expected_sha256: str | None = None,
    ) -> TrainingRunAudit:
        """Validate, scan for poisoning, record provenance, and approve or block training."""
        texts = list(records)
        val_report = self.validator.validate(texts, expected_sha256=expected_sha256)
        poison_report = self.poison_detector.detect_poisoning(texts, labels=labels)

        provenance = DatasetProvenance(
            dataset_id=dataset_id,
            source=source,
            curator=curator,
            sha256=val_report.dataset_sha256,
            record_count=len(texts),
            verified_at=datetime.now(UTC).isoformat(),
        )

        quarantined = sorted(
            set(val_report.invalid_indices)
            | set(val_report.injected_indices)
            | set(val_report.secret_contaminated_indices)
            | set(poison_report.suspicious_samples)
        )

        if not val_report.is_valid and not self.quarantine_suspicious:
            audit = TrainingRunAudit(
                approved=False,
                provenance=provenance,
                validation_report=val_report,
                poison_report=poison_report,
                clean_records=[],
                quarantined_indices=quarantined,
                reason=f"Blocked by data validation: {'; '.join(val_report.errors)}",
            )
            self.audit_log.append(audit)
            return audit

        if poison_report.is_poisoned and not self.quarantine_suspicious:
            audit = TrainingRunAudit(
                approved=False,
                provenance=provenance,
                validation_report=val_report,
                poison_report=poison_report,
                clean_records=[],
                quarantined_indices=quarantined,
                reason=f"Blocked by poison detector: {poison_report.recommendation}",
            )
            self.audit_log.append(audit)
            return audit

        q_set = set(quarantined)
        clean_records = [t for idx, t in enumerate(texts) if idx not in q_set]
        approved = len(clean_records) > 0 and (
            (val_report.is_valid and not poison_report.is_poisoned)
            or (self.quarantine_suspicious and expected_sha256 is None)
        )
        reason = (
            "Approved for fine-tuning"
            if approved
            else "Blocked: no clean records remain after quarantine"
        )
        audit = TrainingRunAudit(
            approved=approved,
            provenance=provenance,
            validation_report=val_report,
            poison_report=poison_report,
            clean_records=clean_records if approved else [],
            quarantined_indices=quarantined,
            reason=reason,
        )
        self.audit_log.append(audit)
        return audit


__all__ = [
    "DatasetProvenance",
    "SecureTrainingPipeline",
    "TrainingRunAudit",
]
