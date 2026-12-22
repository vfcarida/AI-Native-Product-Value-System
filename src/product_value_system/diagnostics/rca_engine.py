"""Automated Root Cause Analysis (RCA) engine for diagnostic failures (W8-02).

Correlates failed health checks, error messages, and Wave 5 telemetry snapshots
against 12 production failure patterns to rank probable root causes by confidence
and provide actionable remediation steps with troubleshooting runbook links.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from product_value_system.diagnostics.health_checks.base import (
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)


@dataclass(frozen=True)
class TelemetrySnapshot:
    """Point-in-time production telemetry metrics for RCA correlation."""

    error_rate: float = 0.0
    p95_latency_ms: float = 0.0
    memory_usage_pct: float = 0.0
    slo_burn_rate: float = 0.0
    cache_hit_rate: float = 1.0
    rate_limit_429_count: int = 0
    falco_alert_count: int = 0


@dataclass
class RootCause:
    """Identified root cause with confidence score, evidence, and remediation steps."""

    pattern_id: str
    category: str
    title: str
    description: str
    confidence: float
    evidence: list[str] = field(default_factory=list)
    remediation: list[str] = field(default_factory=list)
    documentation_link: str = "docs/troubleshooting/index.md"
    affected_checks: list[str] = field(default_factory=list)
    severity: str = "high"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this root cause to a JSON-compatible dictionary."""
        return {
            "pattern_id": self.pattern_id,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "confidence": round(self.confidence, 3),
            "severity": self.severity,
            "evidence": list(self.evidence),
            "remediation": list(self.remediation),
            "documentation_link": self.documentation_link,
            "affected_checks": list(self.affected_checks),
        }


@dataclass(frozen=True)
class _RCAPattern:
    """Internal diagnostic pattern specification for root cause matching."""

    pattern_id: str
    category: str
    title: str
    description: str
    base_confidence: float
    severity: str
    keywords: tuple[str, ...]
    check_names: tuple[str, ...]
    categories: tuple[HealthCheckCategory, ...]
    remediation: tuple[str, ...]
    documentation_link: str


_DEFAULT_PATTERNS: tuple[_RCAPattern, ...] = (
    _RCAPattern(
        pattern_id="adapter_authentication_failure",
        category="authentication",
        title="LLM Provider Authentication or API Key Misconfiguration",
        description=(
            "API key credentials for one or more LLM providers are missing, malformed, "
            "expired, or rejected with HTTP 401/403."
        ),
        base_confidence=0.92,
        severity="critical",
        keywords=(
            "401",
            "403",
            "unauthorized",
            "invalid api key",
            "api key",
            "authentication",
            "auth",
            "anthropic_api_key",
            "openai_api_key",
            "google_api_key",
            "azure_openai_api_key",
            "permission denied",
            "sk-ant-",
        ),
        check_names=(
            "AdapterAuthenticationCheck",
            "AnthropicKeyFormatCheck",
            "OpenAIKeyFormatCheck",
            "GeminiKeyConfigCheck",
            "AzureOpenAIConfigCheck",
            "BedrockRegionConfigCheck",
        ),
        categories=(HealthCheckCategory.ADAPTER,),
        remediation=(
            "Verify provider API keys in environment variables (ANTHROPIC_API_KEY, "
            "OPENAI_API_KEY, GOOGLE_API_KEY) without trailing whitespace.",
            "Rotate expired keys in AWS Secrets Manager / provider console and reload runtime.",
            "Run `pvs-diagnose --category=adapter --verbose` to confirm key format and provider.",
        ),
        documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
    ),
    _RCAPattern(
        pattern_id="provider_rate_limiting",
        category="rate_limit",
        title="LLM Provider Rate Limit or Quota Exhaustion (HTTP 429)",
        description=(
            "Upstream LLM API requests are being throttled due to RPM/TPM quota limits "
            "or insufficient token-bucket backoff configuration."
        ),
        base_confidence=0.91,
        severity="high",
        keywords=(
            "429",
            "rate limit",
            "rate_limit",
            "too many requests",
            "quota",
            "throttl",
            "retry_after",
            "retry-after",
            "tokens per minute",
        ),
        check_names=("AdapterConnectivityCheck", "RoutingPoliciesConfigCheck"),
        categories=(HealthCheckCategory.ADAPTER, HealthCheckCategory.PERFORMANCE),
        remediation=(
            "Enable exponential backoff with jitter and honor Retry-After response headers.",
            "Enable multi-tier prompt caching (L1-L4) and adaptive model routing fallback.",
            "Check provider tier limits and distribute load across secondary providers.",
        ),
        documentation_link="docs/troubleshooting/runbooks/rate_limiting.md",
    ),
    _RCAPattern(
        pattern_id="network_connectivity_timeout",
        category="network",
        title="Network Connectivity Timeout, Proxy, or Egress Block",
        description=(
            "Outbound connections to provider endpoints or local services timed out, "
            "were refused, or were blocked by proxy/egress policies."
        ),
        base_confidence=0.88,
        severity="high",
        keywords=(
            "timeout",
            "timed out",
            "connection refused",
            "connecterror",
            "network",
            "proxy",
            "egress",
            "unreachable",
            "socket",
            "loopback",
        ),
        check_names=(
            "AdapterConnectivityCheck",
            "ProxyConfigurationCheck",
            "LoopbackConnectivityCheck",
            "NetworkEgressFilterCheck",
            "ZeroTrustNetworkPolicyCheck",
            "OutboundPortPolicyCheck",
            "NetworkTimeoutConfigCheck",
        ),
        categories=(HealthCheckCategory.NETWORK,),
        remediation=(
            "Check HTTPS_PROXY / HTTP_PROXY / NO_PROXY settings and corporate firewall rules.",
            "Verify Kubernetes NetworkPolicy egress allow-list and VPC NAT/PrivateLink routes.",
            "Re-run `pvs-diagnose --category=network --timeout=60 --verbose` to isolate hop.",
        ),
        documentation_link="docs/troubleshooting/runbooks/network_failures.md",
    ),
    _RCAPattern(
        pattern_id="dns_or_tls_failure",
        category="network",
        title="DNS Resolution or TLS Certificate Trust Chain Failure",
        description=(
            "Hostname resolution failed or the system TLS CA bundle rejected the "
            "upstream server certificate chain."
        ),
        base_confidence=0.90,
        severity="high",
        keywords=(
            "dns",
            "getaddrinfo",
            "nxdomain",
            "name resolution",
            "ssl",
            "tls",
            "certificate",
            "cert_file",
            "ca bundle",
            "verify_failed",
        ),
        check_names=("DNSResolutionCheck", "TLSCertificateBundleCheck"),
        categories=(HealthCheckCategory.NETWORK,),
        remediation=(
            "Inspect DNS resolver configuration (/etc/resolv.conf, CoreDNS, or Route 53).",
            "Set SSL_CERT_FILE / REQUESTS_CA_BUNDLE to an up-to-date CA bundle (certifi).",
            "Validate corporate SSL-inspection proxy root CA is imported into trust store.",
        ),
        documentation_link="docs/troubleshooting/runbooks/network_failures.md",
    ),
    _RCAPattern(
        pattern_id="configuration_or_schema_error",
        category="configuration",
        title="Configuration File Syntax, Schema, or Version Drift Error",
        description=(
            "One or more YAML/TOML/JSON configuration files, lockfiles, or environment "
            "settings are missing, invalid, or out of sync."
        ),
        base_confidence=0.89,
        severity="high",
        keywords=(
            "yaml",
            "toml",
            "config",
            "schema",
            "version mismatch",
            "lockfile",
            "requirements.lock",
            "pyproject",
            "invalid json",
            "helm",
            "security hygiene",
        ),
        check_names=(
            "ConfigurationValidationCheck",
            "PyProjectVersionParityCheck",
            "RequirementsLockParityCheck",
            "SLODefinitionsConfigCheck",
            "RoutingPoliciesConfigCheck",
            "CachingConfigCheck",
            "FeatureFlagsConfigCheck",
            "HelmSecurityValuesCheck",
            "EnvironmentSecurityHygieneCheck",
        ),
        categories=(HealthCheckCategory.CONFIG,),
        remediation=(
            "Validate YAML/JSON files and synchronize pyproject.toml + __init__.py versions.",
            "Regenerate lockfile parity with `python scripts/generate-lockfile.py --check`.",
            "Run `pvs-diagnose --category=config --verbose` to inspect exact offending paths.",
        ),
        documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
    ),
    _RCAPattern(
        pattern_id="security_policy_or_owasp_control",
        category="security",
        title="Security Guardrail Trigger, Cedar Policy Denial, or Secret Alert",
        description=(
            "A Cedar authorization policy denied the action, or OWASP LLM / prompt injection / "
            "secret detection controls flagged a payload or configuration."
        ),
        base_confidence=0.90,
        severity="critical",
        keywords=(
            "cedar",
            "forbid",
            "authorization denied",
            "prompt injection",
            "secret detected",
            "pii",
            "owasp",
            "poisoning",
            "misinformation",
            "model theft",
            "supply chain",
        ),
        check_names=(
            "CedarPolicySyntaxCheck",
            "OWASPCompleteControlsCheck",
            "PromptInjectionDetectorCheck",
            "HybridSecretDetectorCheck",
        ),
        categories=(HealthCheckCategory.INTEGRATION, HealthCheckCategory.CONFIG),
        remediation=(
            "Audit Cedar policy permit/forbid rules with `pytest tests/policy/`.",
            "Inspect prompt injection or secret detection rule match scores before whitelisting.",
            "Review OWASP LLM Top 10 security guardrails and rotate any leaked credential.",
        ),
        documentation_link="docs/troubleshooting/runbooks/cedar_policy_denials.md",
    ),
    _RCAPattern(
        pattern_id="zero_trust_sandbox_violation",
        category="security",
        title="Zero-Trust Sandbox (gVisor/Seccomp/AppArmor/Falco) Isolation Fault",
        description=(
            "Sandbox hardening checks or Falco runtime rules detected missing isolation "
            "controls, unauthorized syscalls, or IMDS/container-escape attempts."
        ),
        base_confidence=0.91,
        severity="critical",
        keywords=(
            "gvisor",
            "runsc",
            "seccomp",
            "apparmor",
            "falco",
            "imds",
            "169.254.169.254",
            "sandbox",
            "capability",
            "breakout",
            "privileged",
        ),
        check_names=(
            "ZeroTrustSandboxAuditCheck",
            "FalcoRuleLatencyCheck",
            "ZeroTrustAuditLatencyCheck",
            "HelmSecurityValuesCheck",
        ),
        categories=(HealthCheckCategory.INTEGRATION, HealthCheckCategory.PERFORMANCE),
        remediation=(
            "Verify `runtimeClassName: gvisor` and drop ALL Linux capabilities in pod spec.",
            "Validate seccomp/AppArmor profiles and inspect Falco runtime alerts immediately.",
            "Run `pytest tests/security/test_zero_trust_sandbox.py` to confirm isolation posture.",
        ),
        documentation_link="docs/troubleshooting/runbooks/gvisor_sandbox_failures.md",
    ),
    _RCAPattern(
        pattern_id="resource_or_memory_exhaustion",
        category="performance",
        title="System Memory, Disk, or CPU Resource Exhaustion",
        description=(
            "Host or container memory, disk capacity, or CPU headroom crossed safe "
            "operational thresholds, risking OOMKills or degraded throughput."
        ),
        base_confidence=0.87,
        severity="high",
        keywords=(
            "memory",
            "oom",
            "out of memory",
            "disk",
            "cpu",
            "headroom",
            "resource",
            "evicted",
            "context window",
        ),
        check_names=("MemoryUsageCheck", "DiskSpaceCheck", "CPUHeadroomCheck"),
        categories=(HealthCheckCategory.PERFORMANCE,),
        remediation=(
            "Reduce L1 cache max_entries or enable ContextManager pruning for long sessions.",
            "Scale Kubernetes HPA replicas or increase container memory/CPU requests & limits.",
            "Inspect memory allocation hotspots and clear stale scratch or build caches.",
        ),
        documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
    ),
    _RCAPattern(
        pattern_id="latency_or_slo_budget_degradation",
        category="performance",
        title="Latency Regression, Cache Degradation, or SLO Error Budget Burn",
        description=(
            "End-to-end or internal subsystem latency exceeded p95 budgets, cache hit "
            "ratio dropped, or SLO error budget burn rate crossed alert thresholds."
        ),
        base_confidence=0.86,
        severity="high",
        keywords=(
            "latency",
            "slow",
            "p95",
            "slo",
            "error budget",
            "burn rate",
            "canary",
            "cache",
            "hit rate",
            "degraded",
        ),
        check_names=(
            "L1CacheLatencyCheck",
            "ComplexityAnalyzerLatencyCheck",
            "PromptInjectionLatencyCheck",
            "SLODefinitionsConfigCheck",
            "CachingConfigCheck",
        ),
        categories=(HealthCheckCategory.PERFORMANCE,),
        remediation=(
            "Freeze non-emergency rollouts when SLO burn rate > 2x and inspect Grafana SLOs.",
            "Trigger canary rollback (`kubectl patch canary ...`) if regression matches release.",
            "Verify L1/L2/L3 cache connectivity and routing policy latency thresholds.",
        ),
        documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
    ),
    _RCAPattern(
        pattern_id="orchestration_or_saga_failure",
        category="orchestration",
        title="State Machine, Workflow DAG, or Saga Compensation Failure",
        description=(
            "An agent workflow transition, conditional branch, checkpoint restore, or "
            "distributed Saga compensation step failed."
        ),
        base_confidence=0.88,
        severity="high",
        keywords=(
            "saga",
            "compensation",
            "state machine",
            "invalid transition",
            "workflow",
            "cycle",
            "checkpoint",
            "deadlock",
            "orchestrat",
        ),
        check_names=(
            "StateMachineIntegrationCheck",
            "WorkflowEngineIntegrationCheck",
            "SagaCoordinatorIntegrationCheck",
            "FeatureFlagEvaluatorCheck",
            "OutcomeTrackerIntegrationCheck",
        ),
        categories=(HealthCheckCategory.INTEGRATION,),
        remediation=(
            "Inspect workflow stage graph for cycles and verify transition guard conditions.",
            "Audit Saga idempotency keys and replay failed compensation handlers safely.",
            "Run `pvs-diagnose --category=integration --verbose` to validate orchestrator.",
        ),
        documentation_link="docs/troubleshooting/runbooks/saga_compensation_failures.md",
    ),
    _RCAPattern(
        pattern_id="database_or_migration_failure",
        category="database",
        title="PostgreSQL Schema Migration or Persistence Backend Error",
        description=(
            "Database schema migrations (001-009), SQL syntax, or relational persistence "
            "connectivity failed validation."
        ),
        base_confidence=0.89,
        severity="high",
        keywords=(
            "postgres",
            "postgresql",
            "migration",
            "sql",
            "database",
            "psycopg",
            "pgvector",
            "relation does not exist",
            "duplicate key",
        ),
        check_names=("SQLMigrationsCheck", "OutcomeTrackerIntegrationCheck"),
        categories=(HealthCheckCategory.DEPENDENCY, HealthCheckCategory.INTEGRATION),
        remediation=(
            "Verify migrations 001-009 exist and use idempotent IF NOT EXISTS guards.",
            "Check PostgreSQL connectivity, SSL mode, credentials, and pgvector extension.",
            "Test migrations against staging before re-applying in production.",
        ),
        documentation_link="docs/troubleshooting/runbooks/postgres_migration_errors.md",
    ),
    _RCAPattern(
        pattern_id="dependency_or_runtime_mismatch",
        category="dependency",
        title="Python Runtime Version or Package Dependency Missing/Incompatible",
        description=(
            "Required Python runtime (>=3.12), core packages, scientific stack, or CLI "
            "dependencies are missing or mismatched."
        ),
        base_confidence=0.90,
        severity="high",
        keywords=(
            "modulenotfounderror",
            "importerror",
            "no module named",
            "python version",
            "dependency",
            "package",
            "not installed",
            "version required",
            "golden dataset",
        ),
        check_names=(
            "PythonVersionCheck",
            "CorePackagesCheck",
            "ScientificStackCheck",
            "DiagnosticsCLIDepsCheck",
            "DocsToolchainCheck",
            "GrafanaDashboardsJSONCheck",
            "GoldenDatasetIntegrityCheck",
        ),
        categories=(HealthCheckCategory.DEPENDENCY,),
        remediation=(
            "Ensure Python 3.12+ virtual environment is active (`python --version`).",
            "Reinstall dependencies with `pip install -e .[dev,diagnostics,docs]`.",
            "Run `pvs-diagnose --category=dependency --verbose` to list missing packages.",
        ),
        documentation_link="docs/troubleshooting/runbooks/integration_issues.md",
    ),
)


class RootCauseAnalyzer:
    """Analyze failed health checks, error messages, and telemetry to identify root causes.

    Correlates symptoms across 12 production failure patterns, calculates calibrated
    confidence scores (>= 0.80 for canonical failure modes), and returns ranked
    ``RootCause`` findings with evidence and remediation guidance.
    """

    def __init__(self, patterns: tuple[_RCAPattern, ...] | None = None) -> None:
        self._patterns: tuple[_RCAPattern, ...] = (
            patterns if patterns is not None else _DEFAULT_PATTERNS
        )

    @property
    def pattern_count(self) -> int:
        """Return total number of registered diagnostic RCA patterns."""
        return len(self._patterns)

    def _is_known_elsewhere(self, check_name: str, pattern_id: str) -> bool:
        return any(
            check_name in other.check_names
            for other in self._patterns
            if other.pattern_id != pattern_id
        )

    @staticmethod
    def _score_pattern_confidence(
        base_confidence: float,
        *,
        has_failure: bool,
        exact_name_hits: int,
        keyword_hits: int,
        match_count: int,
    ) -> float:
        confidence = base_confidence if has_failure else max(0.80, base_confidence - 0.06)
        if exact_name_hits >= 1 and keyword_hits >= 1:
            confidence += 0.04
        if match_count >= 2:
            confidence += min(0.05, 0.02 * (match_count - 1))
        return min(0.99, confidence)

    def _match_pattern(
        self, pattern: Any, non_passing: list[HealthCheckResult]
    ) -> RootCause | None:
        matched_checks: list[HealthCheckResult] = []
        evidence: list[str] = []
        keyword_hits = 0
        exact_name_hits = 0

        for res in non_passing:
            blob = self._build_search_blob(res)
            name_match = res.name in pattern.check_names
            kw_matches = [kw for kw in pattern.keywords if kw in blob]
            cat_match = res.category in pattern.categories
            unknown_elsewhere = not self._is_known_elsewhere(res.name, pattern.pattern_id)
            if name_match or (kw_matches and (cat_match or unknown_elsewhere)):
                matched_checks.append(res)
                exact_name_hits += int(name_match)
                keyword_hits += len(kw_matches)
                evidence.append(f"{res.name} [{res.status.value}]: {res.message}")

        if not matched_checks:
            return None

        has_failure = any(c.status is HealthCheckStatus.FAILED for c in matched_checks)
        confidence = self._score_pattern_confidence(
            pattern.base_confidence,
            has_failure=has_failure,
            exact_name_hits=exact_name_hits,
            keyword_hits=keyword_hits,
            match_count=len(matched_checks),
        )
        return RootCause(
            pattern_id=pattern.pattern_id,
            category=pattern.category,
            title=pattern.title,
            description=pattern.description,
            confidence=confidence,
            evidence=evidence,
            remediation=list(pattern.remediation),
            documentation_link=pattern.documentation_link,
            affected_checks=[c.name for c in matched_checks],
            severity=pattern.severity if has_failure else "medium",
        )

    @staticmethod
    def _build_unclassified_root_cause(uncovered: list[HealthCheckResult]) -> RootCause:
        return RootCause(
            pattern_id="unclassified_diagnostic_anomaly",
            category="general",
            title="Unclassified Health Check Anomaly",
            description=(
                "One or more diagnostic checks reported warnings or failures that "
                "did not match a known signature."
            ),
            confidence=0.80,
            evidence=[f"{c.name} [{c.status.value}]: {c.message}" for c in uncovered],
            remediation=[c.remediation_hint for c in uncovered if c.remediation_hint]
            or ["Re-run `pvs-diagnose --verbose` and inspect component logs."],
            documentation_link="docs/troubleshooting/index.md",
            affected_checks=[c.name for c in uncovered],
            severity=(
                "high"
                if any(c.status is HealthCheckStatus.FAILED for c in uncovered)
                else "medium"
            ),
        )

    def _merge_telemetry_findings(
        self, candidates: dict[str, RootCause], telemetry: TelemetrySnapshot
    ) -> None:
        for tele_rc in self.analyze_telemetry(telemetry):
            existing = candidates.get(tele_rc.pattern_id)
            if existing is not None:
                existing.confidence = min(0.99, existing.confidence + 0.05)
                existing.evidence.extend(tele_rc.evidence)
            else:
                candidates[tele_rc.pattern_id] = tele_rc

    def analyze(
        self,
        check_results: list[HealthCheckResult],
        telemetry: TelemetrySnapshot | None = None,
    ) -> list[RootCause]:
        """Analyze health check results (and optional telemetry) to identify root causes.

        Args:
            check_results: Health check outcomes (passed checks are ignored automatically).
            telemetry: Optional Wave 5 telemetry snapshot for live-metric correlation.

        Returns:
            List of ``RootCause`` instances sorted descending by confidence score.
        """
        non_passing = [
            res
            for res in check_results
            if res.status in {HealthCheckStatus.FAILED, HealthCheckStatus.WARNING}
        ]
        candidates: dict[str, RootCause] = {}
        for pattern in self._patterns:
            matched = self._match_pattern(pattern, non_passing)
            if matched is not None:
                candidates[pattern.pattern_id] = matched

        covered_checks = {name for rc in candidates.values() for name in rc.affected_checks}
        uncovered = [c for c in non_passing if c.name not in covered_checks]
        if uncovered:
            candidates["unclassified_diagnostic_anomaly"] = self._build_unclassified_root_cause(
                uncovered
            )

        if telemetry is not None:
            self._merge_telemetry_findings(candidates, telemetry)

        return sorted(
            candidates.values(),
            key=lambda rc: (-rc.confidence, rc.pattern_id),
        )

    def analyze_error_message(self, error_message: str) -> list[RootCause]:
        """Classify a raw error message or traceback into ranked root causes.

        Args:
            error_message: Exception string, HTTP error, or log excerpt.

        Returns:
            List of matching ``RootCause`` objects ordered by confidence descending.
        """
        normalized = error_message.strip().lower()
        if not normalized:
            return []

        matches: list[RootCause] = []
        for pattern in self._patterns:
            matched_kws = [kw for kw in pattern.keywords if self._keyword_present(kw, normalized)]
            if not matched_kws:
                continue
            boost = min(0.06, 0.02 * (len(matched_kws) - 1))
            confidence = min(0.98, max(0.80, pattern.base_confidence - 0.02 + boost))
            matches.append(
                RootCause(
                    pattern_id=pattern.pattern_id,
                    category=pattern.category,
                    title=pattern.title,
                    description=pattern.description,
                    confidence=confidence,
                    evidence=[
                        f"Matched error keywords: {', '.join(matched_kws)}",
                        f"Input excerpt: {error_message.strip()[:200]}",
                    ],
                    remediation=list(pattern.remediation),
                    documentation_link=pattern.documentation_link,
                    affected_checks=list(pattern.check_names[:3]),
                    severity=pattern.severity,
                )
            )

        return sorted(matches, key=lambda rc: (-rc.confidence, rc.pattern_id))

    def analyze_telemetry(self, telemetry: TelemetrySnapshot) -> list[RootCause]:
        """Correlate Wave 5 SLO/observability metrics into actionable root causes.

        Args:
            telemetry: Point-in-time metrics snapshot.

        Returns:
            List of telemetry-derived ``RootCause`` instances sorted by confidence.
        """
        findings: list[RootCause] = []

        if telemetry.falco_alert_count > 0:
            findings.append(
                RootCause(
                    pattern_id="zero_trust_sandbox_violation",
                    category="security",
                    title="Runtime Falco Security Alerts Detected",
                    description=(
                        "Falco runtime monitoring recorded suspicious container activity "
                        "inside AI workload sandboxes."
                    ),
                    confidence=0.95,
                    evidence=[f"falco_alert_count={telemetry.falco_alert_count}"],
                    remediation=[
                        "Inspect Falco event stream and isolate affected pod immediately.",
                        "Verify gVisor runtimeClassName and egress NetworkPolicy enforcement.",
                    ],
                    documentation_link="docs/troubleshooting/runbooks/falco_runtime_alerts.md",
                    severity="critical",
                )
            )

        if telemetry.rate_limit_429_count >= 5:
            findings.append(
                RootCause(
                    pattern_id="provider_rate_limiting",
                    category="rate_limit",
                    title="Elevated Upstream HTTP 429 Throttling Burst",
                    description=(
                        "Multiple HTTP 429 rate-limit responses observed in production telemetry."
                    ),
                    confidence=0.93,
                    evidence=[f"rate_limit_429_count={telemetry.rate_limit_429_count}"],
                    remediation=[
                        "Enable adaptive model routing fallback to secondary LLM providers.",
                        "Increase prompt cache TTL and verify exponential backoff limits.",
                    ],
                    documentation_link="docs/troubleshooting/runbooks/rate_limiting.md",
                    severity="high",
                )
            )

        if telemetry.slo_burn_rate >= 2.0 or telemetry.p95_latency_ms >= 5000.0:
            ev: list[str] = []
            if telemetry.slo_burn_rate >= 2.0:
                ev.append(f"slo_burn_rate={telemetry.slo_burn_rate:.2f}x (>= 2.0x)")
            if telemetry.p95_latency_ms >= 5000.0:
                ev.append(f"p95_latency_ms={telemetry.p95_latency_ms:.0f}ms (>= 5000ms)")
            if telemetry.cache_hit_rate < 0.40:
                ev.append(f"cache_hit_rate={telemetry.cache_hit_rate:.1%} (< 40%)")
            findings.append(
                RootCause(
                    pattern_id="latency_or_slo_budget_degradation",
                    category="performance",
                    title="SLO Error Budget Burn or p95 Latency Breach",
                    description=(
                        "Production telemetry indicates accelerated SLO error budget "
                        "consumption or p95 latency SLA breach."
                    ),
                    confidence=0.91,
                    evidence=ev,
                    remediation=[
                        "Check active canary deployments and trigger automated rollback if needed.",
                        "Verify multi-tier cache hit rates and upstream LLM latency dashboards.",
                    ],
                    documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
                    severity="critical" if telemetry.slo_burn_rate >= 6.0 else "high",
                )
            )

        if telemetry.memory_usage_pct >= 85.0:
            findings.append(
                RootCause(
                    pattern_id="resource_or_memory_exhaustion",
                    category="performance",
                    title="High Memory Pressure Observed in Telemetry",
                    description="Container/host memory utilization crossed 85% threshold.",
                    confidence=0.89,
                    evidence=[f"memory_usage_pct={telemetry.memory_usage_pct:.1f}%"],
                    remediation=[
                        "Trigger context pruning and verify L1 cache bounded max_entries.",
                        "Scale horizontal replicas or increase pod memory limits.",
                    ],
                    documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
                    severity="high",
                )
            )

        if telemetry.error_rate >= 0.05:
            findings.append(
                RootCause(
                    pattern_id="adapter_authentication_failure",
                    category="reliability",
                    title="Elevated Production Request Error Rate (>= 5%)",
                    description=(
                        "Overall request error rate exceeded 5%; inspect upstream adapter "
                        "authentication, network egress, and recent deployment diffs."
                    ),
                    confidence=0.84,
                    evidence=[f"error_rate={telemetry.error_rate:.2%}"],
                    remediation=[
                        "Run `pvs-diagnose --category=all --fix` against target environment.",
                        "Inspect Prometheus/Grafana error breakdown by adapter and status code.",
                    ],
                    documentation_link="docs/troubleshooting/runbooks/canary_rollback_failures.md",
                    severity="critical",
                )
            )

        return sorted(findings, key=lambda rc: (-rc.confidence, rc.pattern_id))

    @staticmethod
    def _build_search_blob(result: HealthCheckResult) -> str:
        """Build a normalized lowercase string combining check fields for matching."""
        parts = [
            result.name,
            result.category.value,
            result.message,
            result.remediation_hint or "",
            result.documentation_link or "",
        ]
        if result.details:
            parts.append(str(result.details))
        return " ".join(parts).lower()

    @staticmethod
    def _keyword_present(keyword: str, haystack: str) -> bool:
        """Return True if keyword appears cleanly in normalized text."""
        if keyword.isdigit():
            return bool(re.search(rf"\b{re.escape(keyword)}\b", haystack))
        return keyword in haystack


__all__ = [
    "RootCause",
    "RootCauseAnalyzer",
    "TelemetrySnapshot",
]
