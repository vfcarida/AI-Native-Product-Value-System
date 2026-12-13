# Misinformation & Hallucination Mitigation Guide — OWASP LLM09 (`SEC-005`)

> **Package**: `product_value_system.security.misinformation`

---

## 1. Threat Model

LLMs frequently produce fluent, high-confidence falsehoods (overconfident probabilities, fabricated citations, ungrounded statistics, or self-contradictions) that erode user trust and cause faulty product decisions.

---

## 2. Controls Implemented

| Class | File | Capabilities |
| :--- | :--- | :--- |
| `ConfidenceCalibrator` | `misinformation/confidence_calibrator.py` | Logit temperature scaling, linguistic uncertainty & hedging detection, factual claim density scoring, generation-parameter (`temperature`, `top_p`) adjustment, and hallucination penalty |
| `HallucinationDetector` | `misinformation/hallucination_detector.py` | Self-contradiction pair detection, vague attribution flags, placeholder/fabricated citation URL detection, source lexical groundedness, and ungrounded numerical claim extraction |
| `FactCheckClient` & `MisinformationGuard` | `misinformation/fact_checker.py` | Atomic sentence claim extraction, offline source attribution verification (`$0`) + optional async external fact-check API hook, combined `approve`/`review` gate |

---

## 3. Usage & Runbook

```python
import asyncio
from product_value_system.security.misinformation import MisinformationGuard

async def main() -> None:
    guard = MisinformationGuard(confidence_threshold=0.75)
    report = await guard.verify_output(
        text="PostgreSQL enforces Row-Level Security policies per tenant.",
        confidence=0.92,
        sources=["PostgreSQL Row-Level Security isolates multi-tenant rows by policy."],
        metadata={"temperature": 0.2},
    )
    print(report["recommendation"], report["calibrated_confidence"])

asyncio.run(main())
```

**Verification Workflow**:
- **`HIGH_CONFIDENCE` (`>= 0.80`) + verified claims**: Auto-approve.
- **`MEDIUM_CONFIDENCE` (`0.45–0.79`)**: Surface citations and disclaimer badge in UI.
- **`LOW_CONFIDENCE` (`< 0.45`) or `is_hallucinated=True`**: Route to human review or trigger retrieval-augmented regeneration at lower temperature (`<= 0.2`).
