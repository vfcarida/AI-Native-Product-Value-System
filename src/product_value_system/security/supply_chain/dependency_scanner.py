"""Dependency vulnerability scanner and lockfile verification (OWASP LLM05)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.security.supply_chain.sbom_generator import SBOM, ComponentMetadata

_VER_NUM_RE = re.compile(r"\d+")
_PIN_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)==([^\s;#]+)")


@dataclass(frozen=True)
class VulnerabilityAdvisory:
    """Curated static CVE advisory entry for offline supply-chain scanning."""

    cve_id: str
    package: str
    affected_below: str
    severity: str  # LOW, MEDIUM, HIGH, CRITICAL
    summary: str


@dataclass(frozen=True)
class VulnerabilityFinding:
    """Matched vulnerability found in an installed dependency or SBOM component."""

    package: str
    installed_version: str
    cve_id: str
    severity: str
    fixed_in: str
    summary: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``VulnerabilityFinding`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "package": self.package,
            "installed_version": self.installed_version,
            "cve_id": self.cve_id,
            "severity": self.severity,
            "fixed_in": self.fixed_in,
            "summary": self.summary,
        }


@dataclass
class DependencyScanReport:
    """Aggregated outcome of dependency CVE scanning and lockfile pin audit."""

    passed: bool
    scanned_packages: int
    findings: list[VulnerabilityFinding] = field(default_factory=list)
    unpinned_entries: list[str] = field(default_factory=list)
    severity_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``DependencyScanReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "passed": self.passed,
            "scanned_packages": self.scanned_packages,
            "findings": [f.to_dict() for f in self.findings],
            "unpinned_entries": list(self.unpinned_entries),
            "severity_counts": dict(self.severity_counts),
        }


# Representative static CVE database for Python AI/ML supply-chain hygiene (offline, $0)
DEFAULT_ADVISORIES: tuple[VulnerabilityAdvisory, ...] = (
    VulnerabilityAdvisory(
        cve_id="CVE-2023-32681",
        package="requests",
        affected_below="2.31.0",
        severity="MEDIUM",
        summary="Proxy-Authorization header leak across redirects",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2024-35195",
        package="requests",
        affected_below="2.32.0",
        severity="MEDIUM",
        summary="TLS verification bypass on reused session",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2023-45803",
        package="urllib3",
        affected_below="2.0.7",
        severity="MEDIUM",
        summary="Request body not stripped on HTTP 303 redirect",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2024-26130",
        package="cryptography",
        affected_below="42.0.4",
        severity="HIGH",
        summary="NULL pointer dereference in PKCS12 serialization",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2024-34064",
        package="jinja2",
        affected_below="3.1.4",
        severity="MEDIUM",
        summary="XSS via xmlattr filter key injection",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2023-49081",
        package="aiohttp",
        affected_below="3.9.0",
        severity="MEDIUM",
        summary="HTTP request smuggling via malformed headers",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2023-36258",
        package="langchain",
        affected_below="0.0.312",
        severity="CRITICAL",
        summary="Arbitrary code execution in PALChain",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2023-4863",
        package="pillow",
        affected_below="10.0.1",
        severity="CRITICAL",
        summary="Heap buffer overflow in WebP decoder",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2024-47874",
        package="starlette",
        affected_below="0.40.0",
        severity="HIGH",
        summary="Denial of service via unbounded multipart form parsing",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2023-7018",
        package="transformers",
        affected_below="4.36.0",
        severity="HIGH",
        summary="Deserialization of untrusted model weights in checkpoint loader",
    ),
    VulnerabilityAdvisory(
        cve_id="CVE-2020-14343",
        package="pyyaml",
        affected_below="5.4.0",
        severity="CRITICAL",
        summary="Arbitrary code execution via unsafe YAML full_load",
    ),
)


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse version string into an integer tuple for deterministic comparison."""
    nums = [int(tok) for tok in _VER_NUM_RE.findall(version)]
    return tuple(nums) if nums else (0,)


class DependencyScanner:
    """
    Scan Python package versions, SBOMs, and lockfiles against known CVEs (OWASP LLM05).
    """

    def __init__(
        self,
        advisories: Sequence[VulnerabilityAdvisory] | None = None,
        *,
        fail_on_severities: Sequence[str] = ("HIGH", "CRITICAL"),
    ) -> None:
        self.advisories: list[VulnerabilityAdvisory] = list(advisories or DEFAULT_ADVISORIES)
        self.fail_on_severities: set[str] = {s.upper() for s in fail_on_severities}

    def scan_packages(self, packages: Mapping[str, str]) -> DependencyScanReport:
        """Scan a ``{package_name: version}`` mapping against the advisory catalog."""
        findings: list[VulnerabilityFinding] = []
        norm_pkgs = {k.strip().lower().replace("_", "-"): v.strip() for k, v in packages.items()}

        for adv in self.advisories:
            pkg_key = adv.package.strip().lower().replace("_", "-")
            if pkg_key not in norm_pkgs:
                continue
            installed = norm_pkgs[pkg_key]
            if parse_version_tuple(installed) < parse_version_tuple(adv.affected_below):
                findings.append(
                    VulnerabilityFinding(
                        package=pkg_key,
                        installed_version=installed,
                        cve_id=adv.cve_id,
                        severity=adv.severity.upper(),
                        fixed_in=adv.affected_below,
                        summary=adv.summary,
                    )
                )

        sev_counts: dict[str, int] = {}
        for f in findings:
            sev_counts[f.severity] = sev_counts.get(f.severity, 0) + 1

        passed = not any(f.severity in self.fail_on_severities for f in findings)
        return DependencyScanReport(
            passed=passed,
            scanned_packages=len(norm_pkgs),
            findings=findings,
            severity_counts=sev_counts,
        )

    def scan_sbom(self, sbom: SBOM, *, enrich: bool = True) -> DependencyScanReport:
        """Scan all dependency components in an ``SBOM`` and optionally populate CVEs."""
        dep_map: dict[str, str] = {}
        by_name: dict[str, ComponentMetadata] = {}
        for comp in sbom.components:
            if comp.type == "dependency":
                key = comp.name.strip().lower().replace("_", "-")
                dep_map[key] = comp.version
                by_name[key] = comp

        report = self.scan_packages(dep_map)
        if enrich:
            for finding in report.findings:
                comp_opt = by_name.get(finding.package)
                if comp_opt is not None and finding.cve_id not in comp_opt.vulnerabilities:
                    comp_opt.vulnerabilities.append(finding.cve_id)
        return report

    def scan_lockfile(self, lockfile_path: str | Path) -> DependencyScanReport:
        """Verify strict ``==`` pinning and scan all entries in a ``requirements.lock`` file."""
        path = Path(lockfile_path)
        if not path.is_file():
            raise FileNotFoundError(f"Lockfile not found: {path}")

        packages: dict[str, str] = {}
        unpinned: list[str] = []
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            m = _PIN_RE.match(line)
            if m:
                packages[m.group(1)] = m.group(2)
            else:
                unpinned.append(line)

        report = self.scan_packages(packages)
        report.unpinned_entries = unpinned
        if unpinned:
            report.passed = False
        return report


__all__ = [
    "DEFAULT_ADVISORIES",
    "DependencyScanReport",
    "DependencyScanner",
    "VulnerabilityAdvisory",
    "VulnerabilityFinding",
    "parse_version_tuple",
]
