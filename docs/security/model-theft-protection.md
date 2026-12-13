# Model Theft & Extraction Protection Guide — OWASP LLM10 (`SEC-010`)

> **Package**: `product_value_system.security.model_theft`

---

## 1. Threat Model

Adversaries attempt to steal proprietary model behavior, system prompts, or distillation datasets via prediction APIs (Tramèr et al., 2016; Knockoff Nets):
- High-volume systematic API scraping
- Decision-boundary probing (minor iterative prompt perturbations, `maximum`/`minimum`/`null` edge inputs)
- Automated high-QPS bot bursts with low lexical diversity
- Unauthorized redistribution or distillation of model outputs

---

## 2. Controls Implemented

| Class | File | Capabilities |
| :--- | :--- | :--- |
| `ExtractionDetector` | `model_theft/extraction_detector.py` | Time-windowed volume anomalies, pairwise character-bigram Jaccard exploration detection, variation/boundary/adversarial probe patterns, single-query flooding checks, graduated actions (`allow` → `rate_limit_moderate` → `rate_limit_severe` → `blocked`) |
| `QueryPatternAnalyzer` | `model_theft/query_analyzer.py` | Per-user/IP sliding-window rate limiter, character Shannon entropy, lexical diversity ratio, and burst inter-arrival QPS anomaly scoring |
| `ModelWatermarker` | `model_theft/watermarking.py` | Invisible zero-width Unicode + HMAC-SHA256 provenance watermarking (`embed_watermark`, `verify_watermark`, `strip_watermark`) for forensic attribution of leaked/distilled outputs |

---

## 3. Usage & Runbook

```python
from product_value_system.security.model_theft import (
    ExtractionDetector,
    ModelWatermarker,
)

detector = ExtractionDetector(window_hours=1, volume_threshold=1000)
verdict = detector.analyze_query(user_id="tenant-42", query=user_prompt)
if verdict["action"] == "blocked":
    raise PermissionError(f"Blocked suspected model extraction: {verdict['indicators']}")

watermarker = ModelWatermarker(secret_key=signing_secret)
wm_text, payload = watermarker.embed_watermark(
    model_response, model_id="pvs-advisor-v4", tenant_id="tenant-42"
)
```

**Incident Response Runbook**:
1. Review `detector.alert_history` for `indicators` (`high_volume`, `systematic_exploration`, `boundary_testing`).
2. Keep suspicious identities blocked (`blocked_users`) until credential/API-key rotation is confirmed; restore legitimate accounts via `detector.unblock_user(user_id)`.
3. Run `watermarker.verify_watermark()` on suspected leaked outputs to establish tenant/model attribution.
