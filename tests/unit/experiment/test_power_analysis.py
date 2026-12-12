"""Unit tests for W6-02 PowerAnalysis and EVO-016 PowerAnalyzer compatibility (40+ tests)."""

from __future__ import annotations

import pytest

from product_value_system.experiment.models import ExperimentHypothesis
from product_value_system.experiment.power_analysis import (
    PowerAnalysis,
    PowerAnalysisResult,
    PowerAnalyzer,
    cohen_h,
    interpret_effect_size,
)


class TestPowerAnalysisSampleSize:
    @pytest.mark.parametrize(
        "effect,expected_lo,expected_hi,label_substr",
        [
            (0.20, 390, 398, "small effect"),
            (0.50, 62, 66, "medium effect"),
            (0.80, 24, 28, "large effect"),
            (1.20, 11, 14, "large effect"),
        ],
    )
    def test_t_test_sample_size_across_cohen_d(
        self,
        effect: float,
        expected_lo: int,
        expected_hi: int,
        label_substr: str,
    ) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_sample_size(
            effect_size=effect, alpha=0.05, power=0.80, test_type="t_test"
        )
        assert isinstance(res, PowerAnalysisResult)
        assert expected_lo <= res.sample_size_per_group <= expected_hi
        assert res.total_sample_size == res.sample_size_per_group * 2
        assert label_substr in res.interpretation.lower()

    @pytest.mark.parametrize(
        "effect,expected_lo,expected_hi",
        [
            (0.20, 196, 201),
            (0.50, 32, 36),
            (0.80, 13, 16),
        ],
    )
    def test_paired_t_test_sample_size(
        self,
        effect: float,
        expected_lo: int,
        expected_hi: int,
    ) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_sample_size(
            effect_size=effect,
            alpha=0.05,
            power=0.80,
            test_type="paired_t_test",
        )
        assert expected_lo <= res.sample_size_per_group <= expected_hi
        assert res.total_sample_size == res.sample_size_per_group

    @pytest.mark.parametrize(
        "effect,baseline,expected_lo,expected_hi",
        [
            (0.20, None, 388, 398),
            (0.50, None, 60, 66),
            (0.05, 0.20, 1050, 1140),
            (0.03, 0.10, 1600, 1800),
        ],
    )
    def test_z_test_proportions_sample_size(
        self,
        effect: float,
        baseline: float | None,
        expected_lo: int,
        expected_hi: int,
    ) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_sample_size(
            effect_size=effect,
            alpha=0.05,
            power=0.80,
            test_type="z_test_proportions",
            baseline_rate=baseline,
        )
        assert expected_lo <= res.sample_size_per_group <= expected_hi

    @pytest.mark.parametrize(
        "w,df,expected_total_lo,expected_total_hi",
        [
            (0.10, 1, 780, 790),
            (0.30, 1, 86, 90),
            (0.50, 1, 30, 34),
            (0.10, 2, 955, 970),
            (0.30, 4, 130, 138),
        ],
    )
    def test_chi_square_sample_size(
        self,
        w: float,
        df: int,
        expected_total_lo: int,
        expected_total_hi: int,
    ) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_sample_size(
            effect_size=w,
            alpha=0.05,
            power=0.80,
            test_type="chi_square",
            df=df,
        )
        assert expected_total_lo <= res.total_sample_size <= expected_total_hi

    @pytest.mark.parametrize("test_type", ["t_test", "paired_t_test", "z_test_proportions"])
    def test_one_sided_requires_fewer_samples_than_two_sided(self, test_type: str) -> None:
        pa = PowerAnalysis()
        two = pa.calculate_sample_size(0.40, test_type=test_type, alternative="two_sided")  # type: ignore[arg-type]
        one = pa.calculate_sample_size(0.40, test_type=test_type, alternative="greater")  # type: ignore[arg-type]
        assert one.sample_size_per_group < two.sample_size_per_group

    def test_monotonicity_in_power_and_alpha(self) -> None:
        pa = PowerAnalysis()
        n80 = pa.calculate_sample_size(0.35, alpha=0.05, power=0.80).sample_size_per_group
        n95 = pa.calculate_sample_size(0.35, alpha=0.05, power=0.95).sample_size_per_group
        n01 = pa.calculate_sample_size(0.35, alpha=0.01, power=0.80).sample_size_per_group
        assert n95 > n80
        assert n01 > n80

    def test_infeasible_over_one_billion_emits_warning(self) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_sample_size(effect_size=1e-4, alpha=0.05, power=0.80, test_type="t_test")
        assert res.total_sample_size > 1_000_000_000
        assert any("exceeds 1 billion" in w for w in res.warnings)


class TestPowerAndDetectableEffectRoundtrips:
    @pytest.mark.parametrize(
        "test_type", ["t_test", "paired_t_test", "z_test_proportions", "chi_square"]
    )
    def test_sample_size_and_calculate_power_roundtrip(self, test_type: str) -> None:
        pa = PowerAnalysis()
        ss = pa.calculate_sample_size(effect_size=0.35, alpha=0.05, power=0.80, test_type=test_type)  # type: ignore[arg-type]
        achieved = pa.calculate_power(
            sample_size_per_group=ss.sample_size_per_group,
            effect_size=0.35,
            alpha=0.05,
            test_type=test_type,  # type: ignore[arg-type]
        )
        assert achieved.power >= 0.799
        assert achieved.power <= 0.85

    @pytest.mark.parametrize(
        "test_type", ["t_test", "paired_t_test", "z_test_proportions", "chi_square"]
    )
    def test_calculate_detectable_effect_roundtrip(self, test_type: str) -> None:
        pa = PowerAnalysis()
        mde = pa.calculate_detectable_effect(
            sample_size_per_group=100,
            alpha=0.05,
            power=0.80,
            test_type=test_type,  # type: ignore[arg-type]
        )
        assert mde.effect_size > 0.0
        check = pa.calculate_power(
            sample_size_per_group=100,
            effect_size=mde.effect_size,
            alpha=0.05,
            test_type=test_type,  # type: ignore[arg-type]
        )
        assert abs(check.power - 0.80) < 0.005

    def test_calculate_power_with_baseline_rate(self) -> None:
        pa = PowerAnalysis()
        res = pa.calculate_power(
            sample_size_per_group=1100,
            effect_size=0.05,
            alpha=0.05,
            test_type="z_test_proportions",
            baseline_rate=0.20,
        )
        assert 0.79 <= res.power <= 0.83


class TestPowerAnalysisHelpersAndErrors:
    def test_cohen_h_and_interpret_helpers(self) -> None:
        assert abs(cohen_h(0.20, 0.25) - 0.1199) < 0.001
        assert cohen_h(0.50, 0.50) == 0.0
        assert "small" in interpret_effect_size(0.10, "chi_square")
        assert "medium" in interpret_effect_size(0.30, "chi_square")
        assert "large" in interpret_effect_size(0.55, "chi_square")
        assert "small" in interpret_effect_size(0.20, "z_test_proportions")
        assert "medium" in interpret_effect_size(0.50, "z_test_proportions")
        assert "large" in interpret_effect_size(0.85, "z_test_proportions")

        with pytest.raises(ValueError):
            cohen_h(-0.1, 0.5)

    @pytest.mark.parametrize("bad_eff", [0.0, -0.2, float("nan"), float("inf")])
    def test_invalid_effect_size_raises_with_guidance(self, bad_eff: float) -> None:
        pa = PowerAnalysis()
        with pytest.raises(ValueError, match="Cohen"):
            pa.calculate_sample_size(effect_size=bad_eff)

    @pytest.mark.parametrize("alpha,power", [(0.0, 0.8), (1.0, 0.8), (0.05, 0.0), (0.05, 1.0)])
    def test_invalid_alpha_or_power_raises(self, alpha: float, power: float) -> None:
        pa = PowerAnalysis()
        with pytest.raises(ValueError):
            pa.calculate_sample_size(effect_size=0.5, alpha=alpha, power=power)

    def test_invalid_df_baseline_sample_size_and_test_type(self) -> None:
        pa = PowerAnalysis()
        with pytest.raises(ValueError):
            pa.calculate_sample_size(0.3, test_type="chi_square", df=0)
        with pytest.raises(ValueError):
            pa.calculate_sample_size(0.5, test_type="z_test_proportions", baseline_rate=0.8)
        with pytest.raises(ValueError):
            pa.calculate_sample_size(0.3, test_type="unknown")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            pa.calculate_detectable_effect(1)
        with pytest.raises(ValueError):
            pa.calculate_power(1, 0.5)
        with pytest.raises(ValueError):
            pa.calculate_power(100, 0.5, test_type="z_test_proportions", baseline_rate=0.9)
        with pytest.raises(ValueError):
            pa.calculate_power(100, 0.5, test_type="unknown")  # type: ignore[arg-type]

    def test_legacy_evo016_power_analyzer_preserved(self) -> None:
        n_t = PowerAnalyzer.compute_ttest_sample_size(100.0, 0.05)
        n_p = PowerAnalyzer.compute_proportion_sample_size(0.20, 0.10)
        assert n_t > 2 and n_p > 2
        hyp = ExperimentHypothesis(
            baseline_value=0.20,
            expected_value=0.22,
            minimum_detectable_effect=0.10,
            metric_type="proportion",
        )
        assert PowerAnalyzer.compute_sample_size(hyp) == n_p
        assert 7 <= PowerAnalyzer.estimate_duration_days(n_p, daily_traffic=2000) <= 30
