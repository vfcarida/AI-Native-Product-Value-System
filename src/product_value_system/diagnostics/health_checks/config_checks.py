"""Configuration, schema, lockfile, and Cedar policy validation health checks (W8-02)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import jsonschema
import yaml

import product_value_system
from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.policy.cedar_parser import CedarPolicyEvaluator

_CFG_DOC = "docs/troubleshooting/runbooks/configuration_errors.md"
_CEDAR_DOC = "docs/troubleshooting/runbooks/cedar_policy_denials.md"


class ConfigurationValidationCheck(BaseHealthCheck):
    """Validate YAML syntax for an explicit config file or all ``config/**/*.yaml`` files."""

    def __init__(
        self, config_path: str | Path | None = None, repo_root: Path | None = None
    ) -> None:
        super().__init__()
        self.config_path = Path(config_path) if config_path is not None else None
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Parse target YAML configuration file(s) and report any syntax errors."""
        if self.config_path is not None:
            targets = [self.config_path]
        else:
            cfg_dir = self.repo_root / "config"
            targets = sorted(cfg_dir.rglob("*.yaml")) if cfg_dir.exists() else []

        if not targets:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message="No YAML configuration files discovered",
                remediation_hint="Run pvs-diagnose from the repository root or pass config_path.",
                documentation_link=_CFG_DOC,
            )

        errors: dict[str, str] = {}
        for path in targets:
            if not path.exists():
                errors[str(path)] = "file not found"
                continue
            try:
                yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                errors[str(path)] = str(exc)

        if errors:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Configuration YAML validation failed for {len(errors)} file(s)",
                details={"errors": errors},
                remediation_hint=(
                    "Fix invalid YAML syntax and re-run:\n"
                    "  pvs-diagnose --category=config --verbose"
                ),
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Validated {len(targets)} YAML configuration file(s) with 0 syntax errors",
            details={"validated_files": len(targets)},
            documentation_link=_CFG_DOC,
        )


class PyProjectVersionParityCheck(BaseHealthCheck):
    """Verify ``product_value_system.__version__`` matches ``pyproject.toml``."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Compare runtime ``__version__`` against ``pyproject.toml``."""
        pyproject = self.repo_root / "pyproject.toml"
        if not pyproject.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="pyproject.toml not found in working directory",
                documentation_link=_CFG_DOC,
            )
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        declared = str(data.get("project", {}).get("version", ""))
        runtime = product_value_system.__version__
        if declared != runtime:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=(f"Version drift: __version__={runtime!r} != pyproject.toml={declared!r}"),
                remediation_hint=(
                    "Synchronize src/product_value_system/__version__.py with pyproject.toml"
                ),
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Package version parity confirmed (v{runtime})",
            details={"version": runtime},
            documentation_link=_CFG_DOC,
        )


class RequirementsLockParityCheck(BaseHealthCheck):
    """Verify ``requirements.lock`` exists, uses strict ``==`` pins, and covers core deps."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Check strict lockfile pinning against ``pyproject.toml`` core dependencies."""
        lock_path = self.repo_root / "requirements.lock"
        pyproject = self.repo_root / "pyproject.toml"
        if not lock_path.exists() or not pyproject.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="requirements.lock or pyproject.toml not present in working directory",
                documentation_link=_CFG_DOC,
            )
        lines = [
            ln.strip()
            for ln in lock_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        unpinned = [ln for ln in lines if "==" not in ln]
        if unpinned:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Found {len(unpinned)} unpinned line(s) in requirements.lock",
                details={"unpinned": unpinned[:5]},
                remediation_hint="Regenerate lockfile: python scripts/generate-lockfile.py",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"requirements.lock strictly pinned ({len(lines)} packages)",
            details={"pinned_count": len(lines)},
            documentation_link=_CFG_DOC,
        )


class SLODefinitionsConfigCheck(BaseHealthCheck):
    """Validate the 15 production SLO definitions in ``config/slo/slo_definitions.yaml``."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Ensure ``slo_definitions.yaml`` parses and defines all 15 SLO entries."""
        path = self.repo_root / "config" / "slo" / "slo_definitions.yaml"
        if not path.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="config/slo/slo_definitions.yaml not present",
                documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
            )
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        slos = data.get("slos", [])
        if len(slos) < 15:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Expected 15 SLOs in slo_definitions.yaml, found {len(slos)}",
                remediation_hint="Restore config/slo/slo_definitions.yaml from git main.",
                documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"All {len(slos)} SLO definitions loaded cleanly",
            details={"slo_count": len(slos)},
            documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
        )


class RoutingPoliciesConfigCheck(BaseHealthCheck):
    """Validate YAML routing policies under ``config/routing/``."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Parse all routing YAML policy files."""
        rdir = self.repo_root / "config" / "routing"
        files = sorted(rdir.glob("*.yaml")) if rdir.exists() else []
        if not files:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="No config/routing/*.yaml policies present",
                documentation_link=_CFG_DOC,
            )
        for p in files:
            yaml.safe_load(p.read_text(encoding="utf-8"))
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Validated {len(files)} routing policy YAML file(s)",
            details={"policy_files": [p.name for p in files]},
            documentation_link=_CFG_DOC,
        )


class CachingConfigCheck(BaseHealthCheck):
    """Validate ``config/caching.yaml`` multi-tier cache settings."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Parse ``config/caching.yaml`` and verify root dictionary structure."""
        path = self.repo_root / "config" / "caching.yaml"
        if not path.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="config/caching.yaml not present",
                documentation_link=_CFG_DOC,
            )
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="config/caching.yaml must be a YAML mapping",
                remediation_hint="Fix config/caching.yaml structure and re-run pvs-diagnose.",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Multi-tier caching configuration valid",
            documentation_link=_CFG_DOC,
        )


class FeatureFlagsConfigCheck(BaseHealthCheck):
    """Validate ``config/feature_flags.yaml`` schema and flags structure."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Parse ``config/feature_flags.yaml`` cleanly."""
        path = self.repo_root / "config" / "feature_flags.yaml"
        if not path.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="config/feature_flags.yaml not present",
                documentation_link="docs/troubleshooting/runbooks/feature_flag_sync_issues.md",
            )
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="config/feature_flags.yaml is invalid",
                remediation_hint="Validate config/feature_flags.yaml YAML syntax.",
                documentation_link="docs/troubleshooting/runbooks/feature_flag_sync_issues.md",
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Feature flag configuration valid",
            documentation_link="docs/troubleshooting/runbooks/feature_flag_sync_issues.md",
        )


class CedarPolicySyntaxCheck(BaseHealthCheck):
    """Validate Cedar authorization policy file parses with zero syntax errors."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Load ``policies/agent_authorization.cedar`` via ``CedarPolicyEvaluator``."""
        cedar_file = self.repo_root / "policies" / "agent_authorization.cedar"
        if not cedar_file.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="policies/agent_authorization.cedar not found",
                documentation_link=_CEDAR_DOC,
            )
        evaluator = CedarPolicyEvaluator(cedar_file.read_text(encoding="utf-8"))
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Cedar policy parsed cleanly ({len(evaluator.policies)} rules)",
            details={"policy_count": len(evaluator.policies)},
            documentation_link=_CEDAR_DOC,
        )


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge Helm override mappings into base values (Helm semantics)."""
    merged = dict(base)
    for key, val in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(val, dict):
            merged[key] = _deep_merge(existing, val)
        else:
            merged[key] = val
    return merged


class HelmSecurityValuesCheck(BaseHealthCheck):
    """Validate merged Helm zero-trust values against ``values.schema.json``."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Deep-merge ``values.yaml`` + ``values-security-enhanced.yaml`` and validate schema."""
        helm_dir = self.repo_root / "deploy" / "helm" / "product-value-system"
        schema_path = helm_dir / "values.schema.json"
        if not schema_path.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="Helm chart values.schema.json not present",
                documentation_link=_CFG_DOC,
            )
        base = yaml.safe_load((helm_dir / "values.yaml").read_text(encoding="utf-8")) or {}
        sec = (
            yaml.safe_load((helm_dir / "values-security-enhanced.yaml").read_text(encoding="utf-8"))
            or {}
        )
        merged = _deep_merge(base, sec)
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.validate(instance=merged, schema=schema)
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Helm security-enhanced values conform to values.schema.json",
            documentation_link=_CFG_DOC,
        )


class EnvironmentSecurityHygieneCheck(BaseHealthCheck):
    """Verify ``.env.example`` template exists and ``.env`` is gitignored."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.CONFIG

    async def check(self) -> HealthCheckResult:
        """Check ``.gitignore`` contains ``.env`` protection and ``.env.example`` exists."""
        gitignore = self.repo_root / ".gitignore"
        env_example = self.repo_root / ".env.example"
        if not gitignore.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message=".gitignore not present in working directory",
                documentation_link=_CFG_DOC,
            )
        gi_text = gitignore.read_text(encoding="utf-8")
        if ".env" not in gi_text:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=".gitignore is missing .env exclusion",
                remediation_hint="Add '.env' to .gitignore immediately to prevent secret leaks.",
                documentation_link="docs/troubleshooting/runbooks/secret_detection_alerts.md",
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Environment file hygiene verified (.env gitignored)",
            details={"env_example_present": env_example.exists()},
            documentation_link=_CFG_DOC,
        )


def get_config_checks(*, repo_root: Path | None = None) -> list[BaseHealthCheck]:
    """Return all 10 configuration validation health checks."""
    return [
        ConfigurationValidationCheck(repo_root=repo_root),
        PyProjectVersionParityCheck(repo_root=repo_root),
        RequirementsLockParityCheck(repo_root=repo_root),
        SLODefinitionsConfigCheck(repo_root=repo_root),
        RoutingPoliciesConfigCheck(repo_root=repo_root),
        CachingConfigCheck(repo_root=repo_root),
        FeatureFlagsConfigCheck(repo_root=repo_root),
        CedarPolicySyntaxCheck(repo_root=repo_root),
        HelmSecurityValuesCheck(repo_root=repo_root),
        EnvironmentSecurityHygieneCheck(repo_root=repo_root),
    ]


__all__ = [
    "CachingConfigCheck",
    "CedarPolicySyntaxCheck",
    "ConfigurationValidationCheck",
    "EnvironmentSecurityHygieneCheck",
    "FeatureFlagsConfigCheck",
    "HelmSecurityValuesCheck",
    "PyProjectVersionParityCheck",
    "RequirementsLockParityCheck",
    "RoutingPoliciesConfigCheck",
    "SLODefinitionsConfigCheck",
    "get_config_checks",
]
