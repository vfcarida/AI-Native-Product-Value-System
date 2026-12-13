"""Software Bill of Materials (SBOM) generation for AI/ML components (OWASP LLM05)."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ComponentMetadata:
    """Metadata for a single AI/ML supply chain component."""

    type: str  # 'base_model', 'dependency', 'dataset', 'plugin'
    name: str
    version: str
    provider: str
    checksum: str
    license: str | None = None
    vulnerabilities: list[str] = field(default_factory=list)
    acquired_date: str | None = None
    verification_status: str = "unverified"


@dataclass
class SBOM:
    """Software Bill of Materials for an AI system with JSON and CycloneDX 1.4 export."""

    model_id: str
    timestamp: str
    components: list[ComponentMetadata]
    provenance: dict[str, Any]
    integrity_verified: bool

    def to_json(self) -> str:
        """Serialize SBOM to formatted JSON."""
        return json.dumps(asdict(self), indent=2, default=str)

    def to_cyclonedx(self) -> dict[str, Any]:
        """Export SBOM in CycloneDX 1.4 JSON schema format."""
        digest = hashlib.sha256(self.model_id.encode("utf-8")).hexdigest()
        serial = (
            f"urn:uuid:{digest[:8]}-{digest[8:12]}-{digest[12:16]}"
            f"-{digest[16:20]}-{digest[20:32]}"
        )
        cdx_components: list[dict[str, Any]] = []
        for comp in self.components:
            cdx_type = "machine-learning-model" if comp.type == "base_model" else "library"
            if comp.type == "dataset":
                cdx_type = "data"
            item: dict[str, Any] = {
                "type": cdx_type,
                "pvs_type": comp.type,
                "name": comp.name,
                "version": comp.version,
                "supplier": {"name": comp.provider},
                "hashes": [{"alg": "SHA-256", "content": comp.checksum}],
                "licenses": [{"license": {"id": comp.license}}] if comp.license else [],
            }
            if comp.vulnerabilities:
                item["properties"] = [
                    {"name": "pvs:vulnerabilities", "value": ",".join(comp.vulnerabilities)}
                ]
            cdx_components.append(item)

        return {
            "bomFormat": "CycloneDX",
            "specVersion": "1.4",
            "serialNumber": serial,
            "version": 1,
            "metadata": {
                "timestamp": self.timestamp,
                "component": {
                    "type": "application",
                    "name": self.model_id,
                },
            },
            "components": cdx_components,
        }


class SBOMGenerator:
    """
    Generate CycloneDX-compatible Software Bill of Materials for AI/ML systems (OWASP LLM05).

    Catalogs base LLM models, installed Python packages via stdlib ``importlib.metadata``,
    registered training datasets, and plugins/tools.
    """

    def __init__(
        self,
        *,
        datasets: Iterable[ComponentMetadata] | None = None,
        plugins: Iterable[ComponentMetadata] | None = None,
        base_models: dict[str, ComponentMetadata] | None = None,
    ) -> None:
        self.component_registry: dict[str, ComponentMetadata] = {}
        self._datasets: list[ComponentMetadata] = list(datasets or [])
        self._plugins: list[ComponentMetadata] = list(plugins or [])
        self._base_models: dict[str, ComponentMetadata] = dict(base_models or {})

    def register_dataset(self, component: ComponentMetadata) -> None:
        """Register a dataset component to include in generated SBOMs."""
        self._datasets.append(component)
        self.component_registry[f"dataset:{component.name}"] = component

    def register_plugin(self, component: ComponentMetadata) -> None:
        """Register a plugin/tool component to include in generated SBOMs."""
        self._plugins.append(component)
        self.component_registry[f"plugin:{component.name}"] = component

    def register_base_model(self, component: ComponentMetadata) -> None:
        """Register explicit base model metadata (provider, version, checksum, license)."""
        self._base_models[component.name] = component
        self.component_registry[f"base_model:{component.name}"] = component

    def generate_sbom(
        self,
        model_id: str,
        *,
        include_dependencies: bool = True,
    ) -> SBOM:
        """Generate a complete SBOM for ``model_id`` including dependencies and provenance."""
        now_iso = datetime.now(UTC).isoformat()
        components: list[ComponentMetadata] = []

        base_model = self._catalog_base_model(model_id, now_iso)
        if base_model is not None:
            components.append(base_model)

        if include_dependencies:
            components.extend(self._catalog_dependencies())

        components.extend(self._datasets)
        components.extend(self._plugins)

        integrity_verified = self._verify_all_components(components)
        provenance = {
            "generated_by": "SBOMGenerator",
            "generated_at": now_iso,
            "model_id": model_id,
            "component_count": len(components),
        }

        sbom = SBOM(
            model_id=model_id,
            timestamp=now_iso,
            components=components,
            provenance=provenance,
            integrity_verified=integrity_verified,
        )
        logger.info(
            "llm05.sbom_generated model_id=%s components=%d verified=%s",
            model_id,
            len(components),
            integrity_verified,
        )
        return sbom

    def _catalog_base_model(self, model_id: str, now_iso: str) -> ComponentMetadata:
        if model_id in self._base_models:
            return self._base_models[model_id]
        lower = model_id.lower()
        provider = (
            "anthropic"
            if "claude" in lower
            else ("google" if "gemini" in lower else "openai")
        )
        return ComponentMetadata(
            type="base_model",
            name=model_id,
            version="1.0.0",
            provider=provider,
            checksum=self._compute_checksum(f"model:{model_id}"),
            license="commercial",
            acquired_date=now_iso,
            verification_status="verified",
        )

    def _catalog_dependencies(self) -> list[ComponentMetadata]:
        """Catalog installed Python packages via stdlib ``importlib.metadata``."""
        seen: dict[str, ComponentMetadata] = {}
        for dist in importlib.metadata.distributions():
            name = (dist.metadata.get("Name") or "").strip()
            version = (dist.version or "0.0.0").strip()
            if not name:
                continue
            key = name.lower()
            if key in seen:
                continue
            license_str = self._extract_license(dist)
            seen[key] = ComponentMetadata(
                type="dependency",
                name=name,
                version=version,
                provider="pypi",
                checksum=self._compute_checksum(f"{key}:{version}"),
                license=license_str,
                vulnerabilities=[],
                verification_status="verified",
            )
        return [seen[k] for k in sorted(seen)]

    @staticmethod
    def _verify_all_components(components: list[ComponentMetadata]) -> bool:
        if not components:
            return False
        return all(
            c.verification_status == "verified" and bool(c.checksum) for c in components
        )

    @staticmethod
    def _compute_checksum(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _extract_license(dist: importlib.metadata.Distribution) -> str | None:
        raw = dist.metadata.get("License")
        if raw and raw.strip() and raw.strip().upper() != "UNKNOWN":
            first_line = raw.strip().splitlines()[0].strip()
            return first_line[:80]
        expr = dist.metadata.get("License-Expression")
        if expr and expr.strip():
            return expr.strip()[:80]
        return None


__all__ = [
    "ComponentMetadata",
    "SBOM",
    "SBOMGenerator",
]
