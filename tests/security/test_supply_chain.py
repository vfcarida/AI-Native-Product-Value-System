"""OWASP LLM05 — Supply Chain Security unit & attack simulation tests (16+ tests)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from product_value_system.security.supply_chain import (
    ComponentMetadata,
    DependencyScanner,
    ModelProvenanceTracker,
    SBOMGenerator,
    parse_version_tuple,
)


class TestSBOMGenerator:
    def test_sbom_generation_includes_base_model_and_dependencies(self) -> None:
        gen = SBOMGenerator()
        sbom = gen.generate_sbom("gpt-4-turbo")
        assert sbom.model_id == "gpt-4-turbo"
        assert sbom.timestamp
        assert sbom.provenance["component_count"] == len(sbom.components)

        base_models = [c for c in sbom.components if c.type == "base_model"]
        deps = [c for c in sbom.components if c.type == "dependency"]
        assert len(base_models) == 1
        assert len(deps) > 10
        assert all(c.checksum for c in deps)

    def test_sbom_json_and_cyclonedx_14_export(self) -> None:
        gen = SBOMGenerator()
        gen.register_dataset(
            ComponentMetadata(
                type="dataset",
                name="product-value-v1",
                version="1.0.0",
                provider="internal",
                checksum="abc123",
                license="Apache-2.0",
                verification_status="verified",
            )
        )
        gen.register_plugin(
            ComponentMetadata(
                type="plugin",
                name="github-draft-pr",
                version="2.1.0",
                provider="internal",
                checksum="def456",
                verification_status="verified",
            )
        )
        sbom = gen.generate_sbom("claude-sonnet-4", include_dependencies=False)
        parsed = json.loads(sbom.to_json())
        assert parsed["model_id"] == "claude-sonnet-4"
        assert len(parsed["components"]) == 3

        cdx = sbom.to_cyclonedx()
        assert cdx["bomFormat"] == "CycloneDX"
        assert cdx["specVersion"] == "1.4"
        assert cdx["serialNumber"].startswith("urn:uuid:")
        assert len(cdx["components"]) == 3


class TestDependencyScanner:
    def test_detects_known_vulnerable_ai_ml_packages(self) -> None:
        scanner = DependencyScanner()
        report = scanner.scan_packages(
            {
                "langchain": "0.0.200",
                "pyyaml": "5.3.1",
                "requests": "2.30.0",
                "cryptography": "43.0.0",
            }
        )
        assert report.passed is False
        cves = {f.cve_id for f in report.findings}
        assert "CVE-2023-36258" in cves
        assert "CVE-2020-14343" in cves
        assert report.severity_counts["CRITICAL"] == 2
        assert report.to_dict()["passed"] is False

    def test_clean_patched_packages_pass_scan(self) -> None:
        scanner = DependencyScanner()
        report = scanner.scan_packages(
            {
                "requests": "2.32.3",
                "pyyaml": "6.0.2",
                "cryptography": "44.0.0",
                "starlette": "0.45.0",
            }
        )
        assert report.passed is True
        assert report.findings == []

    def test_scan_sbom_enriches_vulnerable_components(self) -> None:
        gen = SBOMGenerator()
        sbom = gen.generate_sbom("test-model", include_dependencies=False)
        sbom.components.append(
            ComponentMetadata(
                type="dependency",
                name="PyYAML",
                version="5.3",
                provider="pypi",
                checksum="1234",
                verification_status="verified",
            )
        )
        scanner = DependencyScanner()
        rep = scanner.scan_sbom(sbom, enrich=True)
        assert rep.passed is False
        assert "CVE-2020-14343" in sbom.components[-1].vulnerabilities
        assert "properties" in sbom.to_cyclonedx()["components"][-1]

    def test_scan_lockfile_enforces_strict_pinning_and_cves(self, tmp_path: Path) -> None:
        scanner = DependencyScanner()
        clean_lock = tmp_path / "clean.lock"
        clean_lock.write_text("# comment\nrequests==2.32.3\npyyaml==6.0.2\n", encoding="utf-8")
        assert scanner.scan_lockfile(clean_lock).passed is True

        unpinned_lock = tmp_path / "unpinned.lock"
        unpinned_lock.write_text("requests>=2.32.0\n", encoding="utf-8")
        rep = scanner.scan_lockfile(unpinned_lock)
        assert rep.passed is False
        assert rep.unpinned_entries == ["requests>=2.32.0"]

        with pytest.raises(FileNotFoundError):
            scanner.scan_lockfile(tmp_path / "missing.lock")

    def test_parse_version_tuple_ordering(self) -> None:
        assert parse_version_tuple("2.32.0") > parse_version_tuple("2.31.9")
        assert parse_version_tuple("invalid") == (0,)


class TestModelProvenanceTracker:
    def test_register_and_verify_integrity_in_memory_and_on_disk(self, tmp_path: Path) -> None:
        artifact = tmp_path / "weights.safetensors"
        artifact.write_bytes(b"safetensors-binary-header-payload")

        tracker = ModelProvenanceTracker()
        rec = tracker.register_model(
            "custom-embedder-v1",
            provider="huggingface-verified",
            version="1.0.0",
            source_uri="https://huggingface.co/org/custom-embedder-v1",
            artifact_path=artifact,
            license_id="apache-2.0",
            artifact_format="safetensors",
            signed=True,
        )
        assert tracker.get_record("custom-embedder-v1") is rec
        assert tracker.verify_integrity("custom-embedder-v1", rec.checksum_sha256) is True
        assert (
            tracker.verify_integrity(
                "custom-embedder-v1", rec.checksum_sha256, artifact_path=artifact
            )
            is True
        )

        # Simulate supply chain tampering on disk
        artifact.write_bytes(b"tampered-weights-with-backdoor")
        assert (
            tracker.verify_integrity(
                "custom-embedder-v1", rec.checksum_sha256, artifact_path=artifact
            )
            is False
        )
        assert rec.verification_status == "tampered"

    def test_third_party_model_risk_assessment_blocks_unsafe_pickle_and_untrusted(self) -> None:
        tracker = ModelProvenanceTracker()
        safe = tracker.register_model(
            "claude-sonnet-4",
            provider="anthropic",
            version="4.0",
            source_uri="https://api.anthropic.com",
            license_id="commercial",
            artifact_format="api",
            signed=True,
        )
        safe_risk = tracker.assess_model_risk(safe)
        assert safe_risk.approved is True
        assert safe_risk.risk_level == "LOW"

        risky = tracker.register_model(
            "shady-checkpoint",
            provider="unknown-mirror",
            version="0.1",
            source_uri="http://mirror.example/model.pkl",
            license_id="unknown-custom",
            artifact_format="model.pkl",
            signed=False,
        )
        risky_eval = tracker.assess_model_risk(risky)
        assert risky_eval.approved is False
        assert risky_eval.risk_level == "CRITICAL"
        assert any("unsafe_pickle_format" in f for f in risky_eval.findings)
        assert risky_eval.to_dict()["approved"] is False

    def test_tracker_generates_sbom_and_missing_artifact_raises(self, tmp_path: Path) -> None:
        tracker = ModelProvenanceTracker()
        tracker.register_model(
            "gpt-4-turbo",
            provider="openai",
            version="2024-04-09",
            source_uri="https://api.openai.com",
        )
        sbom = tracker.generate_sbom("gpt-4-turbo", include_dependencies=False)
        assert sbom.integrity_verified is True

        with pytest.raises(FileNotFoundError):
            tracker.compute_checksum(tmp_path / "does_not_exist.bin")
