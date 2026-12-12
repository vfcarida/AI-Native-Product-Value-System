# Persona Creation Guide (W6-01)

`PersonaManager` manages a library of **50 diverse, zero-PII synthetic customer personas** stored under `src/product_value_system/simulation/personas/`.

## Persona JSON Schema

Every persona template must satisfy `Persona.validate()` and stay strictly under **50 KB** (`MAX_PERSONA_FILE_BYTES`):

```json
{
  "id": "tech_savvy_millennial",
  "name": "Alex Mercer",
  "demographics": {
    "age": 29,
    "gender": "non-binary",
    "location": "San Francisco, US",
    "region": "US",
    "income": "high",
    "education": "Master's degree",
    "occupation": "Staff Platform Engineer"
  },
  "psychographics": {
    "values": ["engineering excellence", "automation", "privacy by design"],
    "goals": ["eliminate toil in CI pipelines", "benchmark developer tools rigorously"],
    "pain_points": ["unpredictable API quotas", "missing keyboard shortcuts"],
    "tech_savviness": "expert",
    "risk_tolerance": "aggressive"
  },
  "behaviors": {
    "decision_style": "analytical",
    "communication_preference": "technical changelogs and CLI flags",
    "usage_patterns": ["power-user terminal and web", "daily API integration"]
  },
  "background": "Alex Mercer is a 29-year-old Staff Platform Engineer based in San Francisco, US...",
  "accessibility_needs": []
}
```

## Library Diversity Benchmarks (50 Personas)

Verified automatically by `tests/unit/simulation/test_persona_manager.py`:

| Dimension | Target | Verified Library Distribution |
| --- | --- | --- |
| Total personas | >= 50 | **50** |
| Age groups (5 decades) | >= 5 per group | **10** each (`18-25`, `26-35`, `36-50`, `51-65`, `65+`; ages 19–76) |
| Income distribution | 20% low / 50% middle / 30% high | **10 low (20%) / 25 middle (50%) / 15 high (30%)** |
| Tech savviness | 30% novice / 50% intermediate / 20% expert | **15 novice (30%) / 25 intermediate (50%) / 10 expert (20%)** |
| Geographic regions | >= 4 regions | **4** (`US`: 14, `Europe`: 14, `Asia`: 12, `South America`: 10) |
| Joint Shannon entropy | > 3.5 bits | **5.5239 bits** |
| Max pairwise similarity | < 0.70 | **0.3043** |
| Accessibility personas | Included | **10 personas** covering screen readers, keyboard-only, low vision, cognitive/dyslexia, motor targets, reduced motion, and color-blind safe UI |

## 10 Representative Personas from the Library

| Persona ID | Age / Region | Occupation | Income / Tech | Risk / Style | Key Lens |
| --- | --- | --- | --- | --- | --- |
| `genz_cs_student` | 20 · US | Computer Science Student | Low · Expert | Aggressive · Impulsive | Free student tier, fast prototypes |
| `young_retail_associate` | 22 · South America | Retail Floor Associate | Low · Novice | Conservative · Intuitive | Plain mobile UX, zero surprise billing |
| `campus_accessibility_advocate` | 23 · US | Accessibility Coordinator | Low · Intermediate | Moderate · Collaborative | Screen reader & keyboard-only WCAG audits |
| `tech_savvy_millennial` | 29 · US | Staff Platform Engineer | High · Expert | Aggressive · Analytical | Composable APIs, CLI speed, privacy |
| `startup_product_manager` | 31 · Europe | B2B Product Manager | High · Intermediate | Moderate · Collaborative | Evidence-based roadmap alignment |
| `pediatric_registered_nurse` | 33 · US | Pediatric Registered Nurse | Middle · Novice | Conservative · Collaborative | Low alert fatigue, quick shift charting |
| `small_bakery_owner` | 42 · Europe | Artisan Bakery Owner | Middle · Novice | Conservative · Intuitive | Simple POS planning, no hidden fees |
| `clinical_research_director` | 44 · Asia | Clinical Trials Director | High · Intermediate | Conservative · Analytical | Citation traceability, HIPAA/GDPR rigor |
| `regional_bank_director` | 58 · US | Regional Retail Banking Director | High · Novice | Conservative · Analytical | Fiduciary trust, stable UI, clear auditability |
| `retired_civil_engineer` | 71 · US | Retired Civil Engineer | Middle · Novice | Conservative · Analytical | Large legible typography, anti-upsell clarity |

## Creating Custom Personas Programmatically

```python
from product_value_system.simulation import PersonaManager

pm = PersonaManager()

# 1. Clone and override an existing template
persona = await pm.create_persona(
    template_name="tech_savvy_millennial",
    age=34,
    location="Berlin, Germany",
    risk_tolerance="conservative",
)

# 2. Generate from a natural-language brief
custom = await pm.create_persona(
    description="45-year-old conservative investor with low tech savviness who uses a screen reader"
)

# 3. Filter library segments
seniors_eu = await pm.list_personas({"age_range": (65, 90), "region": "Europe"})
```

## Authoring Rules

- **Zero PII:** Never copy real user names, emails, phone numbers, or customer records into persona JSON files.
- **Rich Backgrounds:** Keep `background` narratives > 100 characters and anchored in concrete goals and pain points rather than stereotypes.
- **Diversity Checks:** Always re-run `pm.compute_diversity_metrics(await pm.list_personas())` after adding templates to confirm `entropy > 3.5` and `max_pairwise_similarity < 0.70`.
