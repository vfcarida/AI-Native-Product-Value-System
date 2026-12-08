"""Unit tests for custom Microsoft Presidio recognizers (W1-02)."""

from __future__ import annotations

import pytest

from product_value_system.security.recognizers import (
    PRESIDIO_RECOGNIZERS_AVAILABLE,
    AnthropicRecognizer,
    AWSRecognizer,
    BearerTokenRecognizer,
    ContextualCreditCardRecognizer,
    ContextualPasswordRecognizer,
    ContextualSSNRecognizer,
    GitHubRecognizer,
    OpenAIRecognizer,
    PrivateKeyAndBearerRecognizer,
    ProviderAPIKeyRecognizer,
    build_custom_recognizers,
)

pytestmark = [
    pytest.mark.security,
    pytest.mark.skipif(
        not PRESIDIO_RECOGNIZERS_AVAILABLE,
        reason="presidio-analyzer not installed",
    ),
]


def test_build_custom_recognizers_returns_full_set() -> None:
    recognizers = build_custom_recognizers()
    assert len(recognizers) == 10
    entities = {r.supported_entities[0] for r in recognizers}
    assert {
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AWS_CREDENTIALS",
        "GITHUB_TOKEN",
        "API_KEY",
        "PASSWORD",
        "US_SSN",
        "CREDIT_CARD",
        "PRIVATE_KEY",
        "BEARER_TOKEN",
    }.issubset(entities)


def test_openai_recognizer_patterns() -> None:
    rec = OpenAIRecognizer()
    sample_48 = "sk-" + "aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2yZ3aB4cD5eF6"
    sample_proj = "sk-proj-" + "aB1cD2eF3gH4iJ5kL6mN7oP8"
    sample_org = "org-" + "a1B2c3D4e5F6g7H8i9J0k1L2"

    for token in (sample_48, sample_proj, sample_org):
        res = rec.analyze(token, entities=["OPENAI_API_KEY"])
        assert len(res) >= 1 and max(r.score for r in res) >= 0.88

    # Must not claim Anthropic keys
    assert rec.analyze("sk-ant-" + "AbCdEf123456789012345678", entities=["OPENAI_API_KEY"]) == []


def test_anthropic_recognizer_patterns() -> None:
    rec = AnthropicRecognizer()
    # Full 95-char api03 format constructed dynamically
    key_api03 = "sk-ant-" + "api03-" + ("aB1cD2eF3gH4iJ5kL6_" * 5)
    key_std = "sk-ant-" + "xY9zW8vU7tS6rQ5pO4nM3lK2"
    for key in (key_api03, key_std):
        res = rec.analyze(key, entities=["ANTHROPIC_API_KEY"])
        assert len(res) >= 1 and max(r.score for r in res) >= 0.95


def test_aws_recognizer_patterns() -> None:
    rec = AWSRecognizer()
    assert len(rec.analyze("AKIAIOSFODNN7EXAMPLE", entities=["AWS_CREDENTIALS"])) == 1
    assert len(rec.analyze("ASIAIOSFODNN7EXAMPLE", entities=["AWS_CREDENTIALS"])) == 1
    secret_line = "aws_secret_access_key=" + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYzEXAMPLE99"
    assert len(rec.analyze(secret_line, entities=["AWS_CREDENTIALS"])) == 1


def test_github_and_provider_recognizers() -> None:
    gh = GitHubRecognizer()
    ghp = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    pat = "github_pat_" + "11ABCDEFG0123456789_xyzABC987654321"
    assert len(gh.analyze(ghp, entities=["GITHUB_TOKEN"])) == 1
    assert len(gh.analyze(pat, entities=["GITHUB_TOKEN"])) == 1

    prov = ProviderAPIKeyRecognizer()
    stripe = "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    slack = "xoxb-" + "123456789012-abcDEF987654"
    gcp = "AIza" + "SyDaB3cD4eF5gH6iJ7kL8mN9oP0qR1sT2uV"
    for tok in (stripe, slack, gcp, "api_key=abcdef1234567890ghij"):
        assert len(prov.analyze(tok, entities=["API_KEY"])) >= 1


def test_contextual_pii_and_crypto_recognizers() -> None:
    pw = ContextualPasswordRecognizer()
    assert len(pw.analyze("My password is hunter2", entities=["PASSWORD"])) == 1
    assert pw.analyze("The password is encrypted properly", entities=["PASSWORD"]) == []

    ssn = ContextualSSNRecognizer()
    assert len(ssn.analyze("SSN: 123 45 6789", entities=["US_SSN"])) == 1
    assert len(ssn.analyze("123-45-6789", entities=["US_SSN"])) == 1

    cc = ContextualCreditCardRecognizer()
    assert len(cc.analyze("Credit card: 4532-1234-5678-9010", entities=["CREDIT_CARD"])) >= 1

    pk = PrivateKeyAndBearerRecognizer()
    assert len(pk.analyze("-----BEGIN EC PRIVATE KEY-----", entities=["PRIVATE_KEY"])) == 1

    bt = BearerTokenRecognizer()
    assert len(bt.analyze("Bearer abcdefghijklmnopqrstuvwx", entities=["BEARER_TOKEN"])) == 1
