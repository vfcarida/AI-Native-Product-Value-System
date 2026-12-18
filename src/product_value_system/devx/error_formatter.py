"""Enhanced Rich error formatting and 55-entry DevX actionable error catalog (W8-04).

Complements W8-02 diagnostics by rendering structured, copy-pasteable remediation
panels in local developer terminals and providing 55 pre-built DevX error templates
mapped to error codes, remediation steps, and local documentation links.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

from rich.console import Console
from rich.panel import Panel

from product_value_system.diagnostics.errors import lookup_error_guidance
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer


class ActionableError(Exception):
    """Developer-friendly exception rendered with Rich panel remediation steps."""

    def __init__(
        self,
        message: str,
        error_code: str,
        remediation_steps: list[str],
        documentation_link: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.error_code = error_code
        self.remediation_steps = list(remediation_steps)
        self.documentation_link = documentation_link
        self.context: dict[str, Any] = dict(context or {})
        super().__init__(self._format_error())

    def _format_error(self) -> str:
        """Render this error as a bordered Rich panel safe for logs and UTF-8 terminals."""
        lines = [f"[bold red]{self.error_code}:[/bold red] {self.message}", ""]
        if self.context:
            lines.append("[bold]Context:[/bold]")
            for key, value in self.context.items():
                lines.append(f"  - {key}: {value}")
            lines.append("")
        lines.append("[bold]How to Fix:[/bold]")
        for idx, step in enumerate(self.remediation_steps, start=1):
            lines.append(f"  {idx}. {step}")
        if self.documentation_link:
            lines.append("")
            lines.append(f"[bold]Documentation:[/bold] {self.documentation_link}")

        panel = Panel("\n".join(lines), title="[bold red]Actionable Error[/bold red]")
        buf = io.StringIO()
        console = Console(file=buf, force_terminal=False, width=100, color_system=None)
        console.print(panel)
        return buf.getvalue().rstrip()

    def to_dict(self) -> dict[str, Any]:
        """Serialize error details to a JSON-compatible dictionary."""
        return {
            "error_code": self.error_code,
            "message": self.message,
            "remediation_steps": list(self.remediation_steps),
            "documentation_link": self.documentation_link,
            "context": dict(self.context),
        }


class AdapterAuthenticationError(ActionableError):
    """Enhanced LLM provider authentication error with copy-paste remediation."""

    def __init__(self, provider: str, original_error: Exception | None = None) -> None:
        ctx: dict[str, Any] = {"provider": provider}
        if original_error is not None:
            ctx["original_error"] = str(original_error)
        env_var = f"{provider.upper()}_API_KEY"
        super().__init__(
            message=(
                f"{provider} authentication failed. API key may be missing, invalid, or expired."
            ),
            error_code="AUTH_001",
            remediation_steps=[
                (
                    f"Check API key is exported: "
                    f"python -c \"import os; print(bool(os.getenv('{env_var}')))\""
                ),
                f"Verify API key status and quota in the {provider} console",
                "Run diagnostics: pvs-diagnose --category=adapter --fix",
                "Rotate expired keys and update your local .env file",
            ],
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            context=ctx,
        )


@dataclass(frozen=True)
class DevXErrorTemplate:
    """Reusable specification for a developer-facing actionable error."""

    error_code: str
    message: str
    remediation_steps: tuple[str, ...]
    documentation_link: str


def _t(
    code: str,
    message: str,
    *,
    remediation_steps: tuple[str, ...],
    documentation_link: str,
) -> DevXErrorTemplate:
    """Construct a ``DevXErrorTemplate`` with explicit remediation steps."""
    return DevXErrorTemplate(
        error_code=code,
        message=message,
        remediation_steps=remediation_steps,
        documentation_link=documentation_link,
    )


_AUTH_DOC = "docs/troubleshooting/runbooks/adapter_authentication.md"
_NET_DOC = "docs/troubleshooting/runbooks/network_failures.md"
_CFG_DOC = "docs/troubleshooting/runbooks/configuration_errors.md"
_INT_DOC = "docs/troubleshooting/runbooks/integration_issues.md"
_PERF_DOC = "docs/troubleshooting/runbooks/performance_degradation.md"
_RATE_DOC = "docs/troubleshooting/runbooks/rate_limiting.md"
_EVAL_DOC = "docs/troubleshooting/runbooks/evaluation_pipeline_errors.md"
_SM_DOC = "docs/troubleshooting/runbooks/state_machine_failures.md"
_MEM_DOC = "docs/troubleshooting/runbooks/memory_backend_failures.md"
_SAGA_DOC = "docs/troubleshooting/runbooks/saga_compensation_failures.md"
_CEDAR_DOC = "docs/troubleshooting/runbooks/cedar_policy_denials.md"
_PI_DOC = "docs/troubleshooting/runbooks/prompt_injection_false_positives.md"
_SEC_DOC = "docs/troubleshooting/runbooks/secret_detection_alerts.md"
_GV_DOC = "docs/troubleshooting/runbooks/gvisor_sandbox_failures.md"
_FALCO_DOC = "docs/troubleshooting/runbooks/falco_runtime_alerts.md"
_SLO_DOC = "docs/troubleshooting/runbooks/slo_budget_exhaustion.md"
_CANARY_DOC = "docs/troubleshooting/runbooks/canary_rollback_failures.md"
_FLAG_DOC = "docs/troubleshooting/runbooks/feature_flag_sync_issues.md"
_PG_DOC = "docs/troubleshooting/runbooks/postgres_migration_errors.md"
_OUT_DOC = "docs/troubleshooting/runbooks/outcome_attribution_warnings.md"
_ONB_DOC = "docs/onboarding/dev_environment_setup.md"


DEVX_ERROR_TEMPLATES: dict[str, DevXErrorTemplate] = {
    tpl.error_code: tpl
    for tpl in (
        # --- Adapters & Auth (10) ---
        _t(
            "AUTH_001",
            "Anthropic API key missing or rejected (HTTP 401).",
            remediation_steps=(
                "Export ANTHROPIC_API_KEY in .env or shell.",
                "Run `pvs-diagnose --category=adapter --verbose`.",
            ),
            documentation_link=_AUTH_DOC,
        ),
        _t(
            "AUTH_002",
            "OpenAI API key missing or rejected (HTTP 401).",
            remediation_steps=(
                "Export OPENAI_API_KEY in .env and verify billing quota.",
                "Run `pvs-diagnose --category=adapter --verbose`.",
            ),
            documentation_link=_AUTH_DOC,
        ),
        _t(
            "AUTH_003",
            "Google Gemini API key invalid or API disabled (HTTP 403).",
            remediation_steps=(
                "Export GOOGLE_API_KEY and enable Generative Language API.",
                "Run `pvs-diagnose --category=adapter`.",
            ),
            documentation_link=_AUTH_DOC,
        ),
        _t(
            "AUTH_004",
            "AWS Bedrock IAM/STS credentials expired or missing bedrock:InvokeModel.",
            remediation_steps=(
                "Run `aws sts get-caller-identity` and verify AWS_REGION.",
                "Run `pvs-diagnose --category=adapter --verbose`.",
            ),
            documentation_link=_AUTH_DOC,
        ),
        _t(
            "AUTH_005",
            "Azure OpenAI endpoint or deployment configuration incomplete.",
            remediation_steps=(
                "Set both AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT.",
                "Verify deployment name matches your Azure resource.",
            ),
            documentation_link=_AUTH_DOC,
        ),
        _t(
            "ADPT_006",
            "Local Ollama daemon unreachable at OLLAMA_HOST.",
            remediation_steps=(
                "Start Ollama (`ollama serve`) and pull model (`ollama pull llama3.2`).",
                "Verify OLLAMA_HOST uses http:// or https://.",
            ),
            documentation_link=_INT_DOC,
        ),
        _t(
            "ADPT_007",
            "LLM provider returned HTTP 429 rate limit exceeded.",
            remediation_steps=(
                "Honor Retry-After backoff and enable L1-L4 prompt caching.",
                "Enable multi-provider routing spillover in config/routing/.",
            ),
            documentation_link=_RATE_DOC,
        ),
        _t(
            "ADPT_008",
            "Prompt + max_tokens exceeded model context window.",
            remediation_steps=(
                "Enable ContextManager pruning or reduce max_tokens.",
                "Route long contexts to a 200K-context model.",
            ),
            documentation_link=_PERF_DOC,
        ),
        _t(
            "ADPT_009",
            "Model output failed JSON extraction or Pydantic schema validation.",
            remediation_steps=(
                "Enforce strict JSON schema instructions and lower temperature.",
                "Inspect StructuredOutputError.raw_output in `pvs-repl`.",
            ),
            documentation_link=_EVAL_DOC,
        ),
        _t(
            "ADPT_010",
            "Upstream LLM provider returned HTTP 500/503 server error.",
            remediation_steps=(
                "Retry with jittered exponential backoff or route to fallback provider.",
                "Check provider status page and run `pvs-diagnose --category=adapter`.",
            ),
            documentation_link=_INT_DOC,
        ),
        # --- Network & TLS (6) ---
        _t(
            "NET_001",
            "HTTP request to upstream API timed out.",
            remediation_steps=(
                "Run `pvs-diagnose --category=network --timeout=60 --verbose`.",
                "Verify VPC NAT, PrivateLink, or streaming mode for long responses.",
            ),
            documentation_link=_NET_DOC,
        ),
        _t(
            "NET_002",
            "DNS resolution failed for target host.",
            remediation_steps=(
                "Verify DNS resolver / CoreDNS availability.",
                "Run `pvs-diagnose --category=network --verbose`.",
            ),
            documentation_link=_NET_DOC,
        ),
        _t(
            "NET_003",
            "TLS certificate chain verification failed.",
            remediation_steps=(
                "Export SSL_CERT_FILE pointing to a valid CA bundle (certifi + corp CA).",
                "Never disable TLS verification in production.",
            ),
            documentation_link=_NET_DOC,
        ),
        _t(
            "NET_004",
            "Outbound proxy rejected connection (HTTP 407) or misrouted localhost.",
            remediation_steps=(
                "Verify HTTPS_PROXY credentials and add localhost,127.0.0.1 to NO_PROXY.",
                "Run `pvs-diagnose --category=network`.",
            ),
            documentation_link=_NET_DOC,
        ),
        _t(
            "NET_005",
            "Zero-Trust egress filter blocked outbound destination.",
            remediation_steps=(
                "Confirm destination is an approved API host (never 169.254.169.254).",
                "Update NetworkFilter allow-list only after AppSec review.",
            ),
            documentation_link=_GV_DOC,
        ),
        _t(
            "NET_006",
            "Local development port already in use (EADDRINUSE).",
            remediation_steps=(
                "Identify process holding the port or pass `--port <alternate>`.",
                "Re-run `pvs-diagnose --category=network`.",
            ),
            documentation_link=_NET_DOC,
        ),
        # --- Configuration & Setup (8) ---
        _t(
            "CFG_001",
            "YAML configuration file failed syntax parsing.",
            remediation_steps=(
                "Replace tabs with spaces and quote special characters.",
                "Run `pvs-diagnose --category=config --verbose`.",
            ),
            documentation_link=_CFG_DOC,
        ),
        _t(
            "CFG_002",
            "Configuration failed Pydantic contract schema validation.",
            remediation_steps=(
                "Inspect missing keys via `pvs doctor --repo-root .`.",
                "Compare against schemas in `contracts/config_schemas.py`.",
            ),
            documentation_link=_CFG_DOC,
        ),
        _t(
            "CFG_003",
            "Version mismatch between pyproject.toml and __version__.py.",
            remediation_steps=(
                "Synchronize `pyproject.toml` and `src/product_value_system/__version__.py`.",
                "Verify via `pvs-diagnose --category=config`.",
            ),
            documentation_link=_CFG_DOC,
        ),
        _t(
            "CFG_004",
            "requirements.lock drifted from core dependencies in pyproject.toml.",
            remediation_steps=(
                "Run `python scripts/generate-lockfile.py --check`.",
                "Regenerate lockfile with `python scripts/generate-lockfile.py` if intended.",
            ),
            documentation_link=_CFG_DOC,
        ),
        _t(
            "CFG_005",
            "Required environment variable missing in local .env.",
            remediation_steps=(
                "Run `python scripts/generate_api_key_config.py` or copy `.env.example`.",
                "Validate setup with `python scripts/validate_dev_env.py`.",
            ),
            documentation_link=_ONB_DOC,
        ),
        _t(
            "CFG_006",
            "Helm zero-trust values failed values.schema.json validation.",
            remediation_steps=(
                "Run `pvs-diagnose --category=config --verbose`.",
                "Ensure required securityContext keys remain intact in override files.",
            ),
            documentation_link=_GV_DOC,
        ),
        _t(
            "DEVX_001",
            "Python runtime is below required 3.12+ minimum.",
            remediation_steps=(
                "Install Python 3.12+ and recreate virtual environment.",
                "Run `./scripts/setup_dev_env.sh` to bootstrap automatically.",
            ),
            documentation_link=_ONB_DOC,
        ),
        _t(
            "DEVX_002",
            "Optional DevX or quality dependency group not installed.",
            remediation_steps=(
                'Install extras: `pip install -e ".[dev,docs,quality,diagnostics,devx]"`.',
                "Re-run `python scripts/validate_dev_env.py`.",
            ),
            documentation_link=_ONB_DOC,
        ),
        # --- Security, Policy & Sandbox (10) ---
        _t(
            "SEC_001",
            "Cedar PolicyEngine denied principal action.",
            remediation_steps=(
                "Inspect principal, action, resource, and context attributes.",
                "Run `pytest tests/policy/ -q` to validate policy rules.",
            ),
            documentation_link=_CEDAR_DOC,
        ),
        _t(
            "SEC_002",
            "Cedar .cedar policy file contains syntax error.",
            remediation_steps=(
                "Ensure every permit/forbid statement ends with `;`.",
                "Validate with `pvs-diagnose --category=config`.",
            ),
            documentation_link=_CEDAR_DOC,
        ),
        _t(
            "SEC_003",
            "PromptInjectionDetector blocked adversarial input (OWASP LLM01).",
            remediation_steps=(
                "Audit risk score and matched pattern category in security logs.",
                "Follow false-positive tuning runbook if input was benign.",
            ),
            documentation_link=_PI_DOC,
        ),
        _t(
            "SEC_004",
            "HybridSecretDetector flagged sensitive secret or PII (OWASP LLM06).",
            remediation_steps=(
                "Revoke/rotate any exposed real credential immediately.",
                "Redact payloads using `HybridSecretDetector.redact(...)`.",
            ),
            documentation_link=_SEC_DOC,
        ),
        _t(
            "SEC_005",
            "DataPoisonDetector quarantined anomalous dataset (OWASP LLM03).",
            remediation_steps=(
                "Verify SHA-256 dataset checksum and inspect quarantined samples.",
                "Run `pytest tests/security/test_owasp_complete.py -q`.",
            ),
            documentation_link=_SEC_DOC,
        ),
        _t(
            "SEC_006",
            "Supply-chain SBOM or CVE check failed (OWASP LLM05).",
            remediation_steps=(
                "Inspect flagged CVEs and pin clean package versions.",
                "Verify `python scripts/generate-lockfile.py --check`.",
            ),
            documentation_link=_CFG_DOC,
        ),
        _t(
            "SEC_007",
            "MisinformationGuard flagged low-confidence claim (OWASP LLM09).",
            remediation_steps=(
                "Attach verified retrieval citations and calibrate temperature.",
                "Route high-stakes responses to HITL review.",
            ),
            documentation_link=_EVAL_DOC,
        ),
        _t(
            "SEC_008",
            "ModelTheftProtector rate-limited extraction pattern (OWASP LLM10).",
            remediation_steps=(
                "Inspect caller identity and query entropy pattern.",
                "Adjust quota for authorized internal batch evaluation keys.",
            ),
            documentation_link=_RATE_DOC,
        ),
        _t(
            "SEC_009",
            "gVisor RuntimeClass or Seccomp profile denied sandbox execution.",
            remediation_steps=(
                "Verify gVisor RuntimeClass and writable /tmp emptyDir mount.",
                "Run `pytest tests/security/test_zero_trust_sandbox.py -q`.",
            ),
            documentation_link=_GV_DOC,
        ),
        _t(
            "SEC_010",
            "Falco runtime security alert triggered inside AI workload pod.",
            remediation_steps=(
                "Quarantine pod (`kubectl label pod ... quarantine=true`) immediately.",
                "Preserve forensic logs and escalate to Security On-Call.",
            ),
            documentation_link=_FALCO_DOC,
        ),
        # --- Orchestration, State & Saga (6) ---
        _t(
            "ORCH_001",
            "Invalid lifecycle transition rejected by StateMachine.",
            remediation_steps=(
                "Inspect current stage via `pvs-repl` (`inspect <agent_id>`).",
                "Complete required approval gate before transitioning.",
            ),
            documentation_link=_SM_DOC,
        ),
        _t(
            "ORCH_002",
            "Cyclic dependency detected in workflow DAG.",
            remediation_steps=(
                "Inspect stage `depends_on` edges to eliminate cycles.",
                "Run `pytest tests/orchestrator/ -q`.",
            ),
            documentation_link=_SM_DOC,
        ),
        _t(
            "ORCH_003",
            "CheckpointManager failed to restore execution snapshot.",
            remediation_steps=(
                "Inspect checkpoint integrity and fall back to prior snapshot.",
                "Replay state via `pvs-repl` (`replay <workflow_id>`).",
            ),
            documentation_link=_MEM_DOC,
        ),
        _t(
            "ORCH_004",
            "MemoryManager context budget exceeded or backend unreachable.",
            remediation_steps=(
                "Verify SQLite/Redis storage availability and enable pruning.",
                "Run `pvs-diagnose --category=performance`.",
            ),
            documentation_link=_MEM_DOC,
        ),
        _t(
            "ORCH_005",
            "Distributed Saga step failed and initiated reverse compensation.",
            remediation_steps=(
                "Inspect failed step via `pvs-repl` (`replay <saga_id>`).",
                "Confirm Saga reached COMPENSATED state cleanly.",
            ),
            documentation_link=_SAGA_DOC,
        ),
        _t(
            "ORCH_006",
            "Distributed Saga compensation failed (partial rollback).",
            remediation_steps=(
                "Freeze automated retries for the affected saga_id immediately.",
                "Replay idempotent compensating actions per runbook.",
            ),
            documentation_link=_SAGA_DOC,
        ),
        # --- Performance, Caching & Routing (6) ---
        _t(
            "PERF_001",
            "L1 prompt cache hit rate dropped below 40%.",
            remediation_steps=(
                "Remove volatile timestamps from cached system prompts.",
                "Increase L1 max_entries within pod memory headroom.",
            ),
            documentation_link=_PERF_DOC,
        ),
        _t(
            "PERF_002",
            "L2 SQLite disk cache locked or volume near capacity.",
            remediation_steps=(
                "Verify disk space via `pvs-diagnose --category=performance`.",
                "Enable SQLite WAL mode and purge expired entries.",
            ),
            documentation_link=_MEM_DOC,
        ),
        _t(
            "PERF_003",
            "L3 Redis distributed cache unreachable.",
            remediation_steps=(
                "Verify REDIS_URL, TLS settings, and VPC security groups.",
                "Confirm L1/L2 graceful fallback remains active.",
            ),
            documentation_link=_MEM_DOC,
        ),
        _t(
            "PERF_004",
            "L4 pgvector semantic cache query failed.",
            remediation_steps=(
                "Verify `CREATE EXTENSION IF NOT EXISTS vector` and HNSW index.",
                "Confirm embedding dimension matches schema.",
            ),
            documentation_link=_PG_DOC,
        ),
        _t(
            "PERF_005",
            "ComplexityAnalyzer exceeded 10 ms routing budget.",
            remediation_steps=(
                "Disable LLM fallback in routing config for hot path.",
                "Run `pvs-diagnose --category=performance --verbose`.",
            ),
            documentation_link=_PERF_DOC,
        ),
        _t(
            "PERF_006",
            "No eligible model satisfied cost/quality/latency constraints.",
            remediation_steps=(
                "Relax max_cost or max_latency bounds in routing policy.",
                "Verify circuit breakers via `pvs-repl` (`adapters`).",
            ),
            documentation_link=_PERF_DOC,
        ),
        # --- SLO, Delivery, Persistence & Outcomes (9) ---
        _t(
            "SLO_001",
            "SLO error budget burn rate exceeded alert threshold.",
            remediation_steps=(
                "Freeze non-emergency rollouts and inspect Grafana SLO panels.",
                "Check `pvs-repl` (`metrics`) and rollback offending release.",
            ),
            documentation_link=_SLO_DOC,
        ),
        _t(
            "SLO_002",
            "OpenTelemetry OTLP export or Prometheus scrape failed.",
            remediation_steps=(
                "Verify OTEL_EXPORTER_OTLP_ENDPOINT and ServiceMonitor selectors.",
                "Inspect collector pod logs for dropped spans.",
            ),
            documentation_link=_SLO_DOC,
        ),
        _t(
            "DLV_003",
            "Canary rollout failed automated SLO quality gate.",
            remediation_steps=(
                "Verify canary weight returned to 0% (`kubectl describe canary`).",
                "Compare canary vs primary error rate and latency metrics.",
            ),
            documentation_link=_CANARY_DOC,
        ),
        _t(
            "DLV_004",
            "Feature flag evaluation error; conservative fallback served.",
            remediation_steps=(
                "Inspect EvaluationContext user attributes and rule operators.",
                "Run `pytest tests/feature_flags/ -q`.",
            ),
            documentation_link=_FLAG_DOC,
        ),
        _t(
            "DLV_005",
            "FeatureFlagClient WebSocket stream disconnected.",
            remediation_steps=(
                "Verify FlagService /health and gateway WebSocket upgrade headers.",
                "Confirm local cached snapshot fallback is serving safely.",
            ),
            documentation_link=_FLAG_DOC,
        ),
        _t(
            "DB_001",
            "PostgreSQL connection pool exhausted or connection refused.",
            remediation_steps=(
                "Verify DATABASE_URL, SSL mode, and PgBouncer/Aurora limits.",
                "Inspect `pg_stat_activity` for idle-in-transaction leaks.",
            ),
            documentation_link=_PG_DOC,
        ),
        _t(
            "DB_002",
            "PostgreSQL schema migration (001-009) failed.",
            remediation_steps=(
                "Verify idempotent IF NOT EXISTS guards in `migrations/postgres/`.",
                "Run `pvs-diagnose --category=dependency --verbose`.",
            ),
            documentation_link=_PG_DOC,
        ),
        _t(
            "EVAL_003",
            "Golden dataset integrity checksum or schema check failed.",
            remediation_steps=(
                "Verify `tests/fixtures/golden_datasets/product_value_v1.jsonl`.",
                "Run `pvs-diagnose --category=integration --verbose`.",
            ),
            documentation_link=_EVAL_DOC,
        ),
        _t(
            "OUT_004",
            "Insufficient sample size or covariate imbalance in causal attribution.",
            remediation_steps=(
                "Collect >= 30 treated and >= 30 control observations.",
                "Validate sample size via `PowerAnalyzer` and check SMD <= 0.1.",
            ),
            documentation_link=_OUT_DOC,
        ),
    )
}


def create_devx_error(
    error_code: str,
    detail: str = "",
    *,
    context: dict[str, Any] | None = None,
) -> ActionableError:
    """Instantiate an ``ActionableError`` from ``DEVX_ERROR_TEMPLATES`` by code."""
    tpl = DEVX_ERROR_TEMPLATES.get(error_code)
    if tpl is None:
        return ActionableError(
            message=detail or f"Unregistered DevX error code: {error_code}",
            error_code=error_code,
            remediation_steps=[
                "Run `pvs-diagnose --category=all --fix` for automated root cause analysis.",
                'Inspect error details via `pvs-diagnose explain "<error>"`.',
            ],
            documentation_link="docs/troubleshooting/index.md",
            context=context,
        )
    msg = tpl.message if not detail else f"{tpl.message} ({detail})"
    return ActionableError(
        message=msg,
        error_code=tpl.error_code,
        remediation_steps=list(tpl.remediation_steps),
        documentation_link=tpl.documentation_link,
        context=context,
    )


def format_exception_rich(
    exc: Exception,
    *,
    console: Console | None = None,
) -> str:
    """Format any Python exception with W8-02 RCA remediation suggestions."""
    if isinstance(exc, ActionableError):
        rendered = str(exc)
    else:
        raw = f"{type(exc).__name__}: {exc}"
        matches = lookup_error_guidance(raw)
        causes = RootCauseAnalyzer().analyze_error_message(raw)
        steps: list[str] = []
        doc_link = "docs/troubleshooting/index.md"
        code = "PVS_ERR"
        if matches:
            top = matches[0]
            code = top.code
            doc_link = top.documentation_link
            steps.extend(line.strip() for line in top.remediation_hint.splitlines() if line.strip())
        elif causes:
            code = causes[0].pattern_id.upper()
            doc_link = causes[0].documentation_link
            steps.extend(causes[0].remediation)
        else:
            steps.append("Run `pvs-diagnose --category=all --verbose --fix`.")
            steps.append("Run `pvs-repl` and use `inspect` or `logs` to investigate.")
        wrapped = ActionableError(
            message=raw,
            error_code=code,
            remediation_steps=steps,
            documentation_link=doc_link,
        )
        rendered = str(wrapped)

    if console is not None:
        console.print(rendered)
    return rendered


__all__ = [
    "DEVX_ERROR_TEMPLATES",
    "ActionableError",
    "AdapterAuthenticationError",
    "DevXErrorTemplate",
    "create_devx_error",
    "format_exception_rich",
]
