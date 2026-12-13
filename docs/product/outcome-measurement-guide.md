# Outcome Measurement System Guide (W7-03 / CAP-003)

> Connects AI recommendations to measurable post-launch business outcomes across 30/60/90-day windows, closing the blindspot between *outputs generated* and *real business impact*.

## 1. Architecture Overview

```mermaid
flowchart LR
    Rec["AI Recommendation<br/>(8 Product Value Use Cases)"] --> Tracker["OutcomeTrackerService<br/>(30/60/90d Checkpoints + SQLite/Postgres)"]
    Jira["JiraOutcomeClient<br/>(Velocity, Readiness, Defects)"] --> Tracker
    Mixpanel["MixpanelOutcomeClient<br/>(Adoption, Retention, Funnels)"] --> Tracker
    Tracker --> Causal["CausalAttributionModel<br/>(PSM / DiD / RDD / ITS)"]
    Causal --> Loop["LearningLoopSystem<br/>(<7-Day Feedback Cycle)"]
    Causal --> Dash["OutcomeImpactDashboard<br/>(ROI + Prometheus + Grafana v39)"]
    Loop --> Config["Learned Prompt, Context,<br/>Temperature & Model Profiles"]
    Config --> Rec
```

## 2. Canonical Outcome Taxonomy (8 AI Use Cases)

Defined in `src/product_value_system/outcomes/outcome_definitions.py` (`OUTCOME_DEFINITIONS`):

| AI Use Case | Outcome Type | Primary Metric | Polarity | Baseline → Target | Window | Default Method |
|---|---|---|---|---|---|---|
| `value_chain_strategy` | `product_launch` | `product_launch_success_rate` | Higher is better | `0.65 → 0.75` | 90d | `propensity_score_matching` |
| `market_positioning` | `feature_adoption` | `feature_adoption_rate_7d` | Higher is better | `0.20 → 0.30` | 30d | `difference_in_differences` |
| `technical_implementation` | `time_to_market` | `implementation_velocity` | Higher is better | `35.0 → 45.0` | 60d | `regression_discontinuity` |
| `testing_strategy` | `quality_improvement` | `production_defect_rate` | **Lower is better** | `2.5 → 1.5` | 90d | `interrupted_time_series` |
| `user_onboarding_optimization` | `user_retention` | `day_30_user_retention_rate` | Higher is better | `0.38 → 0.48` | 30d | `difference_in_differences` |
| `pricing_packaging_strategy` | `revenue_impact` | `net_revenue_expansion_pct` | Higher is better | `0.08 → 0.14` | 90d | `propensity_score_matching` |
| `cloud_finops_architecture` | `cost_reduction` | `infra_cost_per_1k_requests_usd` | **Lower is better** | `0.42 → 0.28` | 60d | `interrupted_time_series` |
| `legacy_modernization_plan` | `technical_debt_reduction` | `change_failure_rate` | **Lower is better** | `0.18 → 0.09` | 90d | `regression_discontinuity` |

## 3. End-to-End Tracking Workflow

```python
from product_value_system.outcomes import LearningLoopSystem, OutcomeTrackerService
from product_value_system.analytics import OutcomeImpactDashboard

tracker = OutcomeTrackerService(db_path="data/outcomes.sqlite")
loop = LearningLoopSystem()

# 1. Register AI recommendation (automatically schedules 30/60/90d checkpoints)
rec = tracker.register_recommendation(
    recommendation_id="rec-gtm-2026-01",
    use_case="value_chain_strategy",
    product_id="checkout-v2",
    model_name="claude-3-5-sonnet",
    temperature=0.35,
    prompt=prompt_text,
    context=retrieved_docs,
    output=generated_strategy,
)

# 2. Collect post-launch metrics (manual, JiraOutcomeClient, or MixpanelOutcomeClient)
tracker.record_measurement("rec-gtm-2026-01", 0.78, window_days=90)

# 3. Estimate causal lift & business value
attribution = tracker.evaluate_attribution("rec-gtm-2026-01", cohort_df)

# 4. Feed back into LearningLoopSystem (<7d cycle SLA)
feedback = loop.ingest_outcome_feedback(attribution, rec.to_recommendation_data())

# 5. Inspect executive ROI and emit Prometheus metrics
dashboard = OutcomeImpactDashboard(tracker, loop, system_cost_usd=180_000.0)
snapshot = dashboard.build_snapshot()
prom_metrics = dashboard.render_prometheus_metrics()
```

## 4. Database Schema & Migrations

Idempotent PostgreSQL 14+ DDL migrations are shipped at:
- `deploy/migrations/008_create_outcome_tables.sql`
- `migrations/postgres/009_create_outcome_tables.sql`

Tables provisioned: `outcome_definitions`, `ai_recommendations`, `outcome_checkpoints`, `outcome_measurements`, `outcome_attributions`, `learning_loop_feedback`, and `learning_config_updates`.

## 5. Impact Dashboard & Grafana Provisioning

A Grafana v39 JSON dashboard is provisioned at `monitoring/grafana/dashboards/outcomes_roi.json` (`uid: pvs-outcomes-roi`) tracking:
- `pvs_outcome_attributed_value_usd` (Causally Attributed Business Value USD)
- `pvs_outcome_roi_multiple` (ROI Multiple = Attributed Value / System Cost)
- `pvs_outcome_attribution_confidence_avg` (Target `>= 70%`)
- `pvs_learning_loop_cycle_days` (Target `< 7d`)
- `pvs_outcome_use_case_success_rate{use_case}` and `pvs_learning_loop_improvements_total`

## 6. External Connectors

- **Jira (`JiraOutcomeClient`)**: `src/product_value_system/integrations/jira_integration.py` — pulls sprint story points velocity, launch epic completeness, and production defect rates via Jira REST API v3 using Vault/env secret resolution (`JIRA_API_TOKEN`).
- **Mixpanel (`MixpanelOutcomeClient`)**: `src/product_value_system/integrations/mixpanel_integration.py` — pulls daily event counts, 7-day feature adoption rates, and 30-day birth-cohort retention via Mixpanel Query API with automatic email/phone PII redaction.
