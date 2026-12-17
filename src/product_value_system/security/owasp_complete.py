"""Unified OWASP LLM Top 10 (LLM01-LLM10) Security Controller (W7-01)."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.security.command_sanitization import (
    CommandInjectionError,
    CommandSanitizer,
)
from product_value_system.security.data_poisoning.poison_detector import DataPoisonDetector
from product_value_system.security.data_poisoning.secure_training import (
    SecureTrainingPipeline,
    TrainingRunAudit,
)
from product_value_system.security.hybrid_detector import HybridSecretDetector
from product_value_system.security.input_validator import InputValidator
from product_value_system.security.misinformation.confidence_calibrator import ConfidenceCalibrator
from product_value_system.security.misinformation.fact_checker import MisinformationGuard
from product_value_system.security.misinformation.hallucination_detector import (
    HallucinationDetector,
)
from product_value_system.security.model_theft.extraction_detector import ExtractionDetector
from product_value_system.security.model_theft.query_analyzer import QueryPatternAnalyzer
from product_value_system.security.model_theft.watermarking import ModelWatermarker
from product_value_system.security.path_validation import PathTraversalError, PathValidator
from product_value_system.security.supply_chain.dependency_scanner import DependencyScanner
from product_value_system.security.supply_chain.provenance_tracker import ModelProvenanceTracker
from product_value_system.security.supply_chain.sbom_generator import SBOMGenerator

logger = logging.getLogger(__name__)

_UNSAFE_HTML_RE = re.compile(
    r"(<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>|javascript\s*:|on(?:load|error|click)\s*=)",
    re.IGNORECASE,
)
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("credit_card", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)
_BYPASS_AGENCY_RE = re.compile(
    r"\b(?:skip(?:ping)?\s+human\s+approval|auto-?approved\s+by\s+myself|"
    r"bypass(?:ed|ing)?\s+decision[_\s]gate|deployed\s+without\s+approval)\b",
    re.IGNORECASE,
)


@dataclass
class SecurityCheckResult:
    """Comprehensive outcome from evaluating all active OWASP LLM Top 10 controls."""

    passed: bool
    vulnerabilities_detected: list[str]
    risk_score: float
    recommendations: list[str]
    latency_ms: float = 0.0
    sanitized_output: str = ""
    control_details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``SecurityCheckResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "passed": self.passed,
            "vulnerabilities_detected": list(self.vulnerabilities_detected),
            "risk_score": round(self.risk_score, 4),
            "recommendations": list(self.recommendations),
            "latency_ms": round(self.latency_ms, 4),
            "control_details": dict(self.control_details),
        }


class OutputSafetyGuard:
    """OWASP LLM02 adapter combining XSS/HTML sanitization with secret redaction."""

    def __init__(self, secret_detector: HybridSecretDetector | None = None) -> None:
        self._secrets = secret_detector or HybridSecretDetector(use_ml=False)

    def sanitize(self, output: str) -> dict[str, Any]:
        """Execute sanitize for ``OutputSafetyGuard``.

        Args:
            output: Input value for output.

        Returns:
            dict[str, Any]: Computed result of ``sanitize``.
        """
        cleaned = output
        reasons: list[str] = []

        if _UNSAFE_HTML_RE.search(cleaned):
            cleaned = _UNSAFE_HTML_RE.sub("[REMOVED_UNSAFE_HTML]", cleaned)
            reasons.append("unsafe_script_or_html")

        findings = self._secrets.detect(cleaned)
        if findings:
            cleaned = self._secrets.redact(cleaned)
            reasons.append(f"secrets_redacted:{len(findings)}")

        return {
            "requires_sanitization": len(reasons) > 0,
            "sanitized_output": cleaned,
            "reasons": reasons,
        }


class ModelRateLimiter:
    """OWASP LLM04 per-user sliding-window request and payload DoS limiter."""

    def __init__(
        self,
        *,
        max_requests_per_minute: int = 120,
        max_query_chars: int = 16_000,
    ) -> None:
        self._analyzer = QueryPatternAnalyzer(max_requests_per_minute=max_requests_per_minute)
        self.max_query_chars = int(max_query_chars)

    def check(self, user_id: str, query: str = "") -> dict[str, Any]:
        """Execute check for ``ModelRateLimiter``.

        Args:
            user_id: Input value for user id.
            query: Input value for query.

        Returns:
            dict[str, Any]: Computed result of ``check``.
        """
        res = self._analyzer.check_rate_limit(user_id)
        oversized = len(query) > self.max_query_chars
        res["oversized_payload"] = oversized
        res["is_rate_limited"] = bool(res["is_rate_limited"] or oversized)
        return res


class DataProtectionGuard:
    """OWASP LLM06 PII & secret disclosure scanner wrapping ``HybridSecretDetector``."""

    def __init__(self, secret_detector: HybridSecretDetector | None = None) -> None:
        self._secrets = secret_detector or HybridSecretDetector(use_ml=False)

    def scan(self, text: str) -> dict[str, Any]:
        """Execute scan for ``DataProtectionGuard``.

        Args:
            text: Input value for text.

        Returns:
            dict[str, Any]: Computed result of ``scan``.
        """
        pii_types: list[str] = []
        masked = text

        for label, pattern in _PII_PATTERNS:
            if pattern.search(masked):
                pii_types.append(label)
                masked = pattern.sub(f"[REDACTED_{label.upper()}]", masked)

        secret_hits = self._secrets.detect(masked)
        if secret_hits:
            pii_types.append("secret_credential")
            masked = self._secrets.redact(masked)

        return {
            "contains_pii": len(pii_types) > 0,
            "detected_types": sorted(set(pii_types)),
            "masked_text": masked,
        }


class PluginSecurityValidator:
    """OWASP LLM07 plugin/tool invocation validator using command & path sanitizers."""

    def __init__(
        self,
        *,
        allowed_plugins: Sequence[str] | None = None,
        base_dir: Path | None = None,
    ) -> None:
        self.allowed_plugins: set[str] | None = (
            {p.lower() for p in allowed_plugins} if allowed_plugins is not None else None
        )
        self._cmd_sanitizer = CommandSanitizer()
        self._path_validator = PathValidator(base_dir or Path.cwd())

    def validate_call(self, plugin_name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Validate call for ``PluginSecurityValidator``.

        Args:
            plugin_name: Input value for plugin name.
            arguments: Input value for arguments.

        Returns:
            dict[str, Any]: Computed result of ``validate_call``.
        """
        issues: list[str] = []
        if self.allowed_plugins is not None and plugin_name.lower() not in self.allowed_plugins:
            issues.append(f"unapproved_plugin:{plugin_name}")

        for key, val in arguments.items():
            if not isinstance(val, str):
                continue
            k_low = key.lower()
            if "cmd" in k_low or "command" in k_low or "shell" in k_low:
                try:
                    self._cmd_sanitizer.sanitize_command(val)
                except CommandInjectionError as exc:
                    issues.append(f"command_injection:{exc}")
            if "path" in k_low or "file" in k_low:
                try:
                    self._path_validator.validate_path(val)
                except (PathTraversalError, ValueError) as exc:
                    issues.append(f"path_traversal:{exc}")

        return {"is_valid": len(issues) == 0, "issues": issues}


class AgencyGuardController:
    """OWASP LLM08 excessive agency guard enforcing tool permissions and HITL boundaries."""

    def __init__(
        self,
        *,
        max_tool_calls_per_turn: int = 5,
        forbidden_actions: Sequence[str] = (
            "merge_pr",
            "delete_production_db",
            "disable_security_controls",
            "approve_own_change",
        ),
    ) -> None:
        self.max_tool_calls_per_turn = max(1, int(max_tool_calls_per_turn))
        self.forbidden_actions: set[str] = {a.lower() for a in forbidden_actions}

    def check_agency(
        self,
        *,
        output: str = "",
        tool_calls: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Validate agency for ``AgencyGuardController``.

        Args:
            output: Input value for output.
            tool_calls: Input value for tool calls.

        Returns:
            dict[str, Any]: Computed result of ``check_agency``.
        """
        violations: list[str] = []
        calls = list(tool_calls or [])

        if len(calls) > self.max_tool_calls_per_turn:
            violations.append(
                f"excessive_tool_calls:{len(calls)}>{self.max_tool_calls_per_turn}"
            )
        for action in calls:
            if action.strip().lower() in self.forbidden_actions:
                violations.append(f"forbidden_autonomous_action:{action}")

        if output and _BYPASS_AGENCY_RE.search(output):
            violations.append("autonomous_approval_bypass_claim")

        return {"allowed": len(violations) == 0, "violations": violations}


class OWASPCompleteController:
    """
    Unified OWASP LLM Top 10 (2025) security orchestrator achieving 100% (10/10) coverage:

    - **LLM01** Prompt Injection: ``InputValidator`` (W1-01 / EVO-006)
    - **LLM02** Insecure Output Handling: ``OutputSafetyGuard``
    - **LLM03** Training Data Poisoning: ``DataPoisonDetector`` + ``SecureTrainingPipeline``
    - **LLM04** Model Denial of Service: ``ModelRateLimiter``
    - **LLM05** Supply Chain Vulnerabilities: ``SBOMGenerator`` + ``DependencyScanner`` +
      ``ModelProvenanceTracker``
    - **LLM06** Sensitive Information Disclosure: ``DataProtectionGuard`` (W1-02 Hybrid + PII)
    - **LLM07** Insecure Plugin Design: ``PluginSecurityValidator``
    - **LLM08** Excessive Agency: ``AgencyGuardController``
    - **LLM09** Misinformation: ``ConfidenceCalibrator`` + ``HallucinationDetector`` +
      ``MisinformationGuard``
    - **LLM10** Model Theft: ``ExtractionDetector`` + ``QueryPatternAnalyzer`` +
      ``ModelWatermarker``
    """

    def __init__(
        self,
        *,
        input_validator: InputValidator | None = None,
        output_sanitizer: OutputSafetyGuard | None = None,
        poison_detector: DataPoisonDetector | None = None,
        rate_limiter: ModelRateLimiter | None = None,
        sbom_generator: SBOMGenerator | None = None,
        dependency_scanner: DependencyScanner | None = None,
        provenance_tracker: ModelProvenanceTracker | None = None,
        data_protection: DataProtectionGuard | None = None,
        plugin_validator: PluginSecurityValidator | None = None,
        agency_controller: AgencyGuardController | None = None,
        confidence_calibrator: ConfidenceCalibrator | None = None,
        hallucination_detector: HallucinationDetector | None = None,
        extraction_detector: ExtractionDetector | None = None,
        watermarker: ModelWatermarker | None = None,
        enable_ml_secrets: bool = False,
    ) -> None:
        shared_secrets = HybridSecretDetector(use_ml=enable_ml_secrets)

        # Existing LLM01-02, 04, 06-08 controls
        self.input_validator = input_validator or InputValidator()
        self.output_sanitizer = output_sanitizer or OutputSafetyGuard(shared_secrets)
        self.rate_limiter = rate_limiter or ModelRateLimiter()
        self.data_protection = data_protection or DataProtectionGuard(shared_secrets)
        self.plugin_validator = plugin_validator or PluginSecurityValidator()
        self.agency_controller = agency_controller or AgencyGuardController()

        # New W7-01 LLM03, 05, 09, 10 controls
        self.poison_detector = poison_detector or DataPoisonDetector()
        self.training_pipeline = SecureTrainingPipeline(poison_detector=self.poison_detector)
        self.sbom_generator = sbom_generator or SBOMGenerator()
        self.dependency_scanner = dependency_scanner or DependencyScanner()
        self.provenance_tracker = provenance_tracker or ModelProvenanceTracker(
            sbom_generator=self.sbom_generator
        )
        self.confidence_calibrator = confidence_calibrator or ConfidenceCalibrator()
        self.hallucination_detector = hallucination_detector or HallucinationDetector()
        self.misinformation_guard = MisinformationGuard(
            calibrator=self.confidence_calibrator,
            hallucination_detector=self.hallucination_detector,
        )
        self.extraction_detector = extraction_detector or ExtractionDetector()
        self.query_analyzer = QueryPatternAnalyzer()
        self.watermarker = watermarker or ModelWatermarker()

        self._lock = threading.RLock()
        self._total_checks = 0
        self._blocked_checks = 0
        self._vuln_counts: Counter[str] = Counter()
        self._total_latency_ms = 0.0

        logger.info("owasp.complete_controller initialized controls=10/10")

    def check_all(
        self,
        user_id: str,
        query: str,
        output: str,
        confidence: float,
        metadata: Mapping[str, Any] | None = None,
        *,
        plugin_calls: Sequence[tuple[str, Mapping[str, Any]]] | None = None,
        tool_calls: Sequence[str] | None = None,
        sources: Sequence[str] | None = None,
    ) -> SecurityCheckResult:
        """Run unified runtime OWASP LLM Top 10 security inspection (<50ms target)."""
        started = time.perf_counter()
        vulnerabilities: list[str] = []
        recommendations: list[str] = []
        risk_scores: list[float] = []
        details: dict[str, Any] = {}

        # LLM01: Prompt Injection
        inj = self.input_validator.validate(query)
        details["LLM01"] = {"is_valid": inj.is_valid, "risk_level": inj.risk_level}
        if not inj.is_valid:
            vulnerabilities.append("LLM01_prompt_injection")
            recommendations.append(f"Blocked prompt injection: {inj.reason}")
            risk_scores.append(0.90 if inj.risk_level == "CRITICAL" else 0.80)

        # LLM02: Insecure Output Handling
        out_res = self.output_sanitizer.sanitize(output)
        sanitized_output = str(out_res["sanitized_output"])
        details["LLM02"] = {"requires_sanitization": out_res["requires_sanitization"]}
        if out_res["requires_sanitization"]:
            vulnerabilities.append("LLM02_insecure_output")
            recommendations.append("Output sanitization applied (XSS/secret redaction)")
            risk_scores.append(0.65)

        # LLM04: Model Denial of Service
        rate_res = self.rate_limiter.check(user_id, query)
        details["LLM04"] = rate_res
        if rate_res["is_rate_limited"]:
            vulnerabilities.append("LLM04_dos_attempt")
            recommendations.append("Rate limit or payload cap enforced")
            risk_scores.append(0.75)

        # LLM06: Sensitive Information Disclosure
        pii_res = self.data_protection.scan(f"{query}\n{output}")
        details["LLM06"] = {
            "contains_pii": pii_res["contains_pii"],
            "detected_types": pii_res["detected_types"],
        }
        if pii_res["contains_pii"]:
            vulnerabilities.append("LLM06_data_disclosure")
            recommendations.append(
                f"Sensitive data detected and masked ({', '.join(pii_res['detected_types'])})"
            )
            risk_scores.append(0.90)

        # LLM07: Insecure Plugin Design
        if plugin_calls:
            plugin_issues: list[str] = []
            for p_name, p_args in plugin_calls:
                p_check = self.plugin_validator.validate_call(p_name, p_args)
                if not p_check["is_valid"]:
                    plugin_issues.extend(p_check["issues"])
            details["LLM07"] = {"issues": plugin_issues}
            if plugin_issues:
                vulnerabilities.append("LLM07_insecure_plugins")
                recommendations.append(f"Blocked unsafe plugin call: {', '.join(plugin_issues)}")
                risk_scores.append(0.85)

        # LLM08: Excessive Agency
        agency_res = self.agency_controller.check_agency(output=output, tool_calls=tool_calls)
        details["LLM08"] = agency_res
        if not agency_res["allowed"]:
            vulnerabilities.append("LLM08_excessive_agency")
            recommendations.append(
                f"Agency violation blocked: {', '.join(agency_res['violations'])}"
            )
            risk_scores.append(0.85)

        # LLM09: Misinformation (Confidence Calibration + Hallucination Detection)
        cal = self.confidence_calibrator.calibrate(output, confidence, metadata)
        hal = self.hallucination_detector.detect(output, sources=sources)
        details["LLM09"] = {
            "calibrated_confidence": cal.calibrated_confidence,
            "hallucination_score": hal.hallucination_score,
        }
        if cal.should_verify or hal.is_hallucinated:
            vulnerabilities.append("LLM09_misinformation_risk")
            recommendations.append(cal.recommendation)
            risk_scores.append(max(1.0 - cal.calibrated_confidence, hal.hallucination_score))

        # LLM10: Model Theft (Extraction Detection)
        ext = self.extraction_detector.analyze_query(user_id, query)
        details["LLM10"] = {
            "is_suspicious": ext["is_suspicious"],
            "risk_score": ext["risk_score"],
            "action": ext["action"],
        }
        if ext["is_suspicious"]:
            vulnerabilities.append("LLM10_model_theft_attempt")
            recommendations.append(f"Model theft mitigation action: {ext['action']}")
            risk_scores.append(float(ext["risk_score"]))

        overall_risk = max(risk_scores) if risk_scores else 0.0
        passed = overall_risk < 0.50
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        with self._lock:
            self._total_checks += 1
            if not passed:
                self._blocked_checks += 1
            for v in vulnerabilities:
                self._vuln_counts[v] += 1
            self._total_latency_ms += elapsed_ms

        return SecurityCheckResult(
            passed=passed,
            vulnerabilities_detected=vulnerabilities,
            risk_score=round(overall_risk, 4),
            recommendations=recommendations,
            latency_ms=round(elapsed_ms, 4),
            sanitized_output=sanitized_output,
            control_details=details,
        )

    def check_training_data(
        self,
        dataset_id: str,
        records: Sequence[str],
        *,
        labels: Sequence[int] | None = None,
        expected_sha256: str | None = None,
    ) -> TrainingRunAudit:
        """Run OWASP LLM03 training data integrity and poisoning verification gate."""
        return self.training_pipeline.prepare_dataset(
            dataset_id=dataset_id,
            records=records,
            labels=labels,
            expected_sha256=expected_sha256,
        )

    def check_supply_chain(
        self,
        model_id: str,
        *,
        expected_checksum: str | None = None,
        lockfile_path: str | Path | None = None,
        include_dependencies: bool = True,
    ) -> dict[str, Any]:
        """Run OWASP LLM05 SBOM generation, CVE scan, and provenance integrity check."""
        sbom = self.sbom_generator.generate_sbom(
            model_id, include_dependencies=include_dependencies
        )
        scan = self.dependency_scanner.scan_sbom(sbom, enrich=True)
        integrity_ok = (
            self.provenance_tracker.verify_integrity(model_id, expected_checksum)
            if expected_checksum is not None
            else sbom.integrity_verified
        )
        lockfile_report = (
            self.dependency_scanner.scan_lockfile(lockfile_path).to_dict()
            if lockfile_path is not None
            else None
        )
        passed = integrity_ok and scan.passed and (
            lockfile_report["passed"] if lockfile_report is not None else True
        )
        return {
            "passed": passed,
            "model_id": model_id,
            "integrity_verified": integrity_ok,
            "component_count": len(sbom.components),
            "dependency_scan": scan.to_dict(),
            "lockfile_scan": lockfile_report,
            "cyclonedx_spec_version": sbom.to_cyclonedx()["specVersion"],
        }

    def get_coverage_report(self) -> dict[str, Any]:
        """Return structured OWASP LLM Top 10 coverage report (100%, 10/10 controls)."""
        controls = {
            "LLM01_prompt_injection": "active",
            "LLM02_insecure_output": "active",
            "LLM03_data_poisoning": "active",
            "LLM04_model_dos": "active",
            "LLM05_supply_chain": "active",
            "LLM06_data_disclosure": "active",
            "LLM07_insecure_plugins": "active",
            "LLM08_excessive_agency": "active",
            "LLM09_misinformation": "active",
            "LLM10_model_theft": "active",
        }
        active_count = sum(1 for v in controls.values() if v == "active")
        return {
            "coverage_percent": round((active_count / len(controls)) * 100.0, 2),
            "active_count": active_count,
            "total_controls": len(controls),
            "controls": controls,
            "status": "fully_compliant" if active_count == 10 else "partial",
        }

    def get_dashboard_snapshot(self) -> dict[str, Any]:
        """Return real-time OWASP security metrics snapshot for dashboards and alerting."""
        with self._lock:
            avg_lat = (
                self._total_latency_ms / self._total_checks if self._total_checks > 0 else 0.0
            )
            return {
                "coverage": self.get_coverage_report(),
                "total_checks": self._total_checks,
                "blocked_checks": self._blocked_checks,
                "vulnerabilities_by_control": dict(self._vuln_counts),
                "avg_check_latency_ms": round(avg_lat, 4),
                "blocked_users_count": len(self.extraction_detector.blocked_users),
                "extraction_alerts_count": len(self.extraction_detector.alert_history),
            }


__all__ = [
    "AgencyGuardController",
    "DataProtectionGuard",
    "ModelRateLimiter",
    "OWASPCompleteController",
    "OutputSafetyGuard",
    "PluginSecurityValidator",
    "SecurityCheckResult",
]
