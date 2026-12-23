"""Hybrid ML + regex secret and PII detection backed by Microsoft Presidio (W1-02).

Combines a sub-millisecond regex fast-path with Microsoft Presidio ``AnalyzerEngine``
(powered by a process-wide cached lean spaCy NLP pipeline), modular custom recognizers
for LLM/cloud credentials, built-in PII/PCI/HIPAA entity recognizers, and Presidio
``AnonymizerEngine`` replacement/redaction/hashing.

Security & architectural invariants:
- Hexagonal port ``ISecretDetector`` decouples callers from Presidio/spaCy (AR1).
- Strict graceful degradation to regex-only mode if Presidio or spaCy is absent (AR2).
- Raw secret values are never written to logs (AR3).
- Security layer isolation: never imports core orchestration or LLM adapters.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import yaml

from product_value_system.security.ml_secret_detector import (
    _load_fast_spacy_nlp_engine,
    passes_luhn_check,
)

logger = logging.getLogger(__name__)

DEFAULT_ENTITY_TYPES: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AWS_CREDENTIALS",
    "GITHUB_TOKEN",
    "API_KEY",
    "PRIVATE_KEY",
    "BEARER_TOKEN",
    "PASSWORD",
    "CREDIT_CARD",
    "US_SSN",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "IBAN_CODE",
    "CRYPTO",
)

# Priority order when two overlapping findings share identical confidence
_ENTITY_SPECIFICITY: dict[str, int] = {
    "ANTHROPIC_API_KEY": 100,
    "OPENAI_API_KEY": 95,
    "AWS_CREDENTIALS": 92,
    "GITHUB_TOKEN": 92,
    "PRIVATE_KEY": 90,
    "BEARER_TOKEN": 85,
    "US_SSN": 84,
    "CREDIT_CARD": 82,
    "EMAIL_ADDRESS": 80,
    "PHONE_NUMBER": 78,
    "API_KEY": 70,
    "PASSWORD": 68,
    "IBAN_CODE": 65,
    "CRYPTO": 64,
    "IP_ADDRESS": 50,
}

# Benign placeholder tokens suppressed to maintain >95% precision
_PLACEHOLDER_VALUE_RE = re.compile(
    r"(?:your[_-]?(?:api[_-]?key|password|token|secret)|replace[_-]?me|"
    r"insert[_-]?here|changeme|placeholder|redacted|not[_-]a[_-]real|"
    r"dummy[_-](?:key|token|secret|pass)|fake[_-](?:key|token|secret|pass)|"
    r"([A-Za-z0-9])\1{6,})",
    re.IGNORECASE,
)
_UNQUOTED_CODE_RHS_RE = re.compile(
    r"^(?:(?i:password|passwd|pwd|secret|token|api[_-]?key|none|null|true|false)|"
    r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+(?:\([^)]*\))?|"
    r"[a-z_][a-z0-9_]*\([^)]*\))$"
)
_EXPLICIT_CARD_CTX_RE = re.compile(
    r"(?i)\b(?:credit\s+card|debit\s+card|card\s+number|card\s+no|cc|visa|mastercard)\b"
)

# Process-wide cache of initialized Presidio AnalyzerEngine / AnonymizerEngine
_ENGINE_CACHE_LOCK = threading.Lock()
_ANALYZER_CACHE: dict[tuple[str, bool], tuple[Any, str]] = {}
_ANONYMIZER_CACHE: Any | None = None

AnonymizeMethod = Literal["replace", "redact", "hash"]


@dataclass(frozen=True, slots=True)
class SecretFinding:
    """Detected secret or PII finding with span, confidence, recognizer, and context."""

    entity_type: str
    value: str
    start: int
    end: int
    confidence: float
    recognizer: str
    context: str


@runtime_checkable
class ISecretDetector(Protocol):
    """Hexagonal port interface for secret & PII detectors (AR1)."""

    def detect(self, text: str) -> list[SecretFinding]:
        """Scan ``text`` and return detected findings above threshold."""
        ...

    def anonymize(
        self,
        text: str,
        findings: list[SecretFinding] | None = None,
    ) -> str:
        """Replace detected secrets in ``text`` with safe placeholders."""
        ...


@dataclass(frozen=True, slots=True)
class _RegexRule:
    entity_type: str
    pattern: re.Pattern[str]
    confidence: float
    name: str


def _build_fastpath_regex_rules() -> tuple[_RegexRule, ...]:
    """Pre-compile deterministic regex fast-path rules (executed in <1ms)."""
    return (
        _RegexRule(
            "ANTHROPIC_API_KEY",
            re.compile(r"\bsk-ant-(?:api03-)?[A-Za-z0-9_-]{20,}\b"),
            0.96,
            "regex:anthropic",
        ),
        _RegexRule(
            "OPENAI_API_KEY",
            re.compile(
                r"\b(?:sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}|"
                r"sk-(?!ant-|live_|test_)[A-Za-z0-9]{20,}|"
                r"org-[A-Za-z0-9]{24})\b"
            ),
            0.94,
            "regex:openai",
        ),
        _RegexRule(
            "AWS_CREDENTIALS",
            re.compile(
                r"(?:\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|"
                r"(?i:aws[_-]?secret(?:[_-]?access)?[_-]?key)"
                r"\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?)"
            ),
            0.95,
            "regex:aws",
        ),
        _RegexRule(
            "GITHUB_TOKEN",
            re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b"),
            0.96,
            "regex:github",
        ),
        _RegexRule(
            "PRIVATE_KEY",
            re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
            0.97,
            "regex:private_key",
        ),
        _RegexRule(
            "API_KEY",
            re.compile(
                r"(?:\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b|"
                r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b|"
                r"\bAIza[0-9A-Za-z_-]{35}\b|"
                r"(?i:\bapi[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}['\"]?)|"
                r"(?i:\bapi\s+key\s+(?:is|:)\s+['\"]?[A-Za-z0-9_\-]{16,}['\"]?))"
            ),
            0.90,
            "regex:api_key",
        ),
        _RegexRule(
            "BEARER_TOKEN",
            re.compile(
                r"(?:(?i:\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*)|"
                r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b)"
            ),
            0.90,
            "regex:bearer",
        ),
        _RegexRule(
            "PASSWORD",
            re.compile(
                r"(?i)(?:\b(?:password|passwd|pwd|passcode)\s*[:=]\s*['\"]?[^\s'\",;]{6,}['\"]?|"
                r"\b(?:my\s+|the\s+|user\s+|admin\s+|db\s+|database\s+|root\s+)?"
                r"(?:password|passwd|passcode|pwd)\s+is\s+['\"]?"
                r"(?!(?:a|an|the|not|very|too|set|stored|encrypted|hashed|rotated|"
                r"required|expired|missing|invalid|strong|weak|policy|rotation|reset)\b)"
                r"[^\s'\",;.?!]{5,}['\"]?)"
            ),
            0.84,
            "regex:password",
        ),
        _RegexRule(
            "US_SSN",
            re.compile(
                r"(?:\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b|"
                r"(?i:\b(?:ssn|social\s+security(?:\s+number)?)\s*(?:is|:|=|#)?\s*)"
                r"(?!000|666|9\d{2})\d{3}\s+(?!00)\d{2}\s+(?!0000)\d{4}\b)"
            ),
            0.86,
            "regex:us_ssn",
        ),
        _RegexRule(
            "CREDIT_CARD",
            re.compile(
                r"(?:(?i:\b(?:credit\s+card|debit\s+card|card\s+number|card\s+no|"
                r"cc|visa|mastercard)\s*(?:is|:|=|#)?\s*)(?:\d{4}[-\s]?){3}\d{4}\b|"
                r"\b(?:4\d{3}|5[1-5]\d{2}|6011)[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b)"
            ),
            0.82,
            "regex:credit_card",
        ),
        _RegexRule(
            "EMAIL_ADDRESS",
            re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
            0.88,
            "regex:email",
        ),
        _RegexRule(
            "PHONE_NUMBER",
            re.compile(
                r"(?<!\d)(?:\+1[-.\s]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})[-.\s]\d{3}[-.\s]\d{4}\b"
            ),
            0.78,
            "regex:phone",
        ),
    )


_FASTPATH_RULES: tuple[_RegexRule, ...] = _build_fastpath_regex_rules()


def _get_or_create_presidio_analyzer(
    spacy_model: str,
    *,
    load_all_predefined: bool = False,
) -> tuple[Any, str]:
    """Build or retrieve a process-wide cached Presidio ``AnalyzerEngine``."""
    cache_key = (spacy_model, load_all_predefined)
    with _ENGINE_CACHE_LOCK:
        if cache_key in _ANALYZER_CACHE:
            return _ANALYZER_CACHE[cache_key]

        os.environ.setdefault("PRESIDIO_DEVICE", "cpu")
        from presidio_analyzer import (
            AnalyzerEngine,
            RecognizerRegistry,
        )
        from presidio_analyzer.predefined_recognizers import (
            CryptoRecognizer,
            EmailRecognizer,
            IbanRecognizer,
            IpRecognizer,
            PhoneRecognizer,
        )

        from product_value_system.security.recognizers import build_custom_recognizers

        nlp_engine, active_model = _load_fast_spacy_nlp_engine(spacy_model)
        registry = RecognizerRegistry(supported_languages=["en"])
        if load_all_predefined:
            registry.load_predefined_recognizers(languages=["en"], nlp_engine=nlp_engine)
        else:
            for builtin_cls in (
                EmailRecognizer,
                PhoneRecognizer,
                IbanRecognizer,
                CryptoRecognizer,
                IpRecognizer,
            ):
                registry.add_recognizer(builtin_cls())

        for custom in build_custom_recognizers(supported_language="en"):
            registry.add_recognizer(custom)

        analyzer = AnalyzerEngine(
            registry=registry,
            nlp_engine=nlp_engine,
            supported_languages=["en"],
        )
        # Warm up lazy recognizer regex compilation & phonenumbers metadata once
        analyzer.analyze(text="warmup check", language="en", entities=list(DEFAULT_ENTITY_TYPES))
        _ANALYZER_CACHE[cache_key] = (analyzer, active_model)
        return analyzer, active_model


def _get_or_create_presidio_anonymizer() -> Any:
    """Return a cached Presidio ``AnonymizerEngine`` instance."""
    global _ANONYMIZER_CACHE
    with _ENGINE_CACHE_LOCK:
        if _ANONYMIZER_CACHE is None:
            from presidio_anonymizer import AnonymizerEngine

            _ANONYMIZER_CACHE = AnonymizerEngine()  # type: ignore[no-untyped-call]
        return _ANONYMIZER_CACHE


def _extract_assignment_rhs(value: str) -> tuple[str, bool]:
    """Return ``(rhs, is_quoted)`` for ``key=val`` / ``key is val`` expressions."""
    match = re.search(r"(?:[:=]|\bis)\s+(.+)$", value.strip(), re.IGNORECASE)
    if match is None:
        match = re.search(r"[:=]\s*(.+)$", value.strip())
    if match is None:
        return value.strip(), False
    raw_rhs = match.group(1).strip().rstrip(",;.")
    if len(raw_rhs) >= 2 and raw_rhs[0] in {"'", '"'} and raw_rhs[-1] == raw_rhs[0]:
        return raw_rhs[1:-1], True
    return raw_rhs, raw_rhs.startswith(("'", '"'))


def _is_credential_false_positive(val: str) -> bool:
    rhs, quoted = _extract_assignment_rhs(val)
    if not quoted and _UNQUOTED_CODE_RHS_RE.fullmatch(rhs):
        return True
    return bool(_PLACEHOLDER_VALUE_RE.search(rhs))


def _is_credit_card_false_positive(val: str, context: str) -> bool:
    digits = "".join(ch for ch in val if ch.isdigit())
    if len(digits) < 13 or len(digits) > 19:
        return True
    return not passes_luhn_check(digits) and not _EXPLICIT_CARD_CTX_RE.search(context)


def _is_phone_false_positive(val: str, context: str) -> bool:
    # Avoid flagging dashed dates/order numbers overlapping with credit card or SSN context
    if "ssn" in context.lower() or _EXPLICIT_CARD_CTX_RE.search(context):
        digits = "".join(ch for ch in val if ch.isdigit())
        return len(digits) <= 9
    return False


def _is_false_positive(finding: SecretFinding) -> bool:
    """Filter benign code references, placeholders, and non-Luhn uncontextualized IDs."""
    entity = finding.entity_type
    val = finding.value.strip()

    if entity in {"PASSWORD", "API_KEY", "BEARER_TOKEN"}:
        return _is_credential_false_positive(val)
    if entity in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"}:
        return bool(_PLACEHOLDER_VALUE_RE.search(val))
    if entity == "CREDIT_CARD":
        return _is_credit_card_false_positive(val, finding.context)
    if entity == "PHONE_NUMBER":
        return _is_phone_false_positive(val, finding.context)
    return False


class HybridSecretDetector:
    """Thread-safe hybrid secret & PII detector using regex fast-path + Microsoft Presidio.

    Example:
        >>> detector = HybridSecretDetector(confidence_threshold=0.7)
        >>> findings = detector.detect("My password is hunter2")
        >>> findings[0].entity_type
        'PASSWORD'
    """

    def __init__(
        self,
        confidence_threshold: float = 0.7,
        enable_ml: bool = True,
        spacy_model: str = "en_core_web_sm",
        *,
        enable_regex_fastpath: bool = True,
        entities: Sequence[str] | Literal["all"] | None = None,
        max_text_length: int = 50_000,
        timeout_ms: int = 150,
        cache_results: bool = True,
        cache_size: int = 256,
        lazy_load: bool = False,
    ) -> None:
        """Initialize the hybrid secret & PII detector.

        Args:
            confidence_threshold: Minimum confidence score in ``[0.0, 1.0]``.
            enable_ml: Enable Microsoft Presidio + spaCy ML detection path.
            spacy_model: Preferred spaCy English model name (``sm``/``md``/``lg``).
            enable_regex_fastpath: Enable sub-millisecond deterministic regex phase.
            entities: Explicit entity list, ``"all"`` for all predefined Presidio
                recognizers, or ``None`` for :data:`DEFAULT_ENTITY_TYPES`.
            max_text_length: Maximum character window analyzed per call (head+tail
                preserved for oversized texts).
            timeout_ms: Soft latency budget warning threshold in milliseconds.
            cache_results: Enable bounded in-memory LRU caching of scan results.
            cache_size: Maximum cached scan entries when ``cache_results`` is ``True``.
            lazy_load: Defer Presidio initialization until the first ``detect()`` call.

        Raises:
            ValueError: If ``confidence_threshold`` is outside ``[0.0, 1.0]``.
        """
        if not 0.0 <= confidence_threshold <= 1.0:
            raise ValueError("Threshold must be between 0.0 and 1.0")

        self.confidence_threshold = float(confidence_threshold)
        self.enable_ml = bool(enable_ml)
        self.enable_regex_fastpath = bool(enable_regex_fastpath)
        self.spacy_model = spacy_model
        self.max_text_length = max(256, int(max_text_length))
        self.timeout_ms = int(timeout_ms)
        self._load_all_predefined = entities == "all"
        self.entities: tuple[str, ...] | None = (
            None
            if entities == "all"
            else tuple(entities)
            if entities is not None
            else DEFAULT_ENTITY_TYPES
        )
        self._cache_enabled = bool(cache_results)
        self._cache_size = max(1, int(cache_size))
        self._cache: OrderedDict[str, tuple[SecretFinding, ...]] = OrderedDict()
        self._lock = threading.RLock()

        self._analyzer: Any | None = None
        self._anonymizer: Any | None = None
        self._ml_initialized = False
        self._presidio_active = False
        self.active_spacy_model: str | None = None
        self._extra_recognizers: list[Any] = []

        if self.enable_ml and not lazy_load:
            self._ensure_ml_ready()

    @property
    def presidio_active(self) -> bool:
        """Return ``True`` when Microsoft Presidio + spaCy backend is active."""
        return self._presidio_active

    @property
    def backend(self) -> str:
        """Return active backend name: ``'hybrid_presidio'`` or ``'regex'``."""
        if self.enable_ml and self._presidio_active:
            return "hybrid_presidio"
        return "regex"

    @classmethod
    def from_config(cls, config_path: Path | str) -> HybridSecretDetector:
        """Load :class:`HybridSecretDetector` from ``config/security.yaml``.

        Args:
            config_path: Path to YAML config containing a ``secret_detection`` mapping.

        Returns:
            Configured :class:`HybridSecretDetector` instance.
        """
        path = Path(config_path)
        if not path.is_file():
            logger.error("Security config file not found at %s; using defaults", path)
            return cls()

        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        section = raw.get("secret_detection", raw) if isinstance(raw, dict) else None
        if not isinstance(section, dict):
            logger.error("Invalid secret_detection config in %s; using defaults", path)
            return cls()

        detector_type = str(section.get("detector_type", "hybrid")).lower()
        hybrid_cfg = section.get("hybrid", {}) or {}
        perf_cfg = section.get("performance", {}) or {}
        entities_cfg = section.get("entity_types", {}) or {}
        enabled_entities = (
            entities_cfg.get("enabled") if isinstance(entities_cfg, dict) else entities_cfg
        )

        enable_ml = bool(hybrid_cfg.get("enable_ml", True)) and detector_type != "regex"
        enable_regex = (
            bool(hybrid_cfg.get("enable_regex_fastpath", True)) and detector_type != "ml"
        )
        return cls(
            confidence_threshold=float(hybrid_cfg.get("confidence_threshold", 0.7)),
            enable_ml=enable_ml,
            enable_regex_fastpath=enable_regex,
            spacy_model=str(hybrid_cfg.get("spacy_model", "en_core_web_sm")),
            entities=enabled_entities if isinstance(enabled_entities, list) else None,
            max_text_length=int(perf_cfg.get("max_text_length", 50_000)),
            timeout_ms=int(perf_cfg.get("timeout_ms", 150)),
            cache_results=bool(perf_cfg.get("cache_results", True)),
        )

    def _ensure_ml_ready(self) -> None:
        """Lazily initialize Presidio AnalyzerEngine & AnonymizerEngine with fallback."""
        with self._lock:
            if self._ml_initialized:
                return
            self._ml_initialized = True
            os.environ.setdefault("PRESIDIO_DEVICE", "cpu")
            try:
                from product_value_system.security import recognizers as rec_mod

                recognizers_available = bool(rec_mod.PRESIDIO_RECOGNIZERS_AVAILABLE)
            except Exception:
                recognizers_available = False

            if not recognizers_available:
                logger.warning(
                    "Presidio unavailable; falling back to regex-only secret detection. "
                    "Install with: pip install 'product-value-system[security-ml]'"
                )
                return
            try:
                analyzer, model_name = _get_or_create_presidio_analyzer(
                    self.spacy_model,
                    load_all_predefined=self._load_all_predefined,
                )
                self._analyzer = analyzer
                self._anonymizer = _get_or_create_presidio_anonymizer()
                self.active_spacy_model = model_name
                self._presidio_active = True
                for rec in self._extra_recognizers:
                    self._analyzer.registry.add_recognizer(rec)
            except Exception as exc:
                logger.warning(
                    "Presidio/spaCy initialization failed (%s); degrading to regex-only.",
                    exc,
                )
                self._analyzer = None
                self._anonymizer = None
                self._presidio_active = False

    def register_recognizer(self, recognizer: Any) -> None:
        """Register an additional Presidio ``EntityRecognizer`` at runtime.

        Args:
            recognizer: Custom Presidio ``PatternRecognizer`` or ``EntityRecognizer``.
        """
        with self._lock:
            self._extra_recognizers.append(recognizer)
            if self._analyzer is not None:
                self._analyzer.registry.add_recognizer(recognizer)
            self._cache.clear()

    def clear_cache(self) -> None:
        """Clear the in-memory detection cache."""
        with self._lock:
            self._cache.clear()

    def _lookup_cache(self, text: str) -> tuple[str, list[SecretFinding] | None]:
        if not (self._cache_enabled and len(text) <= 8_192):
            return "", None
        cache_key = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cache_key, list(cached)
        return cache_key, None

    def _store_cache(self, cache_key: str, filtered: list[SecretFinding]) -> None:
        if not cache_key:
            return
        with self._lock:
            self._cache[cache_key] = tuple(filtered)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    def _run_regex_phase(
        self, segments: list[tuple[int, str]], text: str
    ) -> list[SecretFinding]:
        if not self.enable_regex_fastpath:
            return []
        regex_findings: list[SecretFinding] = []
        try:
            for offset, seg in segments:
                regex_findings.extend(self._regex_detect(seg, offset=offset, full_text=text))
        except Exception as exc:
            logger.error("Regex secret detection failed: %s", exc)
        return regex_findings

    @staticmethod
    def _is_single_token_resolved(regex_findings: list[SecretFinding], text: str) -> bool:
        return (
            len(regex_findings) == 1
            and regex_findings[0].confidence >= 0.94
            and regex_findings[0].start == 0
            and regex_findings[0].end == len(text.strip())
        )

    def _run_ml_phase(
        self,
        segments: list[tuple[int, str]],
        text: str,
        regex_findings: list[SecretFinding],
    ) -> list[SecretFinding]:
        if not self.enable_ml or self._is_single_token_resolved(regex_findings, text):
            return []
        self._ensure_ml_ready()
        if self._analyzer is None:
            return []
        ml_findings: list[SecretFinding] = []
        try:
            for offset, seg in segments:
                ml_findings.extend(self._ml_detect(seg, offset=offset, full_text=text))
        except Exception as exc:
            logger.warning("Presidio ML detection failed, using regex only: %s", exc)
        return ml_findings

    def _log_detection_metrics(
        self, text: str, filtered: list[SecretFinding], elapsed_ms: float
    ) -> None:
        if self.timeout_ms > 0 and elapsed_ms > self.timeout_ms:
            logger.warning(
                "hybrid_secret_detection.slow latency_ms=%.2f budget_ms=%d text_len=%d",
                elapsed_ms,
                self.timeout_ms,
                len(text),
            )
        if filtered:
            logger.info(
                "hybrid_secret_detection.audit count=%d backend=%s entities=%s latency_ms=%.2f",
                len(filtered),
                self.backend,
                sorted({f.entity_type for f in filtered}),
                elapsed_ms,
            )

    def detect(self, text: str) -> list[SecretFinding]:
        """Detect secrets and PII in ``text`` using hybrid regex fast-path + Presidio ML.

        Args:
            text: Non-empty text to scan.

        Returns:
            Sorted, deduplicated list of :class:`SecretFinding` above threshold.

        Raises:
            ValueError: If ``text`` is empty or whitespace-only.
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Text cannot be empty")

        cache_key, cached = self._lookup_cache(text)
        if cached is not None:
            return cached

        started = time.perf_counter()
        segments = self._slice_segments(text)
        regex_findings = self._run_regex_phase(segments, text)
        ml_findings = self._run_ml_phase(segments, text, regex_findings)

        merged = self._merge_findings(regex_findings, ml_findings)
        allowed = set(self.entities) if self.entities is not None else None
        filtered = [
            f
            for f in merged
            if f.confidence >= self.confidence_threshold
            and (allowed is None or f.entity_type in allowed)
            and not _is_false_positive(f)
        ]
        filtered.sort(key=lambda f: (f.start, -f.confidence))

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self._log_detection_metrics(text, filtered, elapsed_ms)
        self._store_cache(cache_key, filtered)
        return filtered

    def anonymize(
        self,
        text: str,
        findings: list[SecretFinding] | None = None,
        *,
        method: AnonymizeMethod = "replace",
    ) -> str:
        """Anonymize detected secrets & PII using Presidio ``AnonymizerEngine`` or span fallback.

        Args:
            text: Source text containing sensitive values.
            findings: Optional pre-computed findings (auto-detected if omitted).
            method: ``"replace"`` (``<ENTITY_TYPE>``), ``"redact"`` (``[REDACTED]``),
                or ``"hash"`` (``<ENTITY_TYPE:sha256_12>``).

        Returns:
            Text with every finding safely anonymized while preserving structure.
        """
        if method not in {"replace", "redact", "hash"}:
            raise ValueError(f"Unsupported anonymization method: {method!r}")

        active_findings = self.detect(text) if findings is None else list(findings)
        if not active_findings:
            return text

        deduped = self._merge_findings(active_findings, [])

        if method == "replace" and self._anonymizer is not None:
            try:
                from presidio_analyzer import RecognizerResult

                analyzer_results = [
                    RecognizerResult(
                        entity_type=f.entity_type,
                        start=f.start,
                        end=f.end,
                        score=f.confidence,
                    )
                    for f in deduped
                ]
                result = self._anonymizer.anonymize(text=text, analyzer_results=analyzer_results)
                return str(result.text)
            except Exception as exc:
                logger.warning("Presidio anonymizer failed (%s); using span fallback.", exc)

        output = text
        for finding in sorted(deduped, key=lambda f: f.start, reverse=True):
            if method == "redact":
                replacement = "[REDACTED]"
            elif method == "hash":
                digest = hashlib.sha256(finding.value.encode("utf-8", errors="ignore")).hexdigest()
                replacement = f"<{finding.entity_type}:{digest[:12]}>"
            else:
                replacement = f"<{finding.entity_type}>"
            output = output[: finding.start] + replacement + output[finding.end :]
        return output

    def _slice_segments(self, text: str) -> list[tuple[int, str]]:
        """Return bounded ``(offset, slice)`` segments covering head & tail of oversized texts."""
        if len(text) <= self.max_text_length:
            return [(0, text)]
        half = self.max_text_length // 2
        tail_offset = len(text) - half
        return [(0, text[:half]), (tail_offset, text[tail_offset:])]

    def _regex_detect(
        self,
        segment: str,
        *,
        offset: int = 0,
        full_text: str | None = None,
    ) -> list[SecretFinding]:
        """Execute deterministic pre-compiled regex fast-path."""
        ref = full_text if full_text is not None else segment
        allowed = set(self.entities) if self.entities is not None else None
        findings: list[SecretFinding] = []
        for rule in _FASTPATH_RULES:
            if allowed is not None and rule.entity_type not in allowed:
                continue
            for match in rule.pattern.finditer(segment):
                abs_start = offset + match.start()
                abs_end = offset + match.end()
                findings.append(
                    SecretFinding(
                        entity_type=rule.entity_type,
                        value=match.group(0),
                        start=abs_start,
                        end=abs_end,
                        confidence=rule.confidence,
                        recognizer=rule.name,
                        context=self._extract_context(ref, abs_start, abs_end),
                    )
                )
        return findings

    def _ml_detect(
        self,
        segment: str,
        *,
        offset: int = 0,
        full_text: str | None = None,
    ) -> list[SecretFinding]:
        """Execute Microsoft Presidio NLP + custom recognizer analysis."""
        assert self._analyzer is not None
        ref = full_text if full_text is not None else segment
        entity_list = list(self.entities) if self.entities is not None else None
        raw_results = self._analyzer.analyze(
            text=segment,
            language="en",
            entities=entity_list,
            score_threshold=0.45,
        )
        findings: list[SecretFinding] = []
        for item in raw_results:
            abs_start = offset + int(item.start)
            abs_end = offset + int(item.end)
            meta = getattr(item, "recognition_metadata", None) or {}
            rec_name = str(meta.get("recognizer_name", "presidio"))
            findings.append(
                SecretFinding(
                    entity_type=str(item.entity_type),
                    value=ref[abs_start:abs_end],
                    start=abs_start,
                    end=abs_end,
                    confidence=round(min(1.0, max(0.0, float(item.score))), 4),
                    recognizer=rec_name,
                    context=self._extract_context(ref, abs_start, abs_end),
                )
            )
        return findings

    @staticmethod
    def _finding_rank(finding: SecretFinding) -> tuple[int, float, int]:
        """Rank overlapping findings by specificity, confidence, and span length."""
        return (
            _ENTITY_SPECIFICITY.get(finding.entity_type, 40),
            finding.confidence,
            finding.end - finding.start,
        )

    def _merge_findings(
        self,
        regex_findings: list[SecretFinding],
        ml_findings: list[SecretFinding],
    ) -> list[SecretFinding]:
        """Merge and deduplicate overlapping findings from regex and Presidio paths."""
        combined = [*regex_findings, *ml_findings]
        combined.sort(key=lambda f: (f.start, -f.end))
        merged: list[SecretFinding] = []
        for candidate in combined:
            overlapping_idx = [
                idx for idx, existing in enumerate(merged) if self._overlaps(candidate, existing)
            ]
            if not overlapping_idx:
                merged.append(candidate)
                continue
            # Prefer specific, higher-confidence detections (e.g. ANTHROPIC over generic API_KEY)
            best_existing = max((merged[i] for i in overlapping_idx), key=self._finding_rank)
            if self._finding_rank(candidate) > self._finding_rank(best_existing):
                for i in reversed(overlapping_idx):
                    merged.pop(i)
                merged.append(candidate)
        return merged

    @staticmethod
    def _overlaps(f1: SecretFinding, f2: SecretFinding) -> bool:
        """Return ``True`` if two half-open character spans intersect."""
        return not (f1.end <= f2.start or f2.end <= f1.start)

    @staticmethod
    def _extract_context(text: str, start: int, end: int, window: int = 24) -> str:
        """Extract surrounding text window around a finding span."""
        ctx_start = max(0, start - window)
        ctx_end = min(len(text), end + window)
        return text[ctx_start:ctx_end]


__all__ = [
    "DEFAULT_ENTITY_TYPES",
    "HybridSecretDetector",
    "ISecretDetector",
    "SecretFinding",
]
