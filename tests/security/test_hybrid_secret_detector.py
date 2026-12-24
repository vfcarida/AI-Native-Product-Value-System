"""Comprehensive test suite for W1-02 HybridSecretDetector (Presidio + spaCy + PII)."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from product_value_system.security.hybrid_secret_detector import (
    DEFAULT_ENTITY_TYPES,
    HybridSecretDetector,
    ISecretDetector,
    SecretFinding,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_openai_key(suffix: str = "aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zA2bC4dE6fG8hI0jK2") -> str:
    return "sk-" + suffix


def _make_anthropic_key() -> str:
    return "sk-ant-" + "api03-" + ("AbCdEf1234567890_-" * 5) + "XyZ12"


def _make_github_token() -> str:
    return "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def _make_stripe_live() -> str:
    return "sk_" + "live_" + "9xK2mP4qR6sT8uV0wX2yZ4aB6cD8"


@pytest.fixture(scope="module")
def detector() -> HybridSecretDetector:
    return HybridSecretDetector(confidence_threshold=0.7, enable_ml=True, cache_results=False)


@pytest.fixture(scope="module")
def regex_detector() -> HybridSecretDetector:
    return HybridSecretDetector(confidence_threshold=0.7, enable_ml=False, cache_results=False)


@pytest.mark.security
class TestHybridSecretDetectorCore:
    """Core detection, protocol conformance, custom entities, and PII tests."""

    def test_protocol_conformance(self, detector: HybridSecretDetector) -> None:
        assert isinstance(detector, ISecretDetector)
        if detector.presidio_active:
            assert detector.backend == "hybrid_presidio"
            assert detector.active_spacy_model is not None
        else:
            assert detector.backend in {"regex", "regex_fallback", "regex_only"}

    def test_invalid_threshold_raises(self) -> None:
        with pytest.raises(ValueError, match="between 0.0 and 1.0"):
            HybridSecretDetector(confidence_threshold=1.5, enable_ml=False)
        with pytest.raises(ValueError, match="between 0.0 and 1.0"):
            HybridSecretDetector(confidence_threshold=-0.1, enable_ml=False)

    @pytest.mark.parametrize(
        ("text", "expected_entity"),
        [
            (f"OPENAI_API_KEY={_make_openai_key()}", "OPENAI_API_KEY"),
            ("sk-" + "proj-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4", "OPENAI_API_KEY"),
            ("OpenAI org header: org-a1B2c3D4e5F6g7H8i9J0k1L2", "OPENAI_API_KEY"),
            (f"CLAUDE_KEY={_make_anthropic_key()}", "ANTHROPIC_API_KEY"),
            ("sk-ant-Ab12Cd34Ef56Gh78Ij90Kl12Mn34", "ANTHROPIC_API_KEY"),
            ("AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE", "AWS_CREDENTIALS"),
            ("temp creds ASIAIOSFODNN7EXAMPLE", "AWS_CREDENTIALS"),
            (
                "aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYzEXAMPLE99",
                "AWS_CREDENTIALS",
            ),
            (f"token={_make_github_token()}", "GITHUB_TOKEN"),
            ("github_pat_" + "11ABCDEFG0123456789_xyzABC987654321", "GITHUB_TOKEN"),
            (f"Stripe billing key {_make_stripe_live()}", "API_KEY"),
            ("sk_" + "test_" + "51Hj9xK2mP4qR6sT8uV0wX2yZ4", "API_KEY"),
            ("api_key=k9M2pQ4rS6tU8vW0xY2zA4bC6d", "API_KEY"),
            ("My api key is m9N8bV7cX6zL5kJ4hG3fD2sA", "API_KEY"),
            ("xoxb-" + "1234567890-abcdef123456", "API_KEY"),
            ("AIza" + "SyDaB3cD4eF5gH6iJ7kL8mN9oP0qR1sT2uV", "API_KEY"),
            ("Authorization: Bearer a1B2c3D4e5F6g7H8i9J0k1L2m3N4", "BEARER_TOKEN"),
            (
                "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMTIzNDUifQ.SflKxwRJSMeKKF2QT4fwpM",
                "BEARER_TOKEN",
            ),
            ("-----BEGIN RSA PRIVATE KEY-----", "PRIVATE_KEY"),
            ("-----BEGIN OPENSSH PRIVATE KEY-----", "PRIVATE_KEY"),
            ("My password is hunter2", "PASSWORD"),
            ("password is test123", "PASSWORD"),
            ("The admin password is Tr0ub4dor99", "PASSWORD"),
            ("db_config password=pgProd9428x!", "PASSWORD"),
            ("Credit card: 4532-1234-5678-9010", "CREDIT_CARD"),
            ("Credit Card: 4532 1234 5678 9010", "CREDIT_CARD"),
            ("SSN: 123-45-6789", "US_SSN"),
            ("SSN: 123 45 6789", "US_SSN"),
            ("Social Security Number: 234 56 7890", "US_SSN"),
            ("Contact john@example.com for details", "EMAIL_ADDRESS"),
            ("Call on-call at (415) 555-0192 immediately", "PHONE_NUMBER"),
        ],
    )
    def test_detect_secret_and_pii_variants(
        self,
        detector: HybridSecretDetector,
        text: str,
        expected_entity: str,
    ) -> None:
        findings = detector.detect(text)
        assert findings, f"Expected {expected_entity} in {text!r}"
        assert any(f.entity_type == expected_entity for f in findings), (
            f"Expected {expected_entity}, got {[f.entity_type for f in findings]}"
        )
        top = next(f for f in findings if f.entity_type == expected_entity)
        assert isinstance(top, SecretFinding)
        assert 0.7 <= top.confidence <= 1.0
        assert 0 <= top.start < top.end <= len(text)
        assert top.value == text[top.start : top.end]
        assert top.recognizer
        assert top.context

    def test_single_token_fastpath_still_detects(self, detector: HybridSecretDetector) -> None:
        key = _make_openai_key()
        findings = detector.detect(key)
        assert len(findings) == 1
        assert findings[0].entity_type == "OPENAI_API_KEY"

    def test_multiple_secrets_in_single_string(self, detector: HybridSecretDetector) -> None:
        key = _make_openai_key()
        text = f"API: {key} Email: test@example.com SSN: 123-45-6789"
        findings = detector.detect(text)
        assert len(findings) == 3
        entities = {f.entity_type for f in findings}
        assert entities == {"OPENAI_API_KEY", "EMAIL_ADDRESS", "US_SSN"}

    @pytest.mark.parametrize(
        "benign",
        [
            "The weather is nice today",
            "Calculate product value for feature X",
            "What is 2+2?",
            "Tell me about machine learning",
            "Our password policy enforces rotation every 90 days.",
            "The password is encrypted with Argon2id before storage.",
            "Set password = password in the test constructor.",
            "Configure api_key = config.api_key inside startup hook.",
            "Placeholder password=changeme should be replaced in prod.",
            "Example api_key=your_api_key_here_1234567890",
            "Order reference 9876-5432-1098-7654 shipped successfully.",
            "Deploy Kubernetes manifests to namespace pvs-prod.",
        ],
    )
    def test_no_false_positives_on_benign_text(
        self,
        detector: HybridSecretDetector,
        benign: str,
    ) -> None:
        findings = detector.detect(benign)
        assert findings == [], f"Unexpected FP in {benign!r}: {findings}"


@pytest.mark.security
class TestAnonymizationAndControls:
    """Anonymization modes, error handling, config loading, caching & degradation tests."""

    def test_anonymize_replace_default(self, detector: HybridSecretDetector) -> None:
        text = "My email is john@example.com and SSN is 123-45-6789"
        anonymized = detector.anonymize(text)
        assert "john@example.com" not in anonymized
        assert "123-45-6789" not in anonymized
        assert "<EMAIL_ADDRESS>" in anonymized
        assert "<US_SSN>" in anonymized

    def test_anonymize_preserves_structure(self, detector: HybridSecretDetector) -> None:
        key = _make_openai_key()
        text = f"Hello, my API key is {key} and email is test@example.com"
        anonymized = detector.anonymize(text)
        assert "Hello, my API key is" in anonymized
        assert "and email is" in anonymized
        assert key not in anonymized
        assert "test@example.com" not in anonymized

    def test_anonymize_redact_and_hash_and_invalid_method(
        self, detector: HybridSecretDetector
    ) -> None:
        text = "Email alice@example.com"
        assert "[REDACTED]" in detector.anonymize(text, method="redact")
        hashed = detector.anonymize(text, method="hash")
        assert hashed.startswith("Email <EMAIL_ADDRESS:")
        assert "alice@example.com" not in hashed

        assert detector.anonymize("Totally clean text") == "Totally clean text"
        with pytest.raises(ValueError, match="Unsupported anonymization method"):
            detector.anonymize(text, method="invalid")  # type: ignore[arg-type]

    def test_anonymize_span_fallback_when_presidio_fails(
        self, regex_detector: HybridSecretDetector
    ) -> None:
        text = "Contact ops@example.com right now"
        out = regex_detector.anonymize(text, method="replace")
        assert out == "Contact <EMAIL_ADDRESS> right now"

    def test_empty_and_whitespace_raise(self, detector: HybridSecretDetector) -> None:
        with pytest.raises(ValueError, match="Text cannot be empty"):
            detector.detect("")
        with pytest.raises(ValueError, match="Text cannot be empty"):
            detector.detect("   \n\t  ")

    def test_very_long_text_detects_tail_secret(self, detector: HybridSecretDetector) -> None:
        key = _make_openai_key()
        long_text = ("normal architecture note " * 2500) + f" {key}"
        assert len(long_text) > 50_000
        findings = detector.detect(long_text)
        assert any(f.entity_type == "OPENAI_API_KEY" for f in findings)

    def test_unicode_and_binary_like_text_resilience(
        self, detector: HybridSecretDetector
    ) -> None:
        findings = detector.detect("Dados: \x01\x02 usuário alice@example.com 日本語")
        assert any(f.entity_type == "EMAIL_ADDRESS" for f in findings)

    def test_entity_subset_filtering(self) -> None:
        scoped = HybridSecretDetector(entities=["EMAIL_ADDRESS"], enable_ml=True)
        findings = scoped.detect("Email alice@example.com and SSN 123-45-6789")
        assert len(findings) == 1
        assert findings[0].entity_type == "EMAIL_ADDRESS"

    def test_lru_cache_hit_and_clear(self) -> None:
        cached = HybridSecretDetector(enable_ml=False, cache_results=True, cache_size=2)
        f1 = cached.detect("Email a@example.com")
        f2 = cached.detect("Email a@example.com")
        assert f1 == f2
        cached.detect("Email b@example.com")
        cached.detect("Email c@example.com")
        cached.clear_cache()
        assert cached.detect("Email a@example.com") == f1

    def test_graceful_degradation_when_ml_fails(self) -> None:
        det = HybridSecretDetector(enable_ml=True, cache_results=False)
        with patch.object(det, "_ml_detect", side_effect=RuntimeError("presidio crash")):
            findings = det.detect("My password is hunter2")
            assert len(findings) == 1
            assert findings[0].entity_type == "PASSWORD"

    def test_from_config_loads_security_yaml_and_fallbacks(self, tmp_path: Path) -> None:
        det = HybridSecretDetector.from_config(REPO_ROOT / "config" / "security.yaml")
        assert det.confidence_threshold == 0.7
        assert det.enable_ml is True
        assert any(f.entity_type == "PASSWORD" for f in det.detect("My password is hunter2"))

        missing = HybridSecretDetector.from_config(tmp_path / "missing.yaml")
        assert missing.confidence_threshold == 0.7

        bad = tmp_path / "bad.yaml"
        bad.write_text("- not-a-mapping\n", encoding="utf-8")
        assert HybridSecretDetector.from_config(bad).confidence_threshold == 0.7

    def test_audit_log_never_exposes_raw_secret_value(
        self,
        detector: HybridSecretDetector,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        secret = "hunter2SecretCanary99"
        with caplog.at_level(logging.INFO):
            findings = detector.detect(f"My password is {secret}")
        assert len(findings) == 1
        assert "hybrid_secret_detection.audit" in caplog.text
        assert secret not in caplog.text

    def test_lazy_load_and_register_custom_recognizer(self) -> None:
        presidio = pytest.importorskip("presidio_analyzer")

        custom = presidio.PatternRecognizer(
            supported_entity="INTERNAL_TOKEN",
            name="InternalTokenRecognizer",
            patterns=[presidio.Pattern("internal", r"\bPVS_INT_[0-9]{8}\b", 0.95)],
        )
        det = HybridSecretDetector(
            entities=[*DEFAULT_ENTITY_TYPES, "INTERNAL_TOKEN"],
            lazy_load=True,
            cache_results=False,
        )
        det.register_recognizer(custom)
        findings = det.detect("Using token PVS_INT_87654321 for replay")
        assert any(f.entity_type == "INTERNAL_TOKEN" for f in findings)

    def test_concurrent_detection_100_requests(self, detector: HybridSecretDetector) -> None:
        samples = [
            f"User {i} email user{i}@example.com password is secret{i:04d}!"
            if i % 2 == 0
            else f"Calculate backlog value score for roadmap item #{i}"
            for i in range(100)
        ]
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(detector.detect, samples))
        elapsed = time.perf_counter() - started
        assert len(results) == 100
        assert all(
            (len(results[i]) >= 2) if i % 2 == 0 else (len(results[i]) == 0)
            for i in range(100)
        )
        assert elapsed < 5.0


@pytest.mark.security
@pytest.mark.benchmark
def test_hybrid_ml_detection_latency(benchmark: Any, detector: HybridSecretDetector) -> None:
    """Hybrid ML path completes well below the 100ms latency SLA."""
    text = "My password is hunter2 and email is test@example.com"
    result = benchmark(detector.detect, text)
    assert len(result) == 2
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 0.10, (
            f"Hybrid ML mean latency {benchmark.stats.stats.mean * 1000:.2f}ms exceeds 100ms"
        )


@pytest.mark.security
@pytest.mark.benchmark
def test_regex_fastpath_latency(benchmark: Any, regex_detector: HybridSecretDetector) -> None:
    """Regex fast-path completes well below the 5ms latency SLA."""
    text = f"API key: {_make_openai_key()}"
    result = benchmark(regex_detector.detect, text)
    assert len(result) == 1
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 0.005, (
            f"Regex fast-path latency {benchmark.stats.stats.mean * 1000:.2f}ms exceeds 5ms"
        )
