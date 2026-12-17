"""Automated remediation suggestion engine for diagnostic findings (W8-02).

Translates failed/warning health checks, root causes, and error messages into
prioritized, step-by-step remediation plans with copy-pasteable verification
commands and links to Google SRE troubleshooting runbooks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from product_value_system.diagnostics.health_checks.base import (
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.rca_engine import RootCause, RootCauseAnalyzer


@dataclass(frozen=True)
class RemediationStep:
    """Single actionable remediation step with a copy-paste command."""

    order: int
    title: str
    command: str
    explanation: str
    automated_safe: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize this step to a JSON-compatible dictionary."""
        return {
            "order": self.order,
            "title": self.title,
            "command": self.command,
            "explanation": self.explanation,
            "automated_safe": self.automated_safe,
        }


@dataclass
class RemediationPlan:
    """Prioritized remediation plan linking root cause to concrete recovery steps."""

    issue_id: str
    title: str
    priority: str
    category: str
    summary: str
    steps: list[RemediationStep] = field(default_factory=list)
    verification_command: str = "pvs-diagnose --category=all"
    documentation_link: str = "docs/troubleshooting/index.md"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this remediation plan to a JSON-compatible dictionary."""
        return {
            "issue_id": self.issue_id,
            "title": self.title,
            "priority": self.priority,
            "category": self.category,
            "summary": self.summary,
            "steps": [step.to_dict() for step in self.steps],
            "verification_command": self.verification_command,
            "documentation_link": self.documentation_link,
        }


_PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}

_SEVERITY_TO_PRIORITY = {
    "critical": "P0",
    "high": "P1",
    "medium": "P2",
    "low": "P3",
}


_PATTERN_TEMPLATES: dict[str, tuple[list[RemediationStep], str]] = {
    "adapter_authentication_failure": (
        [
            RemediationStep(
                order=1,
                title="Inspect configured provider environment variables",
                command=(
                    'python -c "import os; print([k for k in os.environ if '
                    "k.endswith('_API_KEY')])\""
                ),
                explanation=(
                    "Confirm which provider API key variables are exported without leaking values."
                ),
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Export a valid API key or enable offline mock mode",
                command="export ANTHROPIC_API_KEY='<your-anthropic-api-key>'",
                explanation="Set the required provider credential in your shell or secret store.",
            ),
            RemediationStep(
                order=3,
                title="Validate adapter diagnostics",
                command="pvs-diagnose --category=adapter --verbose",
                explanation="Confirm key prefix format and adapter initialization succeed.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=adapter",
    ),
    "provider_rate_limiting": (
        [
            RemediationStep(
                order=1,
                title="Verify routing fallback and caching configuration",
                command="pvs-diagnose --category=config --verbose",
                explanation=(
                    "Confirm prompt caching and multi-provider routing policies are valid."
                ),
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Enable multi-tier caching and backoff",
                command=("export PVS_CACHE_ENABLED=true && export PVS_ROUTING_STRATEGY=balanced"),
                explanation="Reduce duplicate upstream calls and automatically spill over on 429.",
            ),
        ],
        "pvs-diagnose --category=adapter --category=performance",
    ),
    "network_connectivity_timeout": (
        [
            RemediationStep(
                order=1,
                title="Check proxy and timeout environment settings",
                command=(
                    "python -c \"import os; print({k: os.getenv(k) for k in ('HTTP_PROXY', "
                    "'HTTPS_PROXY', 'NO_PROXY')})\""
                ),
                explanation="Identify unexpected proxy redirects or missing NO_PROXY entries.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Re-run network diagnostics with extended timeout",
                command="pvs-diagnose --category=network --timeout=60 --verbose",
                explanation="Isolate DNS, TLS, loopback, and egress policy checks individually.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=network",
    ),
    "dns_or_tls_failure": (
        [
            RemediationStep(
                order=1,
                title="Verify Python TLS CA bundle",
                command='python -c "import ssl; print(ssl.get_default_verify_paths())"',
                explanation="Confirm OpenSSL points to an existing CA certificate file.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Test local DNS resolution",
                command=(
                    "python -c \"import socket; print(socket.getaddrinfo('localhost', 443)[:2])\""
                ),
                explanation=(
                    "Validate local resolver responsiveness before testing external hosts."
                ),
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=network --verbose",
    ),
    "configuration_or_schema_error": (
        [
            RemediationStep(
                order=1,
                title="Validate requirements lockfile parity",
                command="python scripts/generate-lockfile.py --check",
                explanation="Ensure core dependencies in pyproject.toml match requirements.lock.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Inspect failing configuration files",
                command="pvs-diagnose --category=config --verbose",
                explanation="Print exact YAML/TOML/JSON syntax or schema mismatch details.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=config",
    ),
    "security_policy_or_owasp_control": (
        [
            RemediationStep(
                order=1,
                title="Run Cedar policy and OWASP security verification suites",
                command="pytest tests/policy/ tests/security/test_owasp_complete.py -q",
                explanation="Validate authorization policy behavior and OWASP LLM 10/10 controls.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Verify prompt injection and secret detector status",
                command="pvs-diagnose --category=integration --verbose",
                explanation="Inspect security subsystem health and rule calibration.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=integration",
    ),
    "zero_trust_sandbox_violation": (
        [
            RemediationStep(
                order=1,
                title="Audit Zero-Trust sandbox posture",
                command="pytest tests/security/test_zero_trust_sandbox.py -q",
                explanation="Verify gVisor runtimeClass, Seccomp, AppArmor, and Falco rules.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Inspect Helm security values",
                command="pvs-diagnose --category=config --verbose",
                explanation="Confirm runAsNonRoot, readOnlyRootFilesystem, and drop ALL caps.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=integration",
    ),
    "resource_or_memory_exhaustion": (
        [
            RemediationStep(
                order=1,
                title="Profile local performance and resource headroom",
                command="pvs-diagnose --category=performance --verbose",
                explanation="Identify memory, disk, or latency bottlenecks immediately.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Clear temporary build caches and bound L1 cache size",
                command="export PVS_L1_CACHE_MAX_ENTRIES=2000",
                explanation="Keep in-memory cache footprint strictly bounded under load.",
            ),
        ],
        "pvs-diagnose --category=performance",
    ),
    "latency_or_slo_budget_degradation": (
        [
            RemediationStep(
                order=1,
                title="Inspect SLO configuration and latency checks",
                command="pvs-diagnose --category=performance --verbose",
                explanation=(
                    "Measure L1 cache, routing classifier, and guardrail hot-path latency."
                ),
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Verify canary health and rollback readiness",
                command="pytest tests/deployment/ -q",
                explanation="Ensure progressive delivery gates and rollback hooks are intact.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=performance",
    ),
    "orchestration_or_saga_failure": (
        [
            RemediationStep(
                order=1,
                title="Run workflow, state-machine, and Saga integration checks",
                command="pvs-diagnose --category=integration --verbose",
                explanation="Verify DAG execution, checkpointing, and compensation rollback.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Execute Saga & Workflow regression tests",
                command="pytest tests/orchestrator/ -q",
                explanation="Confirm orchestrator invariants and compensation idempotency.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=integration",
    ),
    "database_or_migration_failure": (
        [
            RemediationStep(
                order=1,
                title="Validate SQL migration scripts (001-009)",
                command="pvs-diagnose --category=dependency --verbose",
                explanation=(
                    "Confirm all PostgreSQL migrations are present and syntactically valid."
                ),
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Check migration idempotency markers",
                command="pytest tests/security/ tests/outcomes/ -q",
                explanation="Verify persistence schemas align with application models.",
                automated_safe=True,
            ),
        ],
        "pvs-diagnose --category=dependency",
    ),
    "dependency_or_runtime_mismatch": (
        [
            RemediationStep(
                order=1,
                title="Verify Python version and installed extras",
                command="python --version && pvs-diagnose --category=dependency --verbose",
                explanation="Identify missing runtime packages or incompatible Python versions.",
                automated_safe=True,
            ),
            RemediationStep(
                order=2,
                title="Install project with development and diagnostics extras",
                command="pip install -e .[dev,diagnostics,docs]",
                explanation="Restore all required libraries in the active virtual environment.",
            ),
        ],
        "pvs-diagnose --category=dependency",
    ),
}


class RemediationEngine:
    """Generate prioritized, copy-pasteable remediation plans from diagnostic outputs."""

    def __init__(self, rca_analyzer: RootCauseAnalyzer | None = None) -> None:
        self._rca = rca_analyzer or RootCauseAnalyzer()

    def suggest(
        self,
        check_results: list[HealthCheckResult],
        root_causes: list[RootCause] | None = None,
    ) -> list[RemediationPlan]:
        """Build deduplicated remediation plans for failed/warning checks and root causes.

        Args:
            check_results: Executed health check results.
            root_causes: Optional pre-computed root causes; computed automatically if omitted.

        Returns:
            List of ``RemediationPlan`` instances ordered by priority (``P0`` first).
        """
        resolved_causes = (
            root_causes if root_causes is not None else self._rca.analyze(check_results)
        )
        plans: list[RemediationPlan] = []
        seen_ids: set[str] = set()

        for cause in resolved_causes:
            if cause.pattern_id in seen_ids:
                continue
            seen_ids.add(cause.pattern_id)
            plans.append(self._plan_from_root_cause(cause))

        # Include explicit check-level remediation hints if no RCA pattern covered them
        covered_checks = {name for cause in resolved_causes for name in cause.affected_checks}
        for res in check_results:
            if res.status not in {HealthCheckStatus.FAILED, HealthCheckStatus.WARNING}:
                continue
            if res.name in covered_checks or not res.remediation_hint:
                continue
            issue_id = f"check_{res.name.lower()}"
            if issue_id in seen_ids:
                continue
            seen_ids.add(issue_id)
            plans.append(
                RemediationPlan(
                    issue_id=issue_id,
                    title=f"Remediate {res.name}",
                    priority="P1" if res.status is HealthCheckStatus.FAILED else "P2",
                    category=res.category.value,
                    summary=res.message,
                    steps=[
                        RemediationStep(
                            order=1,
                            title=f"Apply remediation for {res.name}",
                            command=res.remediation_hint,
                            explanation=res.message,
                        )
                    ],
                    verification_command=f"pvs-diagnose --category={res.category.value}",
                    documentation_link=res.documentation_link or "docs/troubleshooting/index.md",
                )
            )

        return sorted(
            plans,
            key=lambda p: (_PRIORITY_ORDER.get(p.priority, 99), p.issue_id),
        )

    def suggest_for_error(self, error_message: str) -> list[RemediationPlan]:
        """Generate remediation plans directly from a raw error message string.

        Args:
            error_message: Exception text, HTTP status message, or log line.

        Returns:
            Ranked list of ``RemediationPlan`` instances.
        """
        causes = self._rca.analyze_error_message(error_message)
        return [self._plan_from_root_cause(cause) for cause in causes]

    def format_actionable_guide(self, plans: list[RemediationPlan]) -> str:
        """Render remediation plans as a concise plain-text playbook."""
        if not plans:
            return "All diagnostic checks are healthy; no remediation actions required."

        lines: list[str] = []
        for plan in plans:
            lines.append(f"[{plan.priority}] {plan.title} ({plan.category})")
            lines.append(f"  Summary: {plan.summary}")
            for step in plan.steps:
                lines.append(f"  {step.order}. {step.title}")
                lines.append(f"     $ {step.command}")
            lines.append(f"  Verify:  $ {plan.verification_command}")
            lines.append(f"  Runbook: {plan.documentation_link}")
            lines.append("")
        return "\n".join(lines).rstrip()

    @staticmethod
    def _plan_from_root_cause(cause: RootCause) -> RemediationPlan:
        """Convert a ``RootCause`` into a structured ``RemediationPlan``."""
        template = _PATTERN_TEMPLATES.get(cause.pattern_id)
        if template is not None:
            steps, verify_cmd = template
            resolved_steps = list(steps)
        else:
            verify_cmd = "pvs-diagnose --category=all --verbose"
            resolved_steps = [
                RemediationStep(
                    order=idx + 1,
                    title=f"Remediation step {idx + 1}",
                    command=text,
                    explanation=cause.description,
                )
                for idx, text in enumerate(cause.remediation)
            ]

        return RemediationPlan(
            issue_id=cause.pattern_id,
            title=cause.title,
            priority=_SEVERITY_TO_PRIORITY.get(cause.severity, "P2"),
            category=cause.category,
            summary=cause.description,
            steps=resolved_steps,
            verification_command=verify_cmd,
            documentation_link=cause.documentation_link,
        )


__all__ = [
    "RemediationEngine",
    "RemediationPlan",
    "RemediationStep",
]
