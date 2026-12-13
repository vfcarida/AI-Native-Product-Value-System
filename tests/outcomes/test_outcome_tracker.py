"""Unit & integration tests for Outcome Definitions, Tracker, Connectors, and SQL Migrations."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from product_value_system.integrations.jira_integration import JiraOutcomeClient
from product_value_system.integrations.mixpanel_integration import MixpanelOutcomeClient
from product_value_system.outcomes import (
    OUTCOME_DEFINITIONS,
    OutcomeDefinition,
    OutcomeDirection,
    OutcomeTaxonomy,
    OutcomeTrackerService,
    OutcomeType,
    get_outcome_definition,
)


class TestOutcomeDefinitions:
    """Validate the 8 canonical AI use-case outcome definitions and taxonomy API."""

    def test_all_8_ai_use_cases_defined_with_valid_metadata(self) -> None:
        assert len(OUTCOME_DEFINITIONS) == 8
        expected_use_cases = {
            "value_chain_strategy",
            "market_positioning",
            "technical_implementation",
            "testing_strategy",
            "user_onboarding_optimization",
            "pricing_packaging_strategy",
            "cloud_finops_architecture",
            "legacy_modernization_plan",
        }
        assert set(OUTCOME_DEFINITIONS.keys()) == expected_use_cases
        for uc, defn in OUTCOME_DEFINITIONS.items():
            assert defn.use_case == uc
            assert defn.measurement_window_days in {30, 60, 90}
            assert len(defn.checkpoint_days) >= 3
            assert defn.unit_value_usd > 0.0

    def test_higher_and_lower_is_better_polarity_math(self) -> None:
        launch = get_outcome_definition("value_chain_strategy")
        assert launch.is_lower_better is False
        assert launch.is_improvement(0.10) is True
        assert launch.is_improvement(-0.05) is False
        assert launch.target_achieved(0.76) is True
        assert launch.target_achieved(0.70) is False
        assert launch.relative_improvement_pct(0.78) == pytest.approx(20.0, abs=0.01)
        assert launch.estimate_business_value_usd(0.10, sample_size=10) == pytest.approx(85_000.0)
        assert launch.estimate_business_value_usd(-0.10, sample_size=10) == 0.0

        defects = get_outcome_definition("testing_strategy")
        assert defects.is_lower_better is True
        assert defects.is_improvement(-1.0) is True
        assert defects.is_improvement(0.5) is False
        assert defects.target_achieved(1.4) is True
        assert defects.target_achieved(1.8) is False
        assert defects.relative_improvement_pct(1.5) == pytest.approx(40.0, abs=0.01)
        assert defects.estimate_business_value_usd(-1.0, sample_size=5) == pytest.approx(60_000.0)

    def test_taxonomy_register_lookup_filter_and_validation_errors(self) -> None:
        tax = OutcomeTaxonomy()
        assert len(tax) == 8
        assert len(tax.by_outcome_type(OutcomeType.PRODUCT_LAUNCH)) == 1
        with pytest.raises(KeyError, match="Unknown AI use case"):
            tax.get("nonexistent_use_case")

        custom = OutcomeDefinition(
            use_case="qa_automation_plan",
            outcome_type=OutcomeType.TESTING_COVERAGE,
            metric_name="unit_test_coverage_pct",
            measurement_method="coverage_percent",
            baseline_value=70.0,
            target_value=90.0,
            measurement_window_days=60,
            attribution_method="did",
            description="Automated test coverage percentage",
            data_source="ci_pipeline",
            success_criteria=">=90% coverage",
            direction=OutcomeDirection.HIGHER_IS_BETTER,
        )
        tax.register(custom)
        assert len(tax) == 9
        assert tax.get("qa_automation_plan").outcome_type is OutcomeType.TESTING_COVERAGE

        with pytest.raises(ValueError, match="Unsupported attribution_method"):
            OutcomeDefinition(
                use_case="bad",
                outcome_type=OutcomeType.PRODUCT_LAUNCH,
                metric_name="m",
                measurement_method="m",
                baseline_value=1.0,
                target_value=2.0,
                measurement_window_days=30,
                attribution_method="invalid_algo",
                description="d",
                data_source="s",
                success_criteria="c",
            )

        with pytest.raises(ValueError, match="measurement_window_days"):
            OutcomeDefinition(
                use_case="bad2",
                outcome_type=OutcomeType.PRODUCT_LAUNCH,
                metric_name="m",
                measurement_method="m",
                baseline_value=1.0,
                target_value=2.0,
                measurement_window_days=0,
                attribution_method="auto",
                description="d",
                data_source="s",
                success_criteria="c",
            )

        with pytest.raises(ValueError, match="use_case must not be empty"):
            OutcomeDefinition(
                use_case="  ",
                outcome_type=OutcomeType.PRODUCT_LAUNCH,
                metric_name="m",
                measurement_method="m",
                baseline_value=None,
                target_value=None,
                measurement_window_days=30,
                attribution_method="auto",
                description="d",
                data_source="s",
                success_criteria="c",
            )

        with pytest.raises(ValueError, match="checkpoint_days"):
            OutcomeDefinition(
                use_case="bad3",
                outcome_type=OutcomeType.PRODUCT_LAUNCH,
                metric_name="m",
                measurement_method="m",
                baseline_value=1.0,
                target_value=2.0,
                measurement_window_days=30,
                attribution_method="auto",
                description="d",
                data_source="s",
                success_criteria="c",
                checkpoint_days=(30, 0),
            )

    @pytest.mark.parametrize("use_case", sorted(OUTCOME_DEFINITIONS.keys()))
    def test_each_canonical_use_case_registers_and_calculates_positive_value(
        self,
        use_case: str,
    ) -> None:
        defn = get_outcome_definition(use_case)
        tracker = OutcomeTrackerService()
        rec = tracker.register_recommendation(f"rec-{use_case}", use_case, "prod-x")
        assert rec.use_case == use_case
        assert len(rec.checkpoints) >= 3
        signed_lift = -0.15 if defn.is_lower_better else 0.15
        assert defn.is_improvement(signed_lift) is True
        assert defn.estimate_business_value_usd(signed_lift, sample_size=4) > 0.0
        assert defn.target_achieved(defn.target_value or 0.0) is True
        assert defn.relative_improvement_pct(defn.target_value or 0.0) > 0.0


class TestOutcomeTrackerService:
    """Validate 30/60/90-day scheduling, measurement capture, SQLite durability, and coverage."""

    def test_register_schedules_30_60_90_day_checkpoints_and_completes(self) -> None:
        tracker = OutcomeTrackerService()
        launch = datetime(2026, 1, 1, tzinfo=UTC)
        rec = tracker.register_recommendation(
            "rec-001",
            "value_chain_strategy",
            "prod-alpha",
            launched_at=launch,
            temperature=0.4,
            prompt="Detailed go-to-market launch strategy",
            context=["market_report", "icp_matrix"],
        )
        assert [cp.window_days for cp in rec.checkpoints] == [30, 60, 90]
        assert rec.status == "tracking"

        # Nothing due on day 15; 1 due on day 31; 3 due on day 95
        assert len(tracker.get_due_checkpoints(as_of=launch + timedelta(days=15))) == 0
        assert len(tracker.get_due_checkpoints(as_of=launch + timedelta(days=31))) == 1
        assert len(tracker.get_due_checkpoints(as_of=launch + timedelta(days=95))) == 3

        for day, val in ((30, 0.70), (60, 0.74), (90, 0.79)):
            tracker.record_measurement(
                "rec-001",
                val,
                window_days=day,
                measured_at=launch + timedelta(days=day),
            )
        assert rec.status == "completed"
        assert tracker.get_due_checkpoints(as_of=launch + timedelta(days=120)) == []

        cov = tracker.get_tracking_coverage()
        assert cov["total_recommendations"] == 1
        assert cov["tracking_coverage_rate"] == 1.0
        assert cov["measured_recommendations"] == 1
        assert cov["total_measurements"] == 3

        df = tracker.export_measurements_dataframe(use_case="value_chain_strategy")
        assert len(df) == 3
        assert list(df["window_days"]) == [30, 60, 90]

    def test_sqlite_persistence_and_attribution_storage(self, tmp_path: Path) -> None:
        db_file = tmp_path / "outcomes.sqlite"
        tracker = OutcomeTrackerService(db_path=db_file)
        launch = datetime(2026, 2, 1, tzinfo=UTC)
        tracker.register_recommendation(
            "rec-sql-1",
            "market_positioning",
            "prod-beta",
            launched_at=launch,
        )
        tracker.record_measurement("rec-sql-1", 0.34, window_days=30, covariates={"segment": "smb"})

        rng = np.random.default_rng(7)
        n = 40
        did_df = pd.DataFrame(
            {
                "outcome_type": ["feature_adoption"] * (4 * n),
                "used_ai_recommendation": [True] * (2 * n) + [False] * (2 * n),
                "period": ["pre"] * n + ["post"] * n + ["pre"] * n + ["post"] * n,
                "outcome_value": np.concatenate(
                    [
                        rng.normal(0.20, 0.03, n),
                        rng.normal(0.35, 0.03, n),
                        rng.normal(0.20, 0.03, n),
                        rng.normal(0.22, 0.03, n),
                    ]
                ),
            }
        )
        attr = tracker.evaluate_attribution("rec-sql-1", did_df)
        assert attr.attribution_method == "difference_in_differences"
        assert attr.treatment_effect == pytest.approx(0.13, abs=0.03)
        assert tracker.get_attributed_values_usd()["rec-sql-1"] > 0.0
        assert db_file.exists() and db_file.stat().st_size > 0

        with pytest.raises(KeyError, match="Unknown recommendation_id"):
            tracker.get_recommendation("missing-rec")


class TestJiraAndMixpanelConnectors:
    """Verify async Jira & Mixpanel connectors with deterministic httpx.MockTransport."""

    @pytest.mark.asyncio
    async def test_jira_outcome_client_velocity_launch_and_defects(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            jql = request.url.params.get("jql", "")
            if "issuetype = Bug" in jql:
                return httpx.Response(
                    200,
                    json={"issues": [{"id": "1"}, {"id": "2"}, {"id": "3"}]},
                )
            if "statusCategory = Done" in jql:
                return httpx.Response(
                    200,
                    json={
                        "issues": [
                            {"fields": {"customfield_10016": 8}},
                            {"fields": {"customfield_10016": 13}},
                            {"fields": {"customfield_10016": 5}},
                            {"fields": {"customfield_10016": 21}},
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "issues": [
                        {"fields": {"status": {"statusCategory": {"key": "done"}}}},
                        {"fields": {"status": {"statusCategory": {"key": "done"}}}},
                        {"fields": {"status": {"statusCategory": {"key": "done"}}}},
                        {"fields": {"status": {"statusCategory": {"key": "indeterminate"}}}},
                    ]
                },
            )

        client = JiraOutcomeClient(
            api_token="mock-token-value",
            transport=httpx.MockTransport(handler),
        )
        tracker = OutcomeTrackerService()
        tracker.register_recommendation("rec-vel", "technical_implementation", "prod-1")
        tracker.register_recommendation("rec-def", "testing_strategy", "prod-1")
        tracker.register_recommendation("rec-lch", "value_chain_strategy", "prod-1")

        try:
            m_vel = await tracker.collect_from_jira("rec-vel", client, "PVS", window_days=60)
            m_def = await tracker.collect_from_jira(
                "rec-def", client, "PVS", window_days=90, kloc_delivered=2.5
            )
            m_lch = await tracker.collect_from_jira("rec-lch", client, "PVS", window_days=90)
        finally:
            await client.close()

        assert m_vel.metric_value == pytest.approx(47.0 / 4.0, abs=0.01)
        assert m_def.metric_value == pytest.approx(3.0 / 2.5, abs=0.01)
        assert m_lch.metric_value == pytest.approx(0.75, abs=0.01)

        with pytest.raises(ValueError, match="Unsafe Jira project key"):
            JiraOutcomeClient._validate_project_key("PVS; DROP TABLE")

    @pytest.mark.asyncio
    async def test_mixpanel_outcome_client_adoption_retention_and_pii_scrub(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/query/retention":
                return httpx.Response(
                    200,
                    json={
                        "2026-01-01": {"first": 200, "counts": [200, 140, 104]},
                        "2026-01-08": {"first": 100, "counts": [100, 70, 52]},
                    },
                )
            ev = request.url.params.get("event", "")
            if "feature_adopted" in ev:
                return httpx.Response(
                    200,
                    json={"data": {"values": {"feature_adopted": {"2026-01-01": 340}}}},
                )
            return httpx.Response(
                200,
                json={"data": {"values": {"app_session": {"2026-01-01": 1000}}}},
            )

        client = MixpanelOutcomeClient(
            project_id="proj-99",
            service_account_secret="mock-secret-value",
            transport=httpx.MockTransport(handler),
        )
        tracker = OutcomeTrackerService()
        tracker.register_recommendation("rec-adp", "market_positioning", "prod-1")
        tracker.register_recommendation("rec-ret", "user_onboarding_optimization", "prod-1")

        try:
            m_adp = await tracker.collect_from_mixpanel(
                "rec-adp", client, feature_event="feature_adopted", window_days=30
            )
            m_ret = await tracker.collect_from_mixpanel("rec-ret", client, window_days=30)
            sanitized = client.sanitize_outcome_event(
                {"note": "Contact user@example.com or +1 555-234-5678", "score": 0.9}
            )
        finally:
            await client.close()

        assert m_adp.metric_value == pytest.approx(0.34, abs=0.001)
        assert m_ret.metric_value == pytest.approx(156.0 / 300.0, abs=0.001)
        assert "[REDACTED_EMAIL]" in sanitized["note"]
        assert "[REDACTED_PHONE]" in sanitized["note"]
        assert sanitized["score"] == 0.9

        with pytest.raises(ValueError, match="Invalid Mixpanel event name"):
            MixpanelOutcomeClient._validate_event_name("bad$(event)")


class TestOutcomeDatabaseMigrations:
    """Validate PostgreSQL DDL migration schemas in deploy/ and migrations/postgres/."""

    @pytest.mark.parametrize(
        "migration_path",
        [
            Path("deploy/migrations/008_create_outcome_tables.sql"),
            Path("migrations/postgres/009_create_outcome_tables.sql"),
        ],
    )
    def test_outcome_migration_sql_contains_all_required_tables_and_guards(
        self,
        migration_path: Path,
    ) -> None:
        sql = migration_path.read_text(encoding="utf-8")
        assert "BEGIN;" in sql and "COMMIT;" in sql
        for table_name in (
            "outcome_definitions",
            "ai_recommendations",
            "outcome_checkpoints",
            "outcome_measurements",
            "outcome_attributions",
            "learning_loop_feedback",
            "learning_config_updates",
        ):
            assert f"CREATE TABLE IF NOT EXISTS {table_name}" in sql
        assert "FOREIGN KEY (recommendation_id)" in sql
        assert "CREATE INDEX IF NOT EXISTS" in sql
        # Confirm JSON payload serializability of exported definitions against schema columns
        sample = json.dumps(
            {k: v.metric_name for k, v in OUTCOME_DEFINITIONS.items()}
        )
        assert "product_launch_success_rate" in sample
