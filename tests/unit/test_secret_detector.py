"""Unit tests for legacy SecretDetector deprecation warning and facade compatibility (W1-02)."""

from __future__ import annotations

import warnings

import pytest

from product_value_system.security import (
    ISecretDetector,
    PresidioHybridSecretDetector,
    SecretDetector,
)
from product_value_system.security.secret_detector import detect_secrets, reset_detector_cache


@pytest.mark.unit
def test_deprecated_secret_detector_warning() -> None:
    """Instantiating legacy SecretDetector emits exactly one DeprecationWarning (AC8)."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        detector = SecretDetector()

    dep_warnings = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert len(dep_warnings) == 1
    assert "SecretDetector is deprecated" in str(dep_warnings[0].message)
    dummy_aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    assert detector.contains_secrets(f"aws_access_key_id={dummy_aws_key}") is True


@pytest.mark.unit
def test_presidio_hybrid_export_and_facade() -> None:
    """Security package exports ISecretDetector & PresidioHybridSecretDetector cleanly."""
    det = PresidioHybridSecretDetector(enable_ml=False)
    assert isinstance(det, ISecretDetector)
    assert len(det.detect("Contact admin@example.com")) == 1

    reset_detector_cache()
    dummy_aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    findings = detect_secrets(f"aws_access_key_id={dummy_aws_key}", use_ml=False)
    assert len(findings) >= 1
