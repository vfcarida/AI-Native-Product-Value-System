"""Contract tests for the immutable signed release supply chain (v7.1.0)."""

from __future__ import annotations

import importlib.util
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"
SECURITY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "security-scan.yml"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
NOTES_SCRIPT = REPO_ROOT / "scripts" / "build-release-notes.py"


def _load_release_notes_module() -> Any:
    spec = importlib.util.spec_from_file_location("build_release_notes", NOTES_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
def test_release_workflow_enforces_cosign_slsa_trivy_sbom_and_oidc_pypi() -> None:
    """release.yml pins all Actions, enforces pre-push Trivy, Cosign keyless & SLSA provenance."""
    assert RELEASE_WORKFLOW.is_file(), "Missing .github/workflows/release.yml"
    raw = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    wf = yaml.safe_load(raw)

    triggers = wf.get("on") or wf.get(True)
    assert "v*" in triggers["push"]["tags"]
    assert "workflow_dispatch" in triggers

    # Least-privilege top-level permissions & serialized release concurrency
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"]["cancel-in-progress"] is False

    jobs = wf["jobs"]
    for job_name in ("python-package", "container-release", "publish-pypi", "github-release"):
        assert job_name in jobs, f"Missing release job {job_name!r}"

    # Verify all 5 hardened container images are in the release matrix
    matrix_items = jobs["container-release"]["strategy"]["matrix"]["include"]
    matrix_names = {item["name"] for item in matrix_items}
    assert matrix_names == {
        "product-value-system",
        "pvs-web",
        "pvs-sandbox-python",
        "pvs-sandbox-typescript",
        "pvs-agent-sandbox",
    }

    # Verify Trivy blocking CVE gate occurs BEFORE GHCR push
    container_steps = jobs["container-release"]["steps"]
    step_names = [str(s.get("name", "")) for s in container_steps]
    trivy_idx = next(i for i, n in enumerate(step_names) if "Trivy CVE gate" in n)
    push_idx = next(i for i, n in enumerate(step_names) if "Push Zero-CVE" in n)
    cosign_idx = next(i for i, n in enumerate(step_names) if "Sign pushed GHCR digest" in n)
    attest_idx = next(i for i, n in enumerate(step_names) if "Attest SLSA" in n)
    assert trivy_idx < push_idx < cosign_idx < attest_idx

    # Verify OIDC keyless signing, SLSA provenance, CycloneDX + SPDX SBOMs, and opt-in PyPI
    for token in (
        "sigstore/cosign-installer@",
        "actions/attest-build-provenance@",
        "docker/metadata-action@",
        "anchore/sbom-action@",
        "pypa/gh-action-pypi-publish@",
        "softprops/action-gh-release@",
        "cosign sign --yes",
        "cosign sign-blob --yes",
        "SHA256SUMS.txt",
        "twine check --strict",
        "vars.ENABLE_PYPI_PUBLISH",
    ):
        assert token in raw, f"release.yml missing required supply-chain control: {token!r}"

    # Verify python-dist artifact stays separate from signatures/ for PyPI compatibility
    py_steps = jobs["python-package"]["steps"]
    dist_upload = next(
        s for s in py_steps if s.get("name") == "Upload Python distributions artifact"
    )
    assert dist_upload["with"]["path"] == "dist/*"
    assert "signatures/" in raw

    # Every external action is pinned to an immutable 40-char commit SHA
    uses_refs = re.findall(r"uses:\s*([^\s#]+)", raw)
    assert len(uses_refs) >= 15
    sha_re = re.compile(r"^[^@]+@[0-9a-f]{40}$")
    for ref in uses_refs:
        assert sha_re.match(ref), f"Unpinned action in release.yml: {ref}"


@pytest.mark.unit
def test_security_scan_sbom_job_is_read_only_and_pyproject_uses_pep639() -> None:
    """security-scan.yml sbom-generation uses read-only contents & pyproject uses PEP 639 SPDX."""
    sec_doc = yaml.safe_load(SECURITY_WORKFLOW.read_text(encoding="utf-8"))
    assert sec_doc["jobs"]["sbom-generation"]["permissions"] == {"contents": "read"}

    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))
    assert pyproject["project"]["license"] == "Apache-2.0"
    assert pyproject["project"]["license-files"] == ["LICENSE"]
    classifiers = pyproject["project"].get("classifiers", [])
    assert not any("License ::" in c for c in classifiers)
    assert "vfcarida.github.io" in pyproject["project"]["urls"]["Documentation"]


@pytest.mark.unit
def test_build_release_notes_extracts_changelog_and_renders_verification(tmp_path: Path) -> None:
    """scripts/build-release-notes.py extracts the target version and renders Cosign/SLSA docs."""
    mod = _load_release_notes_module()
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n"
        "## [Unreleased]\n\n"
        "## [7.1.0] - 2026-12-26\n\n"
        "### Added\n\n"
        "- Signed GHCR + Cosign + SLSA release pipeline.\n\n"
        "## [7.0.10] - 2026-12-25\n\n"
        "### Fixed\n\n"
        "- Prior patch.\n",
        encoding="utf-8",
    )
    digests = tmp_path / "container-digests.txt"
    digests.write_text(
        "ghcr.io/vfcarida/product-value-system@sha256:" + "a" * 64 + "\n"
        "ghcr.io/vfcarida/pvs-web@sha256:" + "b" * 64 + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "notes.md"

    rc = mod.main(
        [
            "--tag",
            "v7.1.0",
            "--repo",
            "vfcarida/AI-Native-Product-Value-System",
            "--changelog",
            str(changelog),
            "--digests",
            str(digests),
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    rendered = out.read_text(encoding="utf-8")
    assert "# Release v7.1.0" in rendered
    assert "Signed GHCR + Cosign + SLSA release pipeline." in rendered
    assert "Prior patch." not in rendered
    assert "cosign verify-blob" in rendered
    assert "gh attestation verify product_value_system-7.1.0-py3-none-any.whl" in rendered
    assert "ghcr.io/vfcarida/product-value-system@sha256:" + "a" * 64 in rendered
    assert "ghcr.io/vfcarida/pvs-web@sha256:" + "b" * 64 in rendered
