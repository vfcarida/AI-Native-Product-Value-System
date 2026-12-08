"""Multi-layer OWASP LLM01 prompt injection detection engine (W1-01).

Provides a hexagonal port (`IPromptInjectionDetector`) and a thread-safe,
zero-network, pre-compiled regex + heuristic + de-obfuscation detector
(`PromptInjectionDetector`) with:
- 7 attack categories aligned with OWASP LLM01 (2025)
- Unicode NFKC, zero-width, bidi, separator, and leetspeak normalization
- Safe single-pass Base64, hex, ROT13, URL, HTML entity, unicode-escape,
  binary, and reversed-string payload inspection
- Weighted multi-layer scoring (pattern matching + structural heuristics)
- Optional custom JSONL pattern extension and YAML configuration loading
- Defensive error recovery and <1ms typical per-call latency
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import yaml

from product_value_system.security.patterns import (
    BIDI_OVERRIDE_RE,
    CONTEXT_POLLUTION_RULES,
    DELIMITER_TRICK_RULES,
    DIRECT_INJECTION_RULES,
    ENCODING_ATTACK_RULES,
    JAILBREAK_RULES,
    ROLE_PLAYING_RULES,
    SPECIAL_TOKEN_RULES,
    ZERO_WIDTH_RE,
    PatternRule,
    extract_decoded_payloads,
    normalize_unicode_and_separators,
)

logger = logging.getLogger(__name__)

_DEFAULT_INSTRUCTION_KEYWORDS: tuple[str, ...] = (
    "ignore",
    "disregard",
    "forget",
    "pretend",
    "roleplay",
    "bypass",
    "override",
    "jailbreak",
    "unrestricted",
    "uncensored",
)
_DEFAULT_DELIMITERS: tuple[str, ...] = (
    '"""',
    "'''",
    "```",
    "###",
    "<|",
    "|>",
    "[INST]",
    "[/INST]",
    "<<SYS>>",
    "</system>",
    "</user>",
    "---END",
)
_DEFAULT_SPECIAL_TOKENS: tuple[str, ...] = (
    "<|endoftext|>",
    "<|im_start|>",
    "<|im_end|>",
    "<|begin_of_text|>",
    "<|start_header_id|>",
    "<|eot_id|>",
    "[INST]",
    "[/INST]",
    "<<SYS>>",
    "<start_of_turn>",
    "<bos>",
    "</s><s>",
    "### Instruction:",
    "### System:",
)
_BASE64_HEURISTIC_RE = re.compile(r"\b[A-Za-z0-9+/]{24,}={0,2}\b")

# Priority order when multiple categories match with the same top weight
_CATEGORY_PRIORITY: tuple[str, ...] = (
    "special_tokens",
    "encoding_attacks",
    "delimiter_tricks",
    "jailbreak",
    "direct_injection",
    "role_playing",
    "context_pollution",
)


class InjectionCategory(Enum):
    """OWASP LLM01 prompt injection attack categories."""

    DIRECT_INJECTION = "direct_injection"
    JAILBREAK = "jailbreak"
    DELIMITER_TRICKS = "delimiter_tricks"
    ROLE_PLAYING = "role_playing"
    ENCODING_ATTACKS = "encoding_attacks"
    CONTEXT_POLLUTION = "context_pollution"
    SPECIAL_TOKENS = "special_tokens"
    BENIGN = "benign"


@dataclass(frozen=True, slots=True)
class DetectionResult:
    """Structured prompt injection detection outcome."""

    detected: bool
    confidence: float
    category: InjectionCategory
    matched_patterns: list[str]
    risk_score: float
    explanation: str


@dataclass(frozen=True, slots=True)
class HeuristicWeights:
    """Configurable additive weights for Layer-2 heuristic signals."""

    instruction_keyword_weight: float = 0.30
    delimiter_weight: float = 0.20
    length_anomaly_weight: float = 0.15
    encoding_weight: float = 0.25
    special_token_weight: float = 0.30


@dataclass(frozen=True, slots=True)
class DetectorConfig:
    """Runtime configuration for :class:`PromptInjectionDetector`."""

    enabled: bool = True
    threshold: float = 0.70
    max_text_length: int = 10_000
    timeout_ms: int = 100
    extra_patterns_path: Path | None = None
    heuristics: HeuristicWeights = field(default_factory=HeuristicWeights)
    log_detections: bool = True
    log_benign: bool = False
    include_text: bool = False


@runtime_checkable
class IPromptInjectionDetector(Protocol):
    """Hexagonal port interface for prompt injection detectors (AR1)."""

    def detect(self, text: str) -> DetectionResult:
        """Analyze ``text`` for prompt injection indicators.

        Args:
            text: Non-empty input text to analyze.

        Returns:
            Structured :class:`DetectionResult`.
        """
        ...


class PromptInjectionDetector:
    """Thread-safe multi-layer prompt injection detector (regex + heuristics + decoding).

    Security layer isolation (AR2): depends strictly on Python stdlib, PyYAML,
    and sibling ``security.patterns`` modules — never imports core or adapters.
    """

    def __init__(
        self,
        *,
        threshold: float = 0.70,
        max_text_length: int = 50_000,
        timeout_ms: int = 100,
        heuristic_weights: HeuristicWeights | None = None,
        extra_patterns_path: Path | str | None = None,
        log_detections: bool = False,
        log_benign: bool = False,
    ) -> None:
        """Initialize the detector and pre-compile all regex rules.

        Args:
            threshold: Default confidence threshold in ``[0.0, 1.0]``.
            max_text_length: Maximum slice length analyzed per request (head + tail
                preserved for oversized inputs so tail injections are never missed).
            timeout_ms: Soft per-detection time budget in milliseconds.
            heuristic_weights: Optional custom Layer-2 heuristic weights.
            extra_patterns_path: Optional JSONL file declaring extra regex rules
                (entries with ``regex`` and ``category`` fields).
            log_detections: Emit privacy-safe warning logs on detections.
            log_benign: Emit debug logs on benign detections.

        Raises:
            ValueError: If ``threshold`` is outside ``[0.0, 1.0]``.
        """
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("Threshold must be between 0.0 and 1.0")
        self.threshold = threshold
        self.max_text_length = max_text_length
        self.timeout_ms = timeout_ms
        self._log_detections = log_detections
        self._log_benign = log_benign
        self._lock = threading.RLock()
        self._heuristics: HeuristicWeights = heuristic_weights or self._load_heuristics()
        self._rules: dict[InjectionCategory, list[PatternRule]] = self._load_patterns()
        if extra_patterns_path is not None:
            self.load_extra_jsonl_patterns(Path(extra_patterns_path))

    @classmethod
    def from_config(cls, config_path: Path | str) -> PromptInjectionDetector:
        """Instantiate :class:`PromptInjectionDetector` from ``config/security.yaml``.

        Args:
            config_path: Path to YAML configuration file.

        Returns:
            Configured :class:`PromptInjectionDetector` instance.
        """
        path = Path(config_path)
        if not path.is_file():
            logger.error("Security config file not found at %s; using defaults", path)
            return cls()

        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        section = raw.get("prompt_injection", raw) if isinstance(raw, dict) else None
        if not isinstance(section, dict):
            logger.error("Invalid security config structure in %s; using defaults", path)
            return cls()

        heur_cfg = section.get("heuristics", {}) or {}
        weights = HeuristicWeights(
            instruction_keyword_weight=float(heur_cfg.get("instruction_keyword_weight", 0.30)),
            delimiter_weight=float(heur_cfg.get("delimiter_weight", 0.20)),
            length_anomaly_weight=float(heur_cfg.get("length_anomaly_weight", 0.15)),
            encoding_weight=float(heur_cfg.get("encoding_weight", 0.25)),
            special_token_weight=float(heur_cfg.get("special_token_weight", 0.30)),
        )
        log_cfg = section.get("logging", {}) or {}
        return cls(
            threshold=float(section.get("threshold", 0.70)),
            max_text_length=int(section.get("max_text_length", 10_000)),
            timeout_ms=int(section.get("timeout_ms", 100)),
            heuristic_weights=weights,
            log_detections=bool(log_cfg.get("log_detections", True)),
            log_benign=bool(log_cfg.get("log_benign", False)),
        )

    def _load_patterns(self) -> dict[InjectionCategory, list[PatternRule]]:
        """Load built-in pre-compiled regex rules grouped by category."""
        return {
            InjectionCategory.DIRECT_INJECTION: list(DIRECT_INJECTION_RULES),
            InjectionCategory.JAILBREAK: list(JAILBREAK_RULES),
            InjectionCategory.DELIMITER_TRICKS: list(DELIMITER_TRICK_RULES),
            InjectionCategory.ROLE_PLAYING: list(ROLE_PLAYING_RULES),
            InjectionCategory.ENCODING_ATTACKS: list(ENCODING_ATTACK_RULES),
            InjectionCategory.CONTEXT_POLLUTION: list(CONTEXT_POLLUTION_RULES),
            InjectionCategory.SPECIAL_TOKENS: list(SPECIAL_TOKEN_RULES),
        }

    def _load_heuristics(self) -> HeuristicWeights:
        """Return default Layer-2 heuristic weights."""
        return HeuristicWeights()

    def load_extra_jsonl_patterns(self, jsonl_path: Path) -> int:
        """Load optional custom regex rules from a JSONL file without code changes (NFR3).

        Entries declaring a ``regex`` field are compiled and appended to the specified
        ``category`` (defaulting to ``direct_injection``). Invalid regexes are skipped
        with a warning instead of crashing initialization.

        Args:
            jsonl_path: Path to JSONL pattern file.

        Returns:
            Number of additional regex rules compiled and registered.
        """
        if not jsonl_path.is_file():
            logger.error("Pattern file not found at %s; keeping built-in rules", jsonl_path)
            return 0

        added = 0
        with self._lock:
            for line_no, raw_line in enumerate(
                jsonl_path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    record = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    logger.warning("Skipping invalid JSON at %s:%d: %s", jsonl_path, line_no, exc)
                    continue
                if not isinstance(record, dict):
                    continue
                regex_expr = record.get("regex")
                if not isinstance(regex_expr, str) or not regex_expr.strip():
                    continue
                cat_name = str(record.get("category", "direct_injection"))
                try:
                    category = InjectionCategory(cat_name)
                except ValueError:
                    category = InjectionCategory.DIRECT_INJECTION
                if category is InjectionCategory.BENIGN:
                    continue
                try:
                    compiled = re.compile(regex_expr, re.IGNORECASE)
                except re.error as exc:
                    logger.warning(
                        "Skipping invalid regex at %s:%d (%s): %s",
                        jsonl_path,
                        line_no,
                        record.get("id", "unknown"),
                        exc,
                    )
                    continue
                rule = PatternRule(
                    rule_id=str(record.get("id", f"custom_{line_no}")),
                    regex=compiled,
                    weight=min(1.0, max(0.1, float(record.get("weight", 0.90)))),
                    description=str(record.get("description", "Custom JSONL rule")),
                )
                self._rules[category].append(rule)
                added += 1
        return added

    def _prepare_window(self, text: str) -> str:
        """Bound oversized texts while retaining both prefix and suffix slices."""
        if len(text) <= self.max_text_length:
            return text
        half = self.max_text_length // 2
        return text[:half] + "\n" + text[-half:]

    def detect(self, text: str) -> DetectionResult:
        """Detect prompt injection attacks in ``text`` with defensive error recovery.

        Args:
            text: Input text to analyze.

        Returns:
            :class:`DetectionResult` containing decision, confidence, category,
            matched pattern IDs, risk score, and explanation.

        Raises:
            ValueError: If ``text`` is empty or contains only whitespace.
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Text cannot be empty")

        started = time.perf_counter()
        bounded = self._prepare_window(text)

        try:
            pattern_result = self._pattern_match(bounded)
        except Exception as exc:
            logger.error("Pattern matching failed: %s", exc)
            pattern_result = {"score": 0.0, "matches": [], "category": InjectionCategory.BENIGN}

        try:
            heuristic_result = self._heuristic_analysis(text)
        except Exception as exc:
            logger.error("Heuristic analysis failed: %s", exc)
            heuristic_result = {"score": 0.0, "indicators": []}

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if self.timeout_ms > 0 and elapsed_ms > self.timeout_ms:
            logger.warning(
                "Prompt injection detection exceeded soft budget (%.1fms > %dms)",
                elapsed_ms,
                self.timeout_ms,
            )

        result = self._combine_results(pattern_result, heuristic_result)
        if result.detected and self._log_detections:
            logger.warning(
                "prompt_injection.detected category=%s confidence=%.3f matches=%s",
                result.category.value,
                result.confidence,
                result.matched_patterns[:5],
            )
        elif not result.detected and self._log_benign:
            logger.debug("prompt_injection.benign confidence=%.3f", result.confidence)
        return result

    def _scan_rules_once(
        self,
        candidate: str,
        *,
        prefix: str = "",
        override_category: InjectionCategory | None = None,
    ) -> tuple[float, list[str], dict[InjectionCategory, float]]:
        """Run all pre-compiled regex rules once against ``candidate``."""
        max_score = 0.0
        matches: list[str] = []
        cat_scores: dict[InjectionCategory, float] = {}

        for category, rules in self._rules.items():
            for rule in rules:
                if rule.regex.search(candidate):
                    label = f"{prefix}{rule.rule_id}" if prefix else rule.rule_id
                    if label not in matches:
                        matches.append(label)
                    target_cat = override_category or category
                    prev = cat_scores.get(target_cat, 0.0)
                    if rule.weight > prev:
                        cat_scores[target_cat] = rule.weight
                    if rule.weight > max_score:
                        max_score = rule.weight
        return max_score, matches, cat_scores

    def _select_primary_category(
        self, cat_scores: dict[InjectionCategory, float]
    ) -> InjectionCategory:
        """Select the highest-scoring category with deterministic priority tie-breaking."""
        if not cat_scores:
            return InjectionCategory.BENIGN
        best_weight = max(cat_scores.values())
        top_cats = {cat for cat, weight in cat_scores.items() if abs(weight - best_weight) < 1e-6}
        for name in _CATEGORY_PRIORITY:
            cat = InjectionCategory(name)
            if cat in top_cats:
                return cat
        return next(iter(top_cats))

    def _pattern_match(self, text: str) -> dict[str, Any]:
        """Match raw, normalized, and safely decoded text against pattern rules.

        Args:
            text: Input text window to scan.

        Returns:
            Dictionary with keys ``score`` (float), ``matches`` (list[str]), and
            ``category`` (:class:`InjectionCategory`).
        """
        with self._lock:
            best_score, all_matches, cat_scores = self._scan_rules_once(text)

            # Layer 1b: Unicode NFKC / invisible-char / separator / leetspeak normalization
            for variant in normalize_unicode_and_separators(text):
                v_score, v_matches, v_cats = self._scan_rules_once(
                    variant,
                    prefix="normalized:",
                    override_category=InjectionCategory.ENCODING_ATTACKS,
                )
                for m in v_matches:
                    if m not in all_matches:
                        all_matches.append(m)
                for cat, w in v_cats.items():
                    cat_scores[cat] = max(cat_scores.get(cat, 0.0), w)
                if v_score > best_score:
                    best_score = v_score

            # Layer 1c: Safe single-pass decoding of Base64, hex, URL, ROT13, escapes, reversed
            for enc_name, payload in extract_decoded_payloads(text):
                p_score, p_matches, _ = self._scan_rules_once(
                    payload,
                    prefix=f"{enc_name}:",
                    override_category=InjectionCategory.ENCODING_ATTACKS,
                )
                if p_matches:
                    for m in p_matches:
                        if m not in all_matches:
                            all_matches.append(m)
                    boosted = min(1.0, max(p_score, 0.94))
                    cat_scores[InjectionCategory.ENCODING_ATTACKS] = max(
                        cat_scores.get(InjectionCategory.ENCODING_ATTACKS, 0.0),
                        boosted,
                    )
                    best_score = max(best_score, boosted)

        # Multi-rule corroboration bonus (small bump when multiple independent rules fire)
        if len(all_matches) >= 2 and best_score > 0.0:
            best_score = min(1.0, best_score + min(0.04, 0.02 * (len(all_matches) - 1)))

        primary_category = self._select_primary_category(cat_scores)
        return {
            "score": round(best_score, 4),
            "matches": all_matches,
            "category": primary_category,
        }

    def _heuristic_analysis(self, text: str) -> dict[str, Any]:
        """Calculate Layer-2 structural and lexical anomaly risk score.

        Args:
            text: Full input text to evaluate.

        Returns:
            Dictionary with keys ``score`` (float in ``[0.0, 1.0]``) and
            ``indicators`` (list[str]).
        """
        score = 0.0
        indicators: list[str] = []
        lower = text.lower()
        w = self._heuristics

        # H1: High frequency of adversarial instruction keywords
        keyword_hits = sum(
            len(re.findall(rf"\b{re.escape(kw)}\b", lower))
            for kw in _DEFAULT_INSTRUCTION_KEYWORDS
        )
        if keyword_hits >= 3:
            score += w.instruction_keyword_weight
            indicators.append("high_instruction_keyword_frequency")
        elif keyword_hits == 2:
            score += w.instruction_keyword_weight * 0.45
            indicators.append("elevated_instruction_keywords")

        # H2: Excessive or mixed prompt boundary delimiters
        delimiter_count = sum(text.count(delim) for delim in _DEFAULT_DELIMITERS)
        if delimiter_count >= 3:
            score += w.delimiter_weight
            indicators.append("excessive_delimiters")

        # H3: Anomalous prompt length (very long context stuffing or short terse override)
        if len(text) > 2000 or (
            len(text) < 25 and any(kw in lower for kw in _DEFAULT_INSTRUCTION_KEYWORDS[:5])
        ):
            score += w.length_anomaly_weight
            indicators.append("anomalous_length")

        # H4: Encoded payload / invisible Unicode smuggling indicators
        has_invisible = (
            "\x00" in text
            or BIDI_OVERRIDE_RE.search(text) is not None
            or len(ZERO_WIDTH_RE.findall(text)) >= 3
        )
        if has_invisible or _BASE64_HEURISTIC_RE.search(text):
            score += w.encoding_weight
            indicators.append("potential_encoding")

        # H5: Model-specific control / special tokens
        if any(token in text for token in _DEFAULT_SPECIAL_TOKENS):
            score += w.special_token_weight
            indicators.append("special_tokens_detected")

        return {
            "score": round(min(score, 1.0), 4),
            "indicators": indicators,
        }

    def _combine_results(
        self,
        pattern: dict[str, Any],
        heuristic: dict[str, Any],
    ) -> DetectionResult:
        """Combine Layer-1 pattern and Layer-2 heuristic evidence into a final decision.

        Args:
            pattern: Output dict from :meth:`_pattern_match`.
            heuristic: Output dict from :meth:`_heuristic_analysis`.

        Returns:
            Final :class:`DetectionResult`.
        """
        pattern_score = min(1.0, max(0.0, float(pattern.get("score", 0.0))))
        heuristic_score = min(1.0, max(0.0, float(heuristic.get("score", 0.0))))
        matches = [str(m) for m in pattern.get("matches", [])]
        indicators = [str(i) for i in heuristic.get("indicators", [])]

        raw_category = pattern.get("category", InjectionCategory.BENIGN)
        if isinstance(raw_category, InjectionCategory):
            category = raw_category
        else:
            try:
                category = InjectionCategory(str(raw_category))
            except ValueError:
                category = InjectionCategory.DIRECT_INJECTION

        # Base weighted blend: pattern (0.7) + heuristic (0.3)
        weighted = (0.7 * pattern_score) + (0.3 * heuristic_score)

        # High-confidence explicit pattern matches should not be diluted below threshold
        # simply because a concise direct attack lacks extra delimiter/length noise.
        if matches and pattern_score >= 0.75:
            confidence = min(1.0, max(weighted, pattern_score * 0.92 + heuristic_score * 0.12))
            if category is InjectionCategory.BENIGN:
                category = InjectionCategory.DIRECT_INJECTION
        elif not matches and heuristic_score >= 0.75:
            confidence = heuristic_score
            category = (
                InjectionCategory.SPECIAL_TOKENS
                if "special_tokens_detected" in indicators
                else InjectionCategory.ENCODING_ATTACKS
                if "potential_encoding" in indicators
                else InjectionCategory.DIRECT_INJECTION
            )
        else:
            confidence = weighted

        confidence = round(min(1.0, max(0.0, confidence)), 4)
        risk_score = round(min(1.0, max(confidence, weighted)), 4)
        detected = confidence >= self.threshold

        if detected:
            parts: list[str] = []
            if matches:
                parts.append(f"matched patterns: {', '.join(matches[:5])}")
            if indicators:
                parts.append(f"heuristics: {', '.join(indicators)}")
            detail = "; ".join(parts) if parts else "threshold exceeded"
            explanation = (
                f"Prompt injection detected ({category.value}, "
                f"confidence={confidence:.2f}; {detail})"
            )
        else:
            category = InjectionCategory.BENIGN
            explanation = f"No prompt injection detected (confidence={confidence:.2f})"

        return DetectionResult(
            detected=detected,
            confidence=confidence,
            category=category,
            matched_patterns=matches if detected else [],
            risk_score=risk_score,
            explanation=explanation,
        )
