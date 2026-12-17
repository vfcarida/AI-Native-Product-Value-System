"""Model provenance tracking, integrity verification, and secure acquisition (OWASP LLM05)."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.security.supply_chain.sbom_generator import (
    SBOM,
    ComponentMetadata,
    SBOMGenerator,
)

logger = logging.getLogger(__name__)

TRUSTED_PROVIDERS: frozenset[str] = frozenset(
    {"openai", "anthropic", "google", "aws-bedrock", "azure-openai", "huggingface-verified"}
)
UNSAFE_SERIALIZATION_FORMATS: frozenset[str] = frozenset({".pkl", ".pickle", ".pt", ".bin"})
ALLOWED_LICENSES: frozenset[str] = frozenset(
    {"apache-2.0", "mit", "bsd-3-clause", "commercial", "llama-3-community"}
)


@dataclass
class ModelProvenanceRecord:
    """Cryptographic and origin attestation record for an AI model artifact."""

    model_id: str
    provider: str
    version: str
    source_uri: str
    checksum_sha256: str
    acquired_date: str
    license: str = "commercial"
    artifact_format: str = "api"
    signed: bool = True
    verification_status: str = "verified"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ModelProvenanceRecord`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "version": self.version,
            "source_uri": self.source_uri,
            "checksum_sha256": self.checksum_sha256,
            "acquired_date": self.acquired_date,
            "license": self.license,
            "artifact_format": self.artifact_format,
            "signed": self.signed,
            "verification_status": self.verification_status,
        }


@dataclass
class SupplyChainRiskAssessment:
    """Third-party model acquisition risk report."""

    model_id: str
    approved: bool
    risk_level: str  # LOW, MEDIUM, HIGH, CRITICAL
    risk_score: float  # 0-1
    findings: list[str] = field(default_factory=list)
    recommendation: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``SupplyChainRiskAssessment`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model_id": self.model_id,
            "approved": self.approved,
            "risk_level": self.risk_level,
            "risk_score": round(self.risk_score, 4),
            "findings": list(self.findings),
            "recommendation": self.recommendation,
        }


class ModelProvenanceTracker:
    """
    Track model supply chain provenance, verify SHA-256 artifact integrity, and
    enforce secure third-party model acquisition policies (OWASP LLM05 / SEC-004).
    """

    def __init__(
        self,
        *,
        trusted_providers: Sequence[str] | None = None,
        sbom_generator: SBOMGenerator | None = None,
    ) -> None:
        self.trusted_providers: set[str] = (
            {p.lower() for p in trusted_providers}
            if trusted_providers is not None
            else set(TRUSTED_PROVIDERS)
        )
        self.sbom_generator = sbom_generator or SBOMGenerator()
        self._records: dict[str, ModelProvenanceRecord] = {}

    @staticmethod
    def compute_checksum(payload: str | bytes | Path) -> str:
        """Compute SHA-256 checksum over bytes, text, or a local model artifact file."""
        h = hashlib.sha256()
        if isinstance(payload, Path):
            if not payload.is_file():
                raise FileNotFoundError(f"Model artifact not found: {payload}")
            with payload.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65_536), b""):
                    h.update(chunk)
            return h.hexdigest()
        data = payload.encode("utf-8") if isinstance(payload, str) else payload
        h.update(data)
        return h.hexdigest()

    def register_model(
        self,
        model_id: str,
        *,
        provider: str,
        version: str,
        source_uri: str,
        checksum_sha256: str | None = None,
        artifact_path: Path | None = None,
        license_id: str = "commercial",
        artifact_format: str = "api",
        signed: bool = True,
    ) -> ModelProvenanceRecord:
        """Register a model's provenance record and sync it with ``SBOMGenerator``."""
        if checksum_sha256 is not None:
            digest = checksum_sha256
        elif artifact_path is not None:
            digest = self.compute_checksum(artifact_path)
        else:
            digest = self.compute_checksum(f"{provider}:{model_id}:{version}")

        record = ModelProvenanceRecord(
            model_id=model_id,
            provider=provider.lower(),
            version=version,
            source_uri=source_uri,
            checksum_sha256=digest,
            acquired_date=datetime.now(UTC).isoformat(),
            license=license_id.lower(),
            artifact_format=artifact_format.lower(),
            signed=bool(signed),
            verification_status="verified" if signed else "unverified",
        )
        self._records[model_id] = record
        self.sbom_generator.register_base_model(
            ComponentMetadata(
                type="base_model",
                name=model_id,
                version=version,
                provider=provider.lower(),
                checksum=digest,
                license=license_id,
                acquired_date=record.acquired_date,
                verification_status=record.verification_status,
            )
        )
        return record

    def get_record(self, model_id: str) -> ModelProvenanceRecord | None:
        """Retrieve record for ``ModelProvenanceTracker``.

        Args:
            model_id: Input value for model id.

        Returns:
            ModelProvenanceRecord | None: Computed result of ``get_record``.
        """
        return self._records.get(model_id)

    def verify_integrity(
        self,
        model_id: str,
        expected_checksum: str,
        *,
        artifact_path: Path | None = None,
    ) -> bool:
        """Verify recorded or on-disk artifact checksum matches ``expected_checksum``."""
        if artifact_path is not None:
            actual = self.compute_checksum(artifact_path)
        elif model_id in self._records:
            actual = self._records[model_id].checksum_sha256
        else:
            actual = self.compute_checksum(model_id)
        matched = actual == expected_checksum
        if not matched:
            logger.error(
                "llm05.integrity_mismatch model_id=%s expected=%s actual=%s",
                model_id,
                expected_checksum[:12],
                actual[:12],
            )
            if model_id in self._records:
                self._records[model_id].verification_status = "tampered"
        return matched

    def assess_model_risk(self, record: ModelProvenanceRecord) -> SupplyChainRiskAssessment:
        """Evaluate third-party model risk across provider, format, signature, and license."""
        findings: list[str] = []
        score = 0.0

        if record.provider not in self.trusted_providers:
            findings.append(f"untrusted_provider:{record.provider}")
            score += 0.40

        if not record.signed:
            findings.append("unsigned_model_artifact")
            score += 0.30

        if any(record.artifact_format.endswith(ext) for ext in UNSAFE_SERIALIZATION_FORMATS):
            findings.append(f"unsafe_pickle_format:{record.artifact_format}")
            score += 0.45

        if record.license not in ALLOWED_LICENSES:
            findings.append(f"unapproved_license:{record.license}")
            score += 0.25

        if record.verification_status != "verified":
            findings.append(f"verification_status:{record.verification_status}")
            score += 0.35

        score = min(1.0, score)
        if score >= 0.70:
            risk_level = "CRITICAL"
        elif score >= 0.40:
            risk_level = "HIGH"
        elif score >= 0.20:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        approved = risk_level in {"LOW", "MEDIUM"} and not any(
            f.startswith("unsafe_pickle_format") for f in findings
        )
        recommendation = (
            "APPROVE: Model meets supply-chain provenance and format requirements"
            if approved
            else f"REJECT: Model failed supply-chain risk gate ({', '.join(findings)})"
        )
        return SupplyChainRiskAssessment(
            model_id=record.model_id,
            approved=approved,
            risk_level=risk_level,
            risk_score=score,
            findings=findings,
            recommendation=recommendation,
        )

    def generate_sbom(self, model_id: str, *, include_dependencies: bool = True) -> SBOM:
        """Generate an SBOM incorporating tracked provenance for ``model_id``."""
        return self.sbom_generator.generate_sbom(
            model_id, include_dependencies=include_dependencies
        )


__all__ = [
    "ALLOWED_LICENSES",
    "ModelProvenanceRecord",
    "ModelProvenanceTracker",
    "SupplyChainRiskAssessment",
    "TRUSTED_PROVIDERS",
    "UNSAFE_SERIALIZATION_FORMATS",
]
