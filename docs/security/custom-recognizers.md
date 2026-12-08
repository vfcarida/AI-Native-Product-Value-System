# Custom Presidio Recognizers Development Guide (W1-02)

This guide explains how to author, register, and test custom **Microsoft Presidio** `PatternRecognizer` classes for organization-specific credentials, internal tokens, and domain PII/PHI.

## 1. Built-In Custom Recognizers (`src/product_value_system/security/recognizers/`)

| Module | Class | Supported Entity | Typical Formats |
|---|---|---|---|
| `openai_recognizer.py` | `OpenAIRecognizer` | `OPENAI_API_KEY` | `sk-proj-...`, `sk-svcacct-...`, `sk-admin-...`, legacy `sk-...`, `org-...` |
| `anthropic_recognizer.py` | `AnthropicRecognizer` | `ANTHROPIC_API_KEY` | `sk-ant-api03-...`, `sk-ant-...` |
| `aws_recognizer.py` | `AWSRecognizer` | `AWS_CREDENTIALS` | `AKIA...`, `ASIA...`, contextual `aws_secret_access_key=...` |
| `github_recognizer.py` | `GitHubRecognizer` | `GITHUB_TOKEN` | `gh[pousr]_...`, `github_pat_...` |
| `github_recognizer.py` | `ProviderAPIKeyRecognizer` | `API_KEY` | Stripe `sk_live_`/`sk_test_`/`rk_live_`, Slack `xox...`, GCP `AIza...`, `api_key=...` |
| `github_recognizer.py` | `ContextualPasswordRecognizer` | `PASSWORD` | Natural-language (`"My password is ..."`) & `password=...` |
| `github_recognizer.py` | `ContextualSSNRecognizer` | `US_SSN` | Dashed (`123-45-6789`) & contextual spaced (`SSN: 123 45 6789`) |
| `github_recognizer.py` | `ContextualCreditCardRecognizer` | `CREDIT_CARD` | Dashed/spaced/contiguous PANs (Luhn-checked when uncontextualized) |
| `github_recognizer.py` | `PrivateKeyAndBearerRecognizer` | `PRIVATE_KEY` | PEM RSA/EC/DSA/OpenSSH headers |
| `github_recognizer.py` | `BearerTokenRecognizer` | `BEARER_TOKEN` | HTTP `Bearer <token>` & compact JWTs (`eyJ...`) |

## 2. Creating a New Custom Recognizer

```python
from presidio_analyzer import Pattern, PatternRecognizer

class InternalServiceTokenRecognizer(PatternRecognizer):
    """Detect internal PVS service-to-service tokens."""

    PATTERNS = [
        Pattern(
            name="pvs_internal_token",
            regex=r"\bPVS_SVC_[A-Z0-9]{24}\b",
            score=0.95,
        ),
    ]

    def __init__(self, *, supported_language: str = "en") -> None:
        super().__init__(
            supported_entity="PVS_SERVICE_TOKEN",
            name="InternalServiceTokenRecognizer",
            patterns=self.PATTERNS,
            context=["pvs", "service", "token", "auth"],
            supported_language=supported_language,
        )
```

## 3. Registering at Runtime

```python
from product_value_system.security.hybrid_secret_detector import (
    DEFAULT_ENTITY_TYPES,
    HybridSecretDetector,
)

detector = HybridSecretDetector(
    entities=[*DEFAULT_ENTITY_TYPES, "PVS_SERVICE_TOKEN"],
    confidence_threshold=0.7,
)
detector.register_recognizer(InternalServiceTokenRecognizer())
```

## 4. Safety & Performance Guidelines
- Use **linear-time regular expressions** (avoid nested quantifiers such as `(a+)+` that cause ReDoS).
- Scope inline flags in Python 3.12 with `(?i:...)` rather than mid-pattern `(?i)`.
- Always set `context=[...]` words so Presidio's `LemmaContextAwareEnhancer` boosts ambiguous patterns only when relevant terms appear nearby.
- Never commit real credentials inside unit tests; assemble realistic-length synthetic tokens dynamically in tests (see `tests/security/test_custom_recognizers.py`).

## Related Documentation
- [Secret Detection Architecture](secret-detection.md)
- [Adversarial Prompt Injection Testing](prompt-injection-testing.md)
