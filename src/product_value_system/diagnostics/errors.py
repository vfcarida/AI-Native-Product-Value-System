"""Actionable error hierarchy and 55-entry remediation catalog (W8-02).

Provides ``ActionableError`` and a structured catalog of 55+ production error
modes across adapters, networking, configuration, security/OWASP, Zero-Trust
sandboxing, orchestration/Sagas, caching/routing, SLO/canary delivery, and
persistence/outcomes — every entry carrying an explicit ``remediation_hint``
and ``documentation_link``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class ActionableError(Exception):
    """Exception enriched with a concrete remediation hint and runbook link."""

    def __init__(
        self,
        message: str,
        *,
        remediation_hint: str,
        documentation_link: str = "docs/troubleshooting/index.md",
        error_code: str = "PVS-ERR-000",
        original_exception: Exception | None = None,
    ) -> None:
        self.raw_message = message
        self.remediation_hint = remediation_hint
        self.documentation_link = documentation_link
        self.error_code = error_code
        self.original_exception = original_exception
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Render an operator-friendly error message with remediation steps."""
        lines = [
            f"[{self.error_code}] {self.raw_message}",
            "",
            "Remediation:",
            self.remediation_hint,
            "",
            f"Documentation: {self.documentation_link}",
        ]
        if self.original_exception is not None:
            lines.append(
                f"Caused by: {type(self.original_exception).__name__}: {self.original_exception}"
            )
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this error to a structured JSON-compatible dictionary."""
        return {
            "error_code": self.error_code,
            "message": self.raw_message,
            "remediation_hint": self.remediation_hint,
            "documentation_link": self.documentation_link,
            "caused_by": (
                f"{type(self.original_exception).__name__}: {self.original_exception}"
                if self.original_exception is not None
                else None
            ),
        }


@dataclass(frozen=True)
class ErrorCatalogEntry:
    """Catalog specification for a known failure mode and its remediation."""

    code: str
    category: str
    title: str
    message_template: str
    remediation_hint: str
    documentation_link: str
    keywords: tuple[str, ...]


ACTIONABLE_ERROR_CATALOG: dict[str, ErrorCatalogEntry] = {
    entry.code: entry
    for entry in (
        # --- Adapter & Provider Authentication (10) ---
        ErrorCatalogEntry(
            code="PVS-AUTH-001",
            category="adapter",
            title="Anthropic API Authentication Failed (401)",
            message_template="Anthropic API rejected credentials (HTTP 401 Unauthorized).",
            remediation_hint=(
                "1. Verify ANTHROPIC_API_KEY starts with 'sk-ant-' and has no trailing "
                "spaces.\n"
                "2. Rotate expired keys at https://console.anthropic.com/.\n"
                "3. Run `pvs-diagnose --category=adapter --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            keywords=("anthropic", "401", "sk-ant-", "unauthorized"),
        ),
        ErrorCatalogEntry(
            code="PVS-AUTH-002",
            category="adapter",
            title="OpenAI API Authentication Failed (401)",
            message_template="OpenAI API rejected credentials (HTTP 401 Unauthorized).",
            remediation_hint=(
                "1. Verify OPENAI_API_KEY starts with 'sk-' and belongs to an active org.\n"
                "2. Check billing/quota limits in OpenAI platform settings.\n"
                "3. Run `pvs-diagnose --category=adapter --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            keywords=("openai", "401", "openai_api_key", "invalid_api_key"),
        ),
        ErrorCatalogEntry(
            code="PVS-AUTH-003",
            category="adapter",
            title="Google Gemini API Key Rejected (403)",
            message_template=(
                "Google Gemini API denied request due to invalid key or API restriction."
            ),
            remediation_hint=(
                "1. Verify GOOGLE_API_KEY or GEMINI_API_KEY is set and enabled for "
                "Generative "
                "Language API.\n"
                "2. Check API key IP/referrer restrictions in Google Cloud Console.\n"
                "3. Run `pvs-diagnose --category=adapter`."
            ),
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            keywords=("gemini", "google_api_key", "403", "api_key_invalid"),
        ),
        ErrorCatalogEntry(
            code="PVS-AUTH-004",
            category="adapter",
            title="AWS Bedrock IAM or STS Credential Failure",
            message_template=(
                "AWS Bedrock InvokeModel failed with AccessDeniedException or expired STS token."
            ),
            remediation_hint=(
                "1. Confirm AWS_REGION/AWS_DEFAULT_REGION and IRSA/OIDC role trust policy.\n"
                "2. Grant bedrock:InvokeModel and bedrock:InvokeModelWithResponseStream.\n"
                "3. Run `aws sts get-caller-identity` and `pvs-diagnose --category=adapter`."
            ),
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            keywords=("bedrock", "accessdenied", "sts", "aws_region", "irsa"),
        ),
        ErrorCatalogEntry(
            code="PVS-AUTH-005",
            category="adapter",
            title="Azure OpenAI Endpoint or Key Incomplete",
            message_template=(
                "Azure OpenAI requires both AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT."
            ),
            remediation_hint=(
                "1. Export AZURE_OPENAI_ENDPOINT='https://<resource>.openai.azure.com/'.\n"
                "2. Export AZURE_OPENAI_API_KEY and verify deployment name matches.\n"
                "3. Run `pvs-diagnose --category=adapter`."
            ),
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            keywords=("azure", "azure_openai", "deployment"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-006",
            category="adapter",
            title="Ollama Local Inference Endpoint Unreachable",
            message_template="Could not reach Ollama inference server at configured OLLAMA_HOST.",
            remediation_hint=(
                "1. Start Ollama daemon (`ollama serve`) and pull the target model.\n"
                "2. Verify OLLAMA_HOST uses http:// or https:// (default "
                "http://localhost:11434).\n"
                "3. Run `pvs-diagnose --category=adapter`."
            ),
            documentation_link="docs/troubleshooting/runbooks/integration_issues.md",
            keywords=("ollama", "11434", "ollama_host"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-007",
            category="adapter",
            title="LLM Provider Rate Limit Exceeded (429)",
            message_template="Provider returned HTTP 429 Too Many Requests.",
            remediation_hint=(
                "1. Honor Retry-After header with exponential backoff and jitter.\n"
                "2. Enable multi-tier prompt caching and multi-provider routing fallback.\n"
                "3. Review provider RPM/TPM quota tier."
            ),
            documentation_link="docs/troubleshooting/runbooks/rate_limiting.md",
            keywords=("429", "rate limit", "too many requests", "retry-after"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-008",
            category="adapter",
            title="Model Context Window Token Limit Exceeded",
            message_template="Prompt + max_tokens exceeded the selected model's context window.",
            remediation_hint=(
                "1. Enable ContextManager summarization/pruning on long agent trajectories.\n"
                "2. Reduce max_tokens or route to a 200K-context model (Claude Sonnet).\n"
                "3. Inspect token breakdown via `pvs-diagnose --category=performance`."
            ),
            documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
            keywords=("context_length_exceeded", "max_tokens", "token limit", "too many tokens"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-009",
            category="adapter",
            title="Structured Output Schema Validation Failed",
            message_template="Model response failed JSON extraction or Pydantic schema validation.",
            remediation_hint=(
                "1. Confirm the system prompt instructs strict JSON matching the target "
                "schema.\n"
                "2. Increase structured-output retry attempts or lower sampling "
                "temperature.\n"
                "3. Inspect raw_output on StructuredOutputError."
            ),
            documentation_link="docs/troubleshooting/runbooks/evaluation_pipeline_errors.md",
            keywords=("structuredoutputerror", "json", "schema validation", "pydantic"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-010",
            category="adapter",
            title="Unsupported Multimodal Vision Payload",
            message_template=(
                "Image attachment exceeded provider size limits or used an unsupported MIME type."
            ),
            remediation_hint=(
                "1. Encode images as image/png, image/jpeg, image/gif, or image/webp under 5 "
                "MB.\n"
                "2. Confirm target adapter supports multimodal messages.\n"
                "3. Verify base64 payload has no data-URI prefix when raw base64 is expected."
            ),
            documentation_link="docs/troubleshooting/runbooks/integration_issues.md",
            keywords=("vision", "image", "base64", "media_type"),
        ),
        # --- Network & TLS (6) ---
        ErrorCatalogEntry(
            code="PVS-NET-001",
            category="network",
            title="Upstream Network Request Timed Out",
            message_template="HTTP request exceeded configured read/connect timeout.",
            remediation_hint=(
                "1. Increase timeout (`pvs-diagnose --category=network --timeout=60`).\n"
                "2. Check upstream provider status page and VPC NAT/PrivateLink health.\n"
                "3. Enable streaming for long LLM completions."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("timeout", "timed out", "readtimeout", "connecttimeout"),
        ),
        ErrorCatalogEntry(
            code="PVS-NET-002",
            category="network",
            title="DNS Hostname Resolution Failed",
            message_template="System DNS resolver failed to resolve target hostname (gaierror).",
            remediation_hint=(
                "1. Inspect /etc/resolv.conf, CoreDNS pods, or Route 53 private hosted "
                "zones.\n"
                "2. Verify Kubernetes NetworkPolicy permits UDP/TCP port 53 to CoreDNS.\n"
                "3. Run `pvs-diagnose --category=network --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("dns", "getaddrinfo", "gaierror", "nxdomain"),
        ),
        ErrorCatalogEntry(
            code="PVS-NET-003",
            category="network",
            title="TLS Certificate Verification Failed",
            message_template="SSL handshake rejected upstream server certificate chain.",
            remediation_hint=(
                "1. Set SSL_CERT_FILE or REQUESTS_CA_BUNDLE to a valid CA bundle (certifi).\n"
                "2. Import corporate SSL-inspection proxy root CA rather than disabling "
                "verify.\n"
                "3. Run `pvs-diagnose --category=network`."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("ssl", "tls", "certificate_verify_failed", "ca bundle"),
        ),
        ErrorCatalogEntry(
            code="PVS-NET-004",
            category="network",
            title="HTTP Proxy Authentication or Routing Error (407)",
            message_template="Outbound proxy rejected connection or misrouted internal traffic.",
            remediation_hint=(
                "1. Verify HTTPS_PROXY/HTTP_PROXY scheme, credentials, and reachability.\n"
                "2. Add localhost,127.0.0.1,.svc.cluster.local to NO_PROXY.\n"
                "3. Run `pvs-diagnose --category=network --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("proxy", "407", "https_proxy", "no_proxy"),
        ),
        ErrorCatalogEntry(
            code="PVS-NET-005",
            category="network",
            title="Sandbox Egress Filter Blocked Destination",
            message_template=(
                "Zero-Trust egress filter denied outbound request to unapproved host/CIDR."
            ),
            remediation_hint=(
                "1. Verify target host is an approved LLM API domain, never IMDS "
                "169.254.169.254.\n"
                "2. Add legitimately required domain to NetworkFilter allow-list with "
                "security review.\n"
                "3. Run `pvs-diagnose --category=network`."
            ),
            documentation_link="docs/troubleshooting/runbooks/gvisor_sandbox_failures.md",
            keywords=("egress", "networkfilter", "169.254.169.254", "blocked domain"),
        ),
        ErrorCatalogEntry(
            code="PVS-NET-006",
            category="network",
            title="Local Loopback Bind or Port Conflict",
            message_template=(
                "Failed to bind local diagnostic or service port (Address already in use)."
            ),
            remediation_hint=(
                "1. Identify the process holding the port (`netstat -ano` or `lsof -i "
                ":<port>`).\n"
                "2. Stop the conflicting process or configure an alternate port.\n"
                "3. Re-run `pvs-diagnose --category=network`."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("address already in use", "eaddrinuse", "loopback", "port conflict"),
        ),
        # --- Configuration & Schema (6) ---
        ErrorCatalogEntry(
            code="PVS-CFG-001",
            category="config",
            title="Invalid YAML Configuration Syntax",
            message_template="YAML parser encountered malformed indentation or syntax error.",
            remediation_hint=(
                "1. Validate indentation (spaces, never tabs) and quote special characters.\n"
                "2. Run `pvs-diagnose --category=config --verbose` to locate the exact "
                "file/line.\n"
                "3. Validate against schemas in "
                "`src/product_value_system/contracts/config_schemas.py`."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("yaml", "scannererror", "parsererror", "yamlerror"),
        ),
        ErrorCatalogEntry(
            code="PVS-CFG-002",
            category="config",
            title="Configuration Contract Schema Violation",
            message_template="Loaded configuration object failed Pydantic/JSONSchema validation.",
            remediation_hint=(
                "1. Inspect missing required keys or wrong field types in the reported "
                "config.\n"
                "2. Run `pvs-diagnose --category=config --verbose`.\n"
                "3. Compare with defaults in `config/`."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("validationerror", "config_schemas", "missing required"),
        ),
        ErrorCatalogEntry(
            code="PVS-CFG-003",
            category="config",
            title="Package Version Parity Drift",
            message_template=(
                "pyproject.toml version does not match product_value_system.__version__."
            ),
            remediation_hint=(
                "1. Align `version` in `pyproject.toml` and `__version__` in "
                "`__version__.py`.\n"
                "2. Update CHANGELOG.md to match the release tag.\n"
                "3. Verify with `pvs-diagnose --category=config`."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("version mismatch", "version parity", "__version__"),
        ),
        ErrorCatalogEntry(
            code="PVS-CFG-004",
            category="config",
            title="Requirements Lockfile Out of Sync",
            message_template=(
                "requirements.lock does not match core dependencies in pyproject.toml."
            ),
            remediation_hint=(
                "1. Run `python scripts/generate-lockfile.py --check` to inspect drift.\n"
                "2. Regenerate lockfile with `python scripts/generate-lockfile.py` if "
                "intended.\n"
                "3. Verify `pvs-diagnose --category=config` passes."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("requirements.lock", "lockfile", "generate-lockfile"),
        ),
        ErrorCatalogEntry(
            code="PVS-CFG-005",
            category="config",
            title="Required Environment Variable Missing",
            message_template="Mandatory runtime environment variable was not supplied.",
            remediation_hint=(
                "1. Copy `.env.example` or pull secrets from AWS Secrets Manager / Vault.\n"
                "2. Export the missing variable before restarting the service.\n"
                "3. Run `pvs-diagnose --category=config --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("environment variable", "env var", "keyerror"),
        ),
        ErrorCatalogEntry(
            code="PVS-CFG-006",
            category="config",
            title="Helm Security Values Hardening Gap",
            message_template="Helm chart values missing mandatory Zero-Trust security defaults.",
            remediation_hint=(
                "1. Ensure `runAsNonRoot: true`, `readOnlyRootFilesystem: true`, and `drop: "
                "[ALL]`.\n"
                "2. Set `runtimeClassName: gvisor` for AI execution pods.\n"
                "3. Run `pvs-diagnose --category=config` and `pytest "
                "tests/security/test_zero_trust_sandbox.py`."
            ),
            documentation_link="docs/troubleshooting/runbooks/gvisor_sandbox_failures.md",
            keywords=("helm", "securitycontext", "runasnonroot", "readonlyrootfilesystem"),
        ),
        # --- Security, Policy & OWASP LLM Top 10 (10) ---
        ErrorCatalogEntry(
            code="PVS-SEC-001",
            category="security",
            title="Cedar Authorization Policy Denied Action",
            message_template=(
                "Cedar PolicyEngine returned DENY (explicit forbid or no matching permit)."
            ),
            remediation_hint=(
                "1. Inspect principal role, action, resource, and context attributes in "
                "audit "
                "log.\n"
                "2. Verify policy rules in `src/product_value_system/policy/policies/`.\n"
                "3. Run `pytest tests/policy/ -q` to check for breaking policy changes."
            ),
            documentation_link="docs/troubleshooting/runbooks/cedar_policy_denials.md",
            keywords=("cedar", "forbid", "policy denied", "authorization denied"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-002",
            category="security",
            title="Cedar Policy Syntax or Parse Error",
            message_template="One or more .cedar policy files contain invalid syntax.",
            remediation_hint=(
                "1. Validate every `permit`/`forbid` block terminates with a semicolon.\n"
                "2. Run `pvs-diagnose --category=config` and `pytest tests/policy/`.\n"
                "3. Use PolicyVersionManager diff before deploying policy updates."
            ),
            documentation_link="docs/troubleshooting/runbooks/cedar_policy_denials.md",
            keywords=("cedar syntax", ".cedar", "policy parse"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-003",
            category="security",
            title="Prompt Injection Blocked (OWASP LLM01)",
            message_template=(
                "PromptInjectionDetector classified user input as an adversarial injection."
            ),
            remediation_hint=(
                "1. Review matched pattern category and risk score in security audit logs.\n"
                "2. If legitimate prompt triggered a false positive, follow tuning runbook.\n"
                "3. Never disable LLM01 detection globally in production."
            ),
            documentation_link="docs/troubleshooting/runbooks/prompt_injection_false_positives.md",
            keywords=("prompt injection", "llm01", "adversarial", "jailbreak"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-004",
            category="security",
            title="Sensitive Secret or PII Detected (OWASP LLM06)",
            message_template="HybridSecretDetector flagged credentials or PII in prompt or output.",
            remediation_hint=(
                "1. Immediately revoke and rotate any real credential that entered logs or "
                "prompts.\n"
                "2. Redact PII using `HybridSecretDetector.redact(...)` before LLM "
                "invocation.\n"
                "3. Review `docs/troubleshooting/runbooks/secret_detection_alerts.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/secret_detection_alerts.md",
            keywords=("secret detected", "pii", "llm06", "presidio", "credential leak"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-005",
            category="security",
            title="Training Data Poisoning Anomaly (OWASP LLM03)",
            message_template=(
                "DataPoisoningDetector quarantined dataset due to anomaly or integrity mismatch."
            ),
            remediation_hint=(
                "1. Verify SHA-256 dataset checksum and provenance signature.\n"
                "2. Inspect flagged outlier samples in quarantine report.\n"
                "3. Re-run `pytest tests/security/test_owasp_complete.py`."
            ),
            documentation_link="docs/troubleshooting/runbooks/secret_detection_alerts.md",
            keywords=("poisoning", "llm03", "backdoor", "dataset integrity"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-006",
            category="security",
            title="Supply Chain Verification Failed (OWASP LLM05)",
            message_template=(
                "SBOM/provenance or CVE scan blocked an unverified dependency or model."
            ),
            remediation_hint=(
                "1. Regenerate SBOM and inspect flagged CVEs or unpinned versions.\n"
                "2. Verify model weights checksum and trusted registry origin.\n"
                "3. Run `python scripts/generate-lockfile.py --check`."
            ),
            documentation_link="docs/troubleshooting/runbooks/configuration_errors.md",
            keywords=("sbom", "llm05", "supply chain", "provenance", "cve"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-007",
            category="security",
            title="Unverified Claim / Hallucination Flagged (OWASP LLM09)",
            message_template=(
                "MisinformationGuard detected low-confidence or contradicted factual claims."
            ),
            remediation_hint=(
                "1. Ground prompts with verified retrieval context (RAG) and explicit "
                "citations.\n"
                "2. Route high-stakes outputs through human-in-the-loop review.\n"
                "3. Inspect calibration score in evaluation logs."
            ),
            documentation_link="docs/troubleshooting/runbooks/evaluation_pipeline_errors.md",
            keywords=("misinformation", "hallucination", "llm09", "fact-check"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-008",
            category="security",
            title="Model Extraction / Theft Rate Limit Triggered (OWASP LLM10)",
            message_template=(
                "ModelTheftProtector throttled systematic probing/distillation pattern."
            ),
            remediation_hint=(
                "1. Audit caller identity, query entropy, and extraction score.\n"
                "2. Block abusive API keys or adjust legitimate batch evaluation quotas.\n"
                "3. Verify watermark verification in security logs."
            ),
            documentation_link="docs/troubleshooting/runbooks/rate_limiting.md",
            keywords=("model theft", "extraction", "llm10", "distillation"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-009",
            category="security",
            title="gVisor RuntimeClass or Seccomp Sandbox Failure",
            message_template=(
                "Pod failed scheduling or execution under gVisor (runsc) + Seccomp profile."
            ),
            remediation_hint=(
                "1. Verify Kubernetes nodes have gVisor RuntimeClass (`runsc`) installed.\n"
                "2. Check blocked syscall in dmesg/Seccomp audit log before updating "
                "profile.\n"
                "3. Follow `docs/troubleshooting/runbooks/gvisor_sandbox_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/gvisor_sandbox_failures.md",
            keywords=("gvisor", "runsc", "seccomp", "apparmor", "runtimeclass"),
        ),
        ErrorCatalogEntry(
            code="PVS-SEC-010",
            category="security",
            title="Falco Runtime Threat Alert Fired",
            message_template=(
                "Falco detected unexpected shell spawn, sensitive file read, or breakout syscall."
            ),
            remediation_hint=(
                "1. Isolate affected pod (`kubectl label pod ... quarantine=true`) "
                "immediately.\n"
                "2. Capture forensic logs and inspect Falco rule ID + container command "
                "line.\n"
                "3. Follow `docs/troubleshooting/runbooks/falco_runtime_alerts.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/falco_runtime_alerts.md",
            keywords=("falco", "container breakout", "runtime alert", "ptrace"),
        ),
        # --- Orchestration, State Machine & Saga (6) ---
        ErrorCatalogEntry(
            code="PVS-ORCH-001",
            category="orchestration",
            title="Invalid State Machine Transition",
            message_template="Attempted lifecycle transition is disallowed from the current stage.",
            remediation_hint=(
                "1. Check allowed transitions in `StateMachine` and current stage metadata.\n"
                "2. Verify required stage artifacts and gate approvals exist before "
                "transitioning.\n"
                "3. See `docs/troubleshooting/runbooks/state_machine_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/state_machine_failures.md",
            keywords=("invalid transition", "state machine", "transitionerror"),
        ),
        ErrorCatalogEntry(
            code="PVS-ORCH-002",
            category="orchestration",
            title="Workflow DAG Cycle or Unreachable Stage Detected",
            message_template=(
                "EnhancedWorkflowEngine rejected workflow containing cyclic dependencies."
            ),
            remediation_hint=(
                "1. Inspect stage `depends_on` edges to remove circular references.\n"
                "2. Validate workflow templates via `pvs-diagnose --category=integration`.\n"
                "3. Run `pytest tests/orchestrator/ -q`."
            ),
            documentation_link="docs/troubleshooting/runbooks/state_machine_failures.md",
            keywords=("cycle", "dag", "workflow", "topological"),
        ),
        ErrorCatalogEntry(
            code="PVS-ORCH-003",
            category="orchestration",
            title="Agent Harness Checkpoint Restore Failed",
            message_template=(
                "CheckpointManager could not deserialize or verify saved execution snapshot."
            ),
            remediation_hint=(
                "1. Verify checkpoint backend storage path/permissions and schema version.\n"
                "2. Inspect corrupted snapshot ID and fall back to prior clean checkpoint.\n"
                "3. See `docs/troubleshooting/runbooks/memory_backend_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/memory_backend_failures.md",
            keywords=("checkpoint", "restore", "snapshot", "corrupt"),
        ),
        ErrorCatalogEntry(
            code="PVS-ORCH-004",
            category="orchestration",
            title="Memory Backend Unreachable or Context Overflow",
            message_template="MemoryManager failed to persist or prune agent conversation context.",
            remediation_hint=(
                "1. Check SQLite/Redis/PostgreSQL memory backend health and disk space.\n"
                "2. Lower context token budget or enable sliding-window summarization.\n"
                "3. See `docs/troubleshooting/runbooks/memory_backend_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/memory_backend_failures.md",
            keywords=("memory backend", "contextmanager", "memorymanager", "episodic"),
        ),
        ErrorCatalogEntry(
            code="PVS-ORCH-005",
            category="orchestration",
            title="Distributed Saga Forward Step Failed",
            message_template=(
                "A Saga step threw an unrecoverable error and triggered reverse compensation."
            ),
            remediation_hint=(
                "1. Inspect the failing step name and error payload in Saga execution log.\n"
                "2. Confirm reverse compensation completed cleanly (status=COMPENSATED).\n"
                "3. See `docs/troubleshooting/runbooks/saga_compensation_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/saga_compensation_failures.md",
            keywords=("saga", "step failed", "compensated"),
        ),
        ErrorCatalogEntry(
            code="PVS-ORCH-006",
            category="orchestration",
            title="Distributed Saga Compensation Failed (Partial Rollback)",
            message_template=(
                "One or more Saga compensating transactions failed; manual reconciliation needed."
            ),
            remediation_hint=(
                "1. Page on-call SRE and freeze retries for the affected saga_id.\n"
                "2. Inspect Saga dead-letter log and replay idempotent compensation "
                "handlers.\n"
                "3. Follow `docs/troubleshooting/runbooks/saga_compensation_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/saga_compensation_failures.md",
            keywords=("compensation failed", "partial rollback", "saga_id", "dead-letter"),
        ),
        # --- Performance, Caching & Routing (6) ---
        ErrorCatalogEntry(
            code="PVS-PERF-001",
            category="performance",
            title="L1 Memory Cache Thrashing / Low Hit Rate",
            message_template="L1 LRU cache eviction rate is excessive or hit ratio fell below 40%.",
            remediation_hint=(
                "1. Increase L1 cache max_entries within container memory headroom.\n"
                "2. Normalize prompt whitespace/system headers so identical prompts share "
                "keys.\n"
                "3. Run `pvs-diagnose --category=performance --verbose`."
            ),
            documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
            keywords=("l1 cache", "hit rate", "eviction", "cache miss"),
        ),
        ErrorCatalogEntry(
            code="PVS-PERF-002",
            category="performance",
            title="L2 Disk SQLite Cache Locked or Full",
            message_template=(
                "L2 persistent disk cache encountered database lock or disk quota error."
            ),
            remediation_hint=(
                "1. Check free disk space (`pvs-diagnose --category=performance`).\n"
                "2. Enable SQLite WAL mode and increase busy_timeout.\n"
                "3. Purge expired L2 cache entries if volume is near capacity."
            ),
            documentation_link="docs/troubleshooting/runbooks/memory_backend_failures.md",
            keywords=("sqlite", "database is locked", "l2 cache", "disk full"),
        ),
        ErrorCatalogEntry(
            code="PVS-PERF-003",
            category="performance",
            title="L3 Redis Distributed Cache Connection Refused",
            message_template="Unable to connect to L3 Redis/ElastiCache cluster.",
            remediation_hint=(
                "1. Verify REDIS_URL, TLS flag, auth token, and security group ingress.\n"
                "2. Confirm graceful fallback to L1/L2 cache is active while restoring "
                "Redis.\n"
                "3. Run `pvs-diagnose --category=network`."
            ),
            documentation_link="docs/troubleshooting/runbooks/memory_backend_failures.md",
            keywords=("redis", "elasticache", "l3 cache", "connection refused"),
        ),
        ErrorCatalogEntry(
            code="PVS-PERF-004",
            category="performance",
            title="L4 Semantic Vector Cache Query Failure",
            message_template="pgvector semantic cache similarity lookup failed or timed out.",
            remediation_hint=(
                "1. Verify `CREATE EXTENSION IF NOT EXISTS vector` and HNSW/IVFFlat index.\n"
                "2. Confirm embedding dimension matches stored vector column.\n"
                "3. Check PostgreSQL slow query log."
            ),
            documentation_link="docs/troubleshooting/runbooks/postgres_migration_errors.md",
            keywords=("pgvector", "semantic cache", "l4 cache", "cosine similarity"),
        ),
        ErrorCatalogEntry(
            code="PVS-PERF-005",
            category="performance",
            title="Model Router Complexity Classifier Latency Breach",
            message_template="ComplexityAnalyzer exceeded the 10 ms routing latency budget.",
            remediation_hint=(
                "1. Profile input prompt size and disable heavy feature extractors on hot "
                "path.\n"
                "2. Run `pvs-diagnose --category=performance --verbose`.\n"
                "3. Verify `config/routing_policies.yaml` complexity thresholds."
            ),
            documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
            keywords=("complexityanalyzer", "routing latency", "modelrouter"),
        ),
        ErrorCatalogEntry(
            code="PVS-PERF-006",
            category="performance",
            title="No Eligible Model Satisfies Routing Constraints",
            message_template=(
                "CostOptimizer / ModelRouter found zero healthy models within cost/latency bounds."
            ),
            remediation_hint=(
                "1. Relax max_cost_usd or max_latency_ms constraints in "
                "`config/routing_policies.yaml`.\n"
                "2. Verify at least one fallback model circuit breaker is CLOSED.\n"
                "3. Run `pvs-diagnose --category=config`."
            ),
            documentation_link="docs/troubleshooting/runbooks/performance_degradation.md",
            keywords=("no eligible model", "costoptimizer", "pareto", "circuit breaker"),
        ),
        # --- Observability, SLO & Progressive Delivery (5) ---
        ErrorCatalogEntry(
            code="PVS-SLO-001",
            category="observability",
            title="SLO Error Budget Exhausted or High Burn Rate",
            message_template=(
                "Fast-burn SLO alert triggered (>2x burn rate or <10% error budget left)."
            ),
            remediation_hint=(
                "1. Freeze all non-emergency feature deployments immediately.\n"
                "2. Inspect Grafana SLO Compliance dashboard for failing SLI dimension.\n"
                "3. Follow `docs/troubleshooting/runbooks/slo_budget_exhaustion.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
            keywords=("slo", "error budget", "burn rate", "sli"),
        ),
        ErrorCatalogEntry(
            code="PVS-SLO-002",
            category="observability",
            title="Prometheus Metrics Scrape or OTLP Export Failure",
            message_template=(
                "Telemetry pipeline failed to scrape /metrics or export OpenTelemetry spans."
            ),
            remediation_hint=(
                "1. Verify OTEL_EXPORTER_OTLP_ENDPOINT and Prometheus ServiceMonitor "
                "selectors.\n"
                "2. Check OTel Collector pod logs for dropped spans or auth errors.\n"
                "3. Validate dashboards via `pvs-diagnose --category=dependency`."
            ),
            documentation_link="docs/troubleshooting/runbooks/slo_budget_exhaustion.md",
            keywords=("prometheus", "otlp", "opentelemetry", "scrape"),
        ),
        ErrorCatalogEntry(
            code="PVS-DLV-003",
            category="delivery",
            title="Canary Rollout Failed Automated Quality Gate",
            message_template=(
                "Flagger/Istio canary analysis detected SLO violation and initiated rollback."
            ),
            remediation_hint=(
                "1. Verify canary traffic weight returned to 0% (`kubectl describe "
                "canary`).\n"
                "2. Compare canary vs primary error rate, latency, and quality score.\n"
                "3. Follow `docs/troubleshooting/runbooks/canary_rollback_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/canary_rollback_failures.md",
            keywords=("canary", "flagger", "istio", "rollback"),
        ),
        ErrorCatalogEntry(
            code="PVS-DLV-004",
            category="delivery",
            title="Feature Flag Evaluation Error (Fallback Served)",
            message_template=(
                "FeatureFlagEvaluator could not evaluate targeting rule and returned default."
            ),
            remediation_hint=(
                "1. Inspect targeting rule operators and user context attributes.\n"
                "2. Run `pvs-diagnose --category=integration --verbose`.\n"
                "3. Check `docs/troubleshooting/runbooks/feature_flag_sync_issues.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/feature_flag_sync_issues.md",
            keywords=("feature flag", "targeting rule", "flag evaluator"),
        ),
        ErrorCatalogEntry(
            code="PVS-DLV-005",
            category="delivery",
            title="Feature Flag Real-Time WebSocket Sync Disconnected",
            message_template=(
                "FeatureFlagClient lost WebSocket stream to FlagService; using cached snapshot."
            ),
            remediation_hint=(
                "1. Verify FlagService health endpoint and WebSocket proxy upgrade headers.\n"
                "2. Confirm SDK reconnect backoff and local cache TTL are configured.\n"
                "3. See `docs/troubleshooting/runbooks/feature_flag_sync_issues.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/feature_flag_sync_issues.md",
            keywords=("websocket", "flag sync", "flagservice", "kill switch"),
        ),
        # --- Persistence, Evaluation & Outcomes (6) ---
        ErrorCatalogEntry(
            code="PVS-DB-001",
            category="database",
            title="PostgreSQL Connection Pool Exhausted or Refused",
            message_template="Database client could not acquire a PostgreSQL connection.",
            remediation_hint=(
                "1. Verify DATABASE_URL, Aurora cluster endpoint, SSL mode, and security "
                "groups.\n"
                "2. Inspect active connections (`pg_stat_activity`) and increase pool "
                "size/PgBouncer.\n"
                "3. Follow `docs/troubleshooting/runbooks/postgres_migration_errors.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/postgres_migration_errors.md",
            keywords=("postgresql", "postgres", "asyncpg", "connection pool"),
        ),
        ErrorCatalogEntry(
            code="PVS-DB-002",
            category="database",
            title="SQL Schema Migration Failed (001-009)",
            message_template=(
                "Database migration script aborted due to non-idempotent DDL or lock timeout."
            ),
            remediation_hint=(
                "1. Confirm migrations 001-009 use IF NOT EXISTS / idempotent guards.\n"
                "2. Check for conflicting schema locks and run against staging first.\n"
                "3. Follow `docs/troubleshooting/runbooks/postgres_migration_errors.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/postgres_migration_errors.md",
            keywords=("migration", "alembic", "relation already exists", "ddl"),
        ),
        ErrorCatalogEntry(
            code="PVS-EVAL-003",
            category="evaluation",
            title="Golden Dataset Checksum or Schema Integrity Failure",
            message_template=(
                "Golden dataset JSONL failed record count, schema, or SHA-256 verification."
            ),
            remediation_hint=(
                "1. Verify `tests/fixtures/golden_datasets/product_value_v1.jsonl` was not "
                "corrupted.\n"
                "2. Re-run `pvs-diagnose --category=integration --verbose`.\n"
                "3. See `docs/troubleshooting/runbooks/evaluation_pipeline_errors.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/evaluation_pipeline_errors.md",
            keywords=("golden dataset", "sha-256", "jsonl", "regression gate"),
        ),
        ErrorCatalogEntry(
            code="PVS-OUT-004",
            category="outcomes",
            title="Insufficient Sample Size for Causal Attribution",
            message_template=(
                "PSM/DiD/RDD estimator has too few treated or control units for valid inference."
            ),
            remediation_hint=(
                "1. Collect at least 30 treated and 30 control observations before "
                "attributing impact.\n"
                "2. Run PowerAnalyzer to compute required sample size for target MDE.\n"
                "3. See `docs/troubleshooting/runbooks/outcome_attribution_warnings.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/outcome_attribution_warnings.md",
            keywords=("causal", "attribution", "psm", "sample size", "did"),
        ),
        ErrorCatalogEntry(
            code="PVS-OUT-005",
            category="outcomes",
            title="Causal Covariate Balance / Parallel Trends Warning",
            message_template="Propensity score matching SMD > 0.1 or parallel-trends test failed.",
            remediation_hint=(
                "1. Inspect covariate balance table and tighten caliper width.\n"
                "2. Cross-validate effect direction using Difference-in-Differences or ITS.\n"
                "3. See `docs/troubleshooting/runbooks/outcome_attribution_warnings.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/outcome_attribution_warnings.md",
            keywords=("parallel trends", "smd", "propensity", "covariat"),
        ),
        ErrorCatalogEntry(
            code="PVS-EXP-006",
            category="experiments",
            title="Underpowered Experiment Design Blocked",
            message_template=(
                "Configured A/B experiment has statistical power < 0.80 at alpha = 0.05."
            ),
            remediation_hint=(
                "1. Increase experiment duration/traffic or target a larger MDE.\n"
                "2. Use stratified sampling or Thompson Sampling bandit where appropriate.\n"
                "3. See `docs/troubleshooting/runbooks/outcome_attribution_warnings.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/outcome_attribution_warnings.md",
            keywords=("power analysis", "underpowered", "mde", "experiment"),
        ),
        ErrorCatalogEntry(
            code="PVS-ADPT-011",
            category="adapters",
            title="Upstream Provider 5xx Server Error",
            message_template=(
                "Upstream LLM provider returned HTTP 500/503 server error."
            ),
            remediation_hint=(
                "1. Retry with exponential backoff or route through `ModelGateway` fallback.\n"
                "2. Check provider status page and circuit-breaker metrics.\n"
                "3. See `docs/troubleshooting/runbooks/network_failures.md`."
            ),
            documentation_link="docs/troubleshooting/runbooks/network_failures.md",
            keywords=("500", "503", "internal server error", "service unavailable", "upstream"),
        ),
        ErrorCatalogEntry(
            code="PVS-DEVX-001",
            category="devx",
            title="Unsupported Python Runtime Version",
            message_template=(
                "Unsupported Python version detected; PVS requires Python 3.12 or newer."
            ),
            remediation_hint=(
                "1. Install Python 3.12+ via pyenv, uv, or python.org.\n"
                "2. Recreate the virtual environment and run `pip install -e '.[dev]'`.\n"
                "3. See `docs/onboarding/dev_environment_setup.md`."
            ),
            documentation_link="docs/onboarding/dev_environment_setup.md",
            keywords=("python 3.12", "unsupported python", "python version", "venv"),
        ),
        ErrorCatalogEntry(
            code="PVS-DEVX-002",
            category="devx",
            title="Missing Optional Dependency Group",
            message_template=(
                "An optional PVS feature dependency group is not installed "
                "in the active environment."
            ),
            remediation_hint=(
                "1. Install the required extra, e.g. `pip install -e '.[dev,quality,eval]'`.\n"
                "2. Run `pvs-diagnose --category=config --verbose` to inspect installed extras.\n"
                "3. See `docs/onboarding/dev_environment_setup.md`."
            ),
            documentation_link="docs/onboarding/dev_environment_setup.md",
            keywords=("modulenotfounderror", "optional dependency", "extra", "pip install"),
        ),
    )
}


def resolve_canonical_error_code(code: str) -> str:
    """Normalize legacy underscore codes (e.g. ``AUTH_001``) to canonical ``PVS-AUTH-001``."""
    raw = code.strip().upper()
    if raw in ACTIONABLE_ERROR_CATALOG:
        return raw
    candidate = f"PVS-{raw.replace('_', '-')}"
    if candidate in ACTIONABLE_ERROR_CATALOG:
        return candidate
    return raw


def build_actionable_error(
    code: str,
    detail: str = "",
    *,
    original_exception: Exception | None = None,
) -> ActionableError:
    """Instantiate an ``ActionableError`` from a catalog error code.

    Args:
        code: Catalog code such as ``"PVS-AUTH-001"`` (or legacy alias ``"AUTH_001"``).
        detail: Optional extra runtime context appended to the base message.
        original_exception: Optional underlying exception cause.

    Returns:
        Configured ``ActionableError`` with remediation hint and runbook link.
    """
    canonical = resolve_canonical_error_code(code)
    entry = ACTIONABLE_ERROR_CATALOG.get(canonical)
    if entry is None:
        return ActionableError(
            detail or f"Unknown diagnostic error code: {code}",
            remediation_hint=(
                "Run `pvs-diagnose --category=all --verbose` to gather system context."
            ),
            documentation_link="docs/troubleshooting/index.md",
            error_code=code,
            original_exception=original_exception,
        )
    msg = entry.message_template if not detail else f"{entry.message_template} ({detail})"
    return ActionableError(
        msg,
        remediation_hint=entry.remediation_hint,
        documentation_link=entry.documentation_link,
        error_code=entry.code,
        original_exception=original_exception,
    )


def lookup_error_guidance(error_text: str) -> list[ErrorCatalogEntry]:
    """Match free-form error text against the 55-entry actionable error catalog."""
    lowered = error_text.strip().lower()
    if not lowered:
        return []
    scored: list[tuple[int, str, ErrorCatalogEntry]] = []
    for entry in ACTIONABLE_ERROR_CATALOG.values():
        hits = sum(1 for kw in entry.keywords if kw in lowered)
        if entry.code.lower() in lowered:
            hits += 5
        if hits > 0:
            scored.append((hits, entry.code, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


def list_error_catalog() -> list[ErrorCatalogEntry]:
    """Return all registered actionable error catalog entries sorted by code."""
    return [ACTIONABLE_ERROR_CATALOG[code] for code in sorted(ACTIONABLE_ERROR_CATALOG)]


__all__ = [
    "ACTIONABLE_ERROR_CATALOG",
    "ActionableError",
    "ErrorCatalogEntry",
    "build_actionable_error",
    "list_error_catalog",
    "lookup_error_guidance",
    "resolve_canonical_error_code",
]
