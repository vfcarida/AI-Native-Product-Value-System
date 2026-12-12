"""Unit tests for ExperimentDesignFramework and MLflowExperimentTracker (W6-02)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from product_value_system.experiment.bandit_allocator import BanditAllocator
from product_value_system.experiment.design_framework import (
    DesignValidation,
    ExperimentDesign,
    ExperimentDesignFramework,
)
from product_value_system.experiment.mlflow_tracker import MLflowExperimentTracker
from product_value_system.experiment.stratified_sampler import StratifiedSampler, StratumDefinition


class _FakeMLflowClient:
    def __init__(self, *, fail_connect: bool = False, fail_write: bool = False) -> None:
        self.fail_connect = fail_connect
        self.fail_write = fail_write
        self.tracking_uri: str | None = None
        self.experiment_name: str | None = None
        self.params: dict[str, str] = {}
        self.metrics: dict[str, float] = {}
        self.artifacts: list[str] = []
        self.tags: dict[str, str] = {}

    def set_tracking_uri(self, uri: str) -> None:
        if self.fail_connect:
            raise ConnectionError("mlflow server unreachable")
        self.tracking_uri = uri

    def set_experiment(self, name: str) -> None:
        self.experiment_name = name

    @contextmanager
    def start_run(self, run_name: str = "") -> Any:
        if self.fail_write:
            raise RuntimeError("transient network write failure")
        yield run_name

    def set_tags(self, tags: dict[str, str]) -> None:
        self.tags.update(tags)

    def log_param(self, key: str, value: str) -> None:
        self.params[key] = value

    def log_metric(self, key: str, value: float) -> None:
        self.metrics[key] = value

    def log_artifact(self, path: str) -> None:
        self.artifacts.append(path)


class TestExperimentDesignFramework:
    def test_design_experiment_infers_proportion_vs_continuous_and_validates(self) -> None:
        fw = ExperimentDesignFramework()
        prop_design = fw.design_experiment(
            hypothesis="New onboarding lifts conversion rate by 5pp",
            variants=["control", "treatment"],
            expected_effect_size=0.05,
            baseline_rate=0.20,
            metrics=["conversion_rate"],
            stratification=[StratumDefinition("seg", "segment")],
            duration_days=14,
        )
        assert prop_design.test_type == "z_test_proportions"
        assert prop_design.sample_size_per_group >= 1000
        val = fw.validate_design(prop_design)
        assert isinstance(val, DesignValidation)
        assert val.is_valid is True
        assert val.warnings == []

        cont_design = fw.design_experiment(
            hypothesis="Faster caching reduces latency",
            variants=["control", "cached"],
            expected_effect_size=0.50,
            metrics=["latency_ms"],
            duration_days=14,
        )
        assert cont_design.test_type == "t_test"
        assert 60 <= cont_design.sample_size_per_group <= 68

    def test_validate_design_flags_all_four_pitfalls(self) -> None:
        fw = ExperimentDesignFramework()
        bad = ExperimentDesign(
            id="exp-bad",
            hypothesis="Risky test",
            variants=["control", "variant"],
            allocation_strategy="fixed",
            allocation_proportions={"control": 0.80, "variant": 0.20},
            stratification=None,
            sample_size_per_group=50,
            duration_days=3,
            metrics=["revenue"],
            guardrail_metrics=[],
            alpha=0.05,
            power=0.55,
            effect_size=0.20,
        )
        val = fw.validate_design(bad)
        assert val.is_valid is False
        joined = " ".join(val.warnings).lower()
        assert "underpowered" in joined
        assert "imbalanced" in joined
        assert "short experiment duration" in joined
        assert "guardrail_metrics" in joined
        assert len(val.recommendations) >= 4
        assert val.to_dict()["is_valid"] is False

    def test_validate_design_catches_allocation_sum_and_key_mismatch_and_underpowered_n(
        self,
    ) -> None:
        fw = ExperimentDesignFramework()
        bad = ExperimentDesign(
            id="exp-mismatch",
            hypothesis="Check mismatches",
            variants=["control", "v1"],
            allocation_strategy="fixed",
            allocation_proportions={"control": 0.50, "wrong_arm": 0.30},
            stratification=[StratumDefinition("s", "segment")],
            sample_size_per_group=20,
            duration_days=10,
            metrics=["revenue"],
            guardrail_metrics=["error_rate"],
            alpha=0.05,
            power=0.80,
            effect_size=0.20,
            allocation_justification="canary ramp",
        )
        val = fw.validate_design(bad)
        assert val.is_valid is False
        assert any("keys do not match" in w for w in val.warnings)
        assert any("sum to 1.0" in w for w in val.warnings)
        assert any("achieves only" in w for w in val.warnings)
        assert any("7-day multiples" in r for r in val.recommendations)

    def test_yaml_json_roundtrip_and_from_config_and_slo_guardrails(self) -> None:
        fw = ExperimentDesignFramework.from_config()
        design = fw.design_experiment(
            hypothesis="YAML serialization test",
            variants=["control", "v_a", "v_b"],
            expected_effect_size=0.40,
            metrics=["engagement_score"],
            stratification=[StratumDefinition("region", "region")],
            allocation_strategy="thompson_sampling",
            duration_days=14,
        )
        yaml_str = fw.to_yaml(design)
        rebuilt = fw.from_yaml(yaml_str)
        assert rebuilt.id == design.id
        assert rebuilt.variants == ["control", "v_a", "v_b"]
        assert rebuilt.stratification is not None and rebuilt.stratification[0].name == "region"
        assert design.id in fw.to_json(design)

        slos = fw.load_monitoring_guardrails()
        assert len(slos) >= 10
        fallback_slos = fw.load_monitoring_guardrails(Path("nonexistent_slo.yaml"))
        assert "error_rate" in fallback_slos

        with pytest.raises(ValueError):
            fw.from_yaml("- not-a-mapping")

    def test_design_input_errors_and_helpers(self) -> None:
        fw = ExperimentDesignFramework()
        with pytest.raises(ValueError):
            fw.design_experiment("", ["a", "b"], 0.3, ["m"])
        with pytest.raises(ValueError):
            fw.design_experiment("h", ["a"], 0.3, ["m"])
        with pytest.raises(ValueError):
            fw.design_experiment("h", ["a", "b"], 0.3, [])

        design = fw.design_experiment(
            hypothesis="Adaptive rollout",
            variants=["control", "v1"],
            expected_effect_size=0.40,
            metrics=["revenue"],
            stratification=[StratumDefinition("seg", "segment")],
            allocation_strategy="ucb1",
        )
        bandit = fw.build_allocator(design, seed=1)
        assert bandit.algorithm == "ucb1"
        df = pd.DataFrame({"segment": ["a"] * 40 + ["b"] * 40})
        t, c, plan = fw.sample_population(design, df, seed=1)
        assert len(t) == 40 and len(c) == 40 and plan.is_balanced is True


class TestMLflowExperimentTracker:
    def test_local_fallback_logs_design_results_sampling_bandit_and_html_report(
        self,
        tmp_path: Path,
    ) -> None:
        fw = ExperimentDesignFramework()
        design = fw.design_experiment(
            hypothesis="Local fallback full logging test",
            variants=["control", "variant"],
            expected_effect_size=0.50,
            metrics=["revenue"],
            stratification=[StratumDefinition("seg", "segment")],
        )
        df = pd.DataFrame({"segment": ["new"] * 50 + ["existing"] * 50})
        _, _, plan = StratifiedSampler().sample(df, design.stratification or [], seed=42)
        bandit = BanditAllocator(arm_ids=["control", "variant"], seed=1)
        bandit.update("variant", 1.0)

        tracker = MLflowExperimentTracker(
            tracking_uri="local",
            experiment_name="product_experiments_unit_local",
            local_fallback_dir=tmp_path,
            async_logging=True,
        )
        try:
            tracker.log_design(design)
            tracker.log_results({"p_value": 0.012, "effect_size": 0.45})
            plan_file = tracker.log_sampling_plan(plan)
            tracker.log_bandit_state(bandit.get_state())
            html_file = tracker.generate_html_report(
                design, {"p_value": 0.012, "winner": "variant"}
            )
            events = tracker.read_local_events()
        finally:
            tracker.close()

        assert tracker.using_fallback is True
        assert plan_file.is_file()
        assert html_file.is_file()
        assert "Experiment Report" in html_file.read_text(encoding="utf-8")
        event_types = [e["event_type"] for e in events]
        assert event_types == ["design", "results", "sampling_plan", "bandit_state", "report"]

    def test_databricks_missing_env_falls_back_with_clear_message(self, tmp_path: Path) -> None:
        with patch.dict("os.environ", {"DATABRICKS_HOST": "", "DATABRICKS_TOKEN": ""}, clear=False):
            tracker = MLflowExperimentTracker(
                tracking_uri="databricks",
                experiment_name="product_experiments_dbx_auth",
                local_fallback_dir=tmp_path,
                async_logging=False,
            )
            assert tracker.using_fallback is True
            assert any("DATABRICKS_HOST" in w for w in tracker.warnings)

    def test_mlflow_client_happy_path_and_transient_write_retry(self, tmp_path: Path) -> None:
        fake = _FakeMLflowClient()
        fw = ExperimentDesignFramework()
        design = fw.design_experiment("Test remote", ["control", "v1"], 0.5, ["metric"])
        df = pd.DataFrame({"seg": ["a"] * 20 + ["b"] * 20})
        _, _, plan = StratifiedSampler().sample(df, [StratumDefinition("seg", "seg")], seed=1)
        bandit = BanditAllocator(["control", "v1"], seed=1)
        bandit.update("v1", 1.0)

        tracker = MLflowExperimentTracker(
            tracking_uri="http://localhost:5000",
            experiment_name="product_experiments_mock_remote",
            local_fallback_dir=tmp_path,
            async_logging=False,
            mlflow_client=fake,
        )
        assert tracker.using_fallback is False
        tracker.log_design(design)
        tracker.log_results({"p_value": 0.02})
        tracker.log_sampling_plan(plan)
        tracker.log_bandit_state(bandit.get_state())
        tracker.generate_html_report(design, {"p_value": 0.02})
        assert fake.params["hypothesis"] == "Test remote"
        assert fake.metrics["p_value"] == 0.02
        assert fake.metrics["total_rounds"] == 1.0
        assert len(fake.artifacts) == 2

        # Simulate transient network outage -> buffers locally -> retry_pending flushes on recovery
        fake.fail_write = True
        tracker.log_results({"p_value": 0.005})
        assert any("buffering locally" in w for w in tracker.warnings)
        fake.fail_write = False
        assert tracker.retry_pending() == 1
        assert fake.metrics["p_value"] == 0.005

    def test_connect_failure_and_missing_report_file(self, tmp_path: Path) -> None:
        broken = _FakeMLflowClient(fail_connect=True)
        tracker = MLflowExperimentTracker(
            tracking_uri="http://localhost:5000",
            experiment_name="product_experiments_broken",
            local_fallback_dir=tmp_path,
            async_logging=False,
            mlflow_client=broken,
        )
        assert tracker.using_fallback is True
        assert tracker.retry_pending() == 0
        assert tracker.read_local_events() == []
        with pytest.raises(FileNotFoundError):
            tracker.log_report(tmp_path / "does_not_exist.html")

    @pytest.mark.parametrize(
        "strategy,expected_algo",
        [
            ("fixed", "thompson_sampling"),
            ("thompson_sampling", "thompson_sampling"),
            ("ucb1", "ucb1"),
            ("epsilon_greedy", "epsilon_greedy"),
        ],
    )
    def test_build_allocator_maps_all_strategies(
        self,
        strategy: str,
        expected_algo: str,
    ) -> None:
        fw = ExperimentDesignFramework()
        design = fw.design_experiment(
            hypothesis="Strategy mapping check",
            variants=["control", "variant"],
            expected_effect_size=0.40,
            metrics=["revenue"],
            allocation_strategy=strategy,  # type: ignore[arg-type]
        )
        allocator = fw.build_allocator(design, seed=42)
        assert allocator.algorithm == expected_algo

    def test_justified_asymmetric_allocation_passes_validation(self) -> None:
        fw = ExperimentDesignFramework()
        design = fw.design_experiment(
            hypothesis="Risk-capped canary ramp test",
            variants=["control", "canary"],
            expected_effect_size=0.50,
            metrics=["revenue"],
            allocation_proportions={"control": 0.80, "canary": 0.20},
            allocation_justification="Risk-capped canary rollout for billing flow",
            duration_days=14,
        )
        val = fw.validate_design(design)
        assert val.is_valid is True
