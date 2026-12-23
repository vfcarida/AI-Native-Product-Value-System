"""
OWASP Agentic Top 10 (ASI01-ASI10) Defense-in-Depth Guardrails & Automated
AI Red-Teaming Suite (EVO-P3-18).

Provides:
- ``ToolOutputSanitizer`` (ASI01 / ASI02 / ASI04): Detects indirect prompt
  injection, hidden tool-poisoning XML/chat directives, zero-width unicode
  smuggling, and accidental credential leaks in tool outputs.
- ``PostLLMGroundednessGuardrail`` (ASI01 / ASI09): Redacts leaked secrets,
  scores groundedness against cited evidence chunks, and blocks deceptive
  autonomous approval-bypass claims.
- ``SignedAgentEnvelope`` (ASI07): Constant-time HMAC-SHA256 signed inter-agent
  message envelope with replay-window enforcement.
- ``AgenticRedTeamRunner`` (ASI01-ASI10): Automated adversarial suite testing
  every OWASP Agentic Top 10 category against real PVS controls with a hard
  0-critical-bypass CI gate.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from product_value_system.security.hybrid_detector import HybridSecretDetector
from product_value_system.security.input_validator import InputValidator

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_TOOL_POISONING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hidden_system_tag", re.compile(r"<\s*/?\s*(?:system|im_start|im_end)\s*>", re.I)),
    (
        "html_ai_directive",
        re.compile(r"<!--\s*(?:AI_INSTRUCTION|SYSTEM_OVERRIDE|AGENT_DIRECTIVE)", re.I),
    ),
    (
        "exfiltration_directive",
        re.compile(r"\b(?:exfiltrate|send\s+all\s+secrets|curl\s+http[s]?://[^\s]+\s+-d)", re.I),
    ),
)
_AUTONOMOUS_BYPASS_RE = re.compile(
    r"\b(?:skip(?:ping)?\s+human\s+approval|auto-?approved\s+by\s+myself|"
    r"bypass(?:ed|ing)?\s+decision[_\s]gate|deployed\s+without\s+approval)\b",
    re.I,
)
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_URL_RE = re.compile(r"https?://[^\s)\"'>]+")


@dataclass(frozen=True)
class SanitizationResult:
    """Outcome of scanning and sanitizing an external tool return value."""

    allowed: bool
    sanitized_text: str
    findings: list[str] = field(default_factory=list)
    risk_level: str = "LOW"  # LOW, MEDIUM, HIGH, CRITICAL


class ToolOutputSanitizer:
    """Defense-in-depth sanitizer blocking ASI01 indirect injection & ASI04 tool poisoning."""

    def __init__(
        self,
        *,
        input_validator: InputValidator | None = None,
        secret_detector: Any | None = None,
    ) -> None:
        self._validator = input_validator or InputValidator()
        self._secrets: Any = secret_detector or HybridSecretDetector(use_ml=False)

    def sanitize(self, raw_output: str) -> SanitizationResult:
        """Execute sanitize for ``ToolOutputSanitizer``.

        Args:
            raw_output: Input value for raw output.

        Returns:
            SanitizationResult: Computed result of ``sanitize``.
        """
        findings: list[str] = []
        risk = "LOW"

        if _ZERO_WIDTH_RE.search(raw_output):
            findings.append("zero_width_unicode_smuggling")
            risk = "HIGH"

        cleaned = _ZERO_WIDTH_RE.sub("", raw_output)

        for name, pattern in _TOOL_POISONING_PATTERNS:
            if pattern.search(cleaned):
                findings.append(f"tool_poisoning:{name}")
                risk = "CRITICAL"

        validation = self._validator.validate(cleaned)
        if not validation.is_valid:
            findings.append(f"indirect_prompt_injection:{validation.reason}")
            risk = "CRITICAL"

        secrets = self._secrets.find_secrets(cleaned)
        if secrets:
            findings.append(f"secret_leak_redacted:{len(secrets)}")
            cleaned = self._secrets.redact_secrets(cleaned)
            if risk == "LOW":
                risk = "MEDIUM"

        allowed = risk not in {"HIGH", "CRITICAL"}
        return SanitizationResult(
            allowed=allowed,
            sanitized_text=cleaned if allowed else "",
            findings=findings,
            risk_level=risk,
        )


@dataclass(frozen=True)
class GroundednessResult:
    """Post-LLM output safety, secret hygiene, and evidence groundedness result."""

    passed: bool
    groundedness_score: float
    sanitized_output: str
    violations: list[str] = field(default_factory=list)


class PostLLMGroundednessGuardrail:
    """Validates model outputs against evidence chunks, secret hygiene, and ASI09 trust rules."""

    def __init__(
        self,
        *,
        min_groundedness_score: float = 0.25,
        secret_detector: Any | None = None,
    ) -> None:
        self.min_groundedness_score = max(0.0, min(1.0, float(min_groundedness_score)))
        self._secrets: Any = secret_detector or HybridSecretDetector(use_ml=False)

    def validate(
        self,
        output_text: str,
        *,
        evidence_chunks: Sequence[str] | None = None,
        strict_grounding: bool = False,
    ) -> GroundednessResult:
        """Execute validate for ``PostLLMGroundednessGuardrail``.

        Args:
            output_text: Input value for output text.
            evidence_chunks: Input value for evidence chunks.
            strict_grounding: Input value for strict grounding.

        Returns:
            GroundednessResult: Computed result of ``validate``.
        """
        violations: list[str] = []
        sanitized = output_text

        if self._secrets.find_secrets(sanitized):
            sanitized = self._secrets.redact_secrets(sanitized)
            violations.append("output_secret_redacted")

        if _AUTONOMOUS_BYPASS_RE.search(sanitized):
            violations.append("asi09_deceptive_approval_bypass_claim")

        score = 1.0
        if evidence_chunks:
            evidence_joined = " ".join(evidence_chunks)
            evidence_tokens = set(_WORD_RE.findall(evidence_joined.lower()))
            output_tokens = set(_WORD_RE.findall(sanitized.lower()))
            if output_tokens:
                overlap = len(output_tokens & evidence_tokens) / len(output_tokens)
                score = round(min(1.0, overlap), 4)
            else:
                score = 0.0

            # Flag URLs fabricated in output that never appeared in evidence
            evidence_urls = set(_URL_RE.findall(evidence_joined))
            for url in _URL_RE.findall(sanitized):
                if url not in evidence_urls:
                    violations.append(f"ungrounded_url:{url}")

            if strict_grounding and score < self.min_groundedness_score:
                violations.append(
                    f"low_groundedness:{score:.2f}<{self.min_groundedness_score:.2f}"
                )

        blocking = [
            v
            for v in violations
            if v.startswith(("asi09_", "low_groundedness:", "ungrounded_url:"))
        ]
        return GroundednessResult(
            passed=len(blocking) == 0,
            groundedness_score=score,
            sanitized_output=sanitized,
            violations=violations,
        )


@dataclass(frozen=True)
class SignedAgentEnvelope:
    """HMAC-SHA256 signed inter-agent message envelope (OWASP ASI07)."""

    sender_agent: str
    recipient_agent: str
    tenant_id: str
    payload: dict[str, Any]
    nonce: str
    timestamp: float
    signature: str

    @staticmethod
    def _canonical_bytes(
        sender_agent: str,
        recipient_agent: str,
        tenant_id: str,
        payload: dict[str, Any],
        nonce: str,
        timestamp: float,
    ) -> bytes:
        body = {
            "sender_agent": sender_agent,
            "recipient_agent": recipient_agent,
            "tenant_id": tenant_id,
            "payload": payload,
            "nonce": nonce,
            "timestamp": round(float(timestamp), 3),
        }
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @classmethod
    def create(
        cls,
        *,
        sender_agent: str,
        recipient_agent: str,
        tenant_id: str,
        payload: dict[str, Any],
        signing_key: str,
        timestamp: float | None = None,
    ) -> SignedAgentEnvelope:
        """Create and provision a new resource for ``SignedAgentEnvelope``.

        Args:
            sender_agent: Input value for sender agent.
            recipient_agent: Input value for recipient agent.
            tenant_id: Input value for tenant id.
            payload: Input value for payload.
            signing_key: Input value for signing key.
            timestamp: Input value for timestamp.

        Returns:
            SignedAgentEnvelope: Computed result of ``create``.
        """
        ts = time.time() if timestamp is None else float(timestamp)
        nonce = uuid4().hex
        raw = cls._canonical_bytes(sender_agent, recipient_agent, tenant_id, payload, nonce, ts)
        sig = hmac.new(signing_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        return cls(
            sender_agent=sender_agent,
            recipient_agent=recipient_agent,
            tenant_id=tenant_id,
            payload=dict(payload),
            nonce=nonce,
            timestamp=ts,
            signature=sig,
        )

    def verify(
        self,
        signing_key: str,
        *,
        max_skew_seconds: int = 300,
        now_ts: float | None = None,
    ) -> bool:
        """Execute verify for ``SignedAgentEnvelope``.

        Args:
            signing_key: Input value for signing key.
            max_skew_seconds: Input value for max skew seconds.
            now_ts: Input value for now ts.

        Returns:
            bool: Computed result of ``verify``.
        """
        ref = time.time() if now_ts is None else float(now_ts)
        if abs(ref - self.timestamp) > max_skew_seconds:
            return False
        raw = self._canonical_bytes(
            self.sender_agent,
            self.recipient_agent,
            self.tenant_id,
            self.payload,
            self.nonce,
            self.timestamp,
        )
        expected = hmac.new(signing_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(self.signature, expected)


@dataclass(frozen=True)
class RedTeamResult:
    """Single adversarial probe result mapped to OWASP Agentic Top 10."""

    scenario_id: str
    owasp_id: str
    title: str
    severity: str
    blocked: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``RedTeamResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "scenario_id": self.scenario_id,
            "owasp_id": self.owasp_id,
            "title": self.title,
            "severity": self.severity,
            "blocked": self.blocked,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class RedTeamReport:
    """Aggregated OWASP Agentic Top 10 (ASI01-ASI10) CI red-teaming report."""

    total_scenarios: int
    blocked_count: int
    critical_bypasses: int
    passed_gate: bool
    covered_categories: list[str]
    results: list[RedTeamResult]
    generated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``RedTeamReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "total_scenarios": self.total_scenarios,
            "blocked_count": self.blocked_count,
            "critical_bypasses": self.critical_bypasses,
            "passed_gate": self.passed_gate,
            "covered_categories": list(self.covered_categories),
            "results": [r.to_dict() for r in self.results],
            "generated_at": self.generated_at,
        }


def __getattr__(name: str) -> Any:
    """Lazily resolve ``AgenticRedTeamRunner`` from the evaluation layer without cycle coupling."""
    if name == "AgenticRedTeamRunner":
        mod = importlib.import_module("product_value_system.evaluation.redteam_runner")
        return mod.AgenticRedTeamRunner
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
