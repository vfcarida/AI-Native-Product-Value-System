"""Validation suite comparing W6-02 PowerAnalysis against 108 R pwr reference scenarios (AR-1)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from product_value_system.experiment.power_analysis import PowerAnalysis

REFERENCE_CSV = Path("tests/fixtures/r_pwr_reference_scenarios.csv")


def _load_r_scenarios() -> list[dict[str, Any]]:
    with REFERENCE_CSV.open("r", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_power_analysis_agrees_with_108_r_pwr_scenarios_within_0_1_percent() -> None:
    """AR-1 / AC-11: >= 99.9% agreement across 100+ R pwr scenarios within 0.1% error or +/-1."""
    scenarios = _load_r_scenarios()
    assert len(scenarios) >= 100

    pa = PowerAnalysis()
    agreements = 0
    disagreements: list[str] = []

    for row in scenarios:
        test_type = row["test_type"]
        alt = row["alternative"]
        eff = float(row["effect_size"])
        alpha = float(row["alpha"])
        pwr = float(row["power"])
        df = int(row["df"])
        r_exact = float(row["r_exact_n"])
        r_ceil = int(row["r_sample_size"])

        res = pa.calculate_sample_size(
            effect_size=eff,
            alpha=alpha,
            power=pwr,
            test_type=test_type,  # type: ignore[arg-type]
            alternative=alt,  # type: ignore[arg-type]
            df=df,
        )
        actual_n = res.total_sample_size if test_type == "chi_square" else res.sample_size_per_group
        rel_err = abs(res.exact_n - r_exact) / r_exact
        if rel_err < 0.001 or abs(actual_n - r_ceil) <= 1:
            agreements += 1
        else:
            disagreements.append(
                f"{row['scenario_id']}: got {actual_n} (exact={res.exact_n:.4f}) "
                f"vs R={r_ceil} (exact={r_exact:.4f})"
            )

    agreement_rate = agreements / len(scenarios)
    assert agreement_rate > 0.999, f"R agreement {agreement_rate:.2%}: {disagreements[:5]}"


@pytest.mark.parametrize(
    "test_type,alt,eff,alpha,pwr,df,r_exact",
    [
        ("t_test", "two_sided", 0.2, 0.05, 0.80, 1, 393.4057),
        ("t_test", "two_sided", 0.5, 0.05, 0.80, 1, 63.76561),
        ("t_test", "two_sided", 0.8, 0.05, 0.80, 1, 25.52457),
        ("t_test", "greater", 0.5, 0.05, 0.80, 1, 50.1508),
        ("paired_t_test", "two_sided", 0.5, 0.05, 0.80, 1, 33.36713),
        ("z_test_proportions", "two_sided", 0.2, 0.05, 0.80, 1, 392.4430),
        ("z_test_proportions", "two_sided", 0.5, 0.05, 0.80, 1, 62.79088),
        ("chi_square", "two_sided", 0.3, 0.05, 0.80, 1, 87.20954),
        ("chi_square", "two_sided", 0.1, 0.05, 0.80, 2, 963.4689),
    ],
)
def test_canonical_published_r_pwr_textbook_benchmarks(
    test_type: str,
    alt: str,
    eff: float,
    alpha: float,
    pwr: float,
    df: int,
    r_exact: float,
) -> None:
    """Verify exact agreement against published Cohen (1988) / R pwr vignette benchmark numbers."""
    pa = PowerAnalysis()
    res = pa.calculate_sample_size(
        effect_size=eff,
        alpha=alpha,
        power=pwr,
        test_type=test_type,  # type: ignore[arg-type]
        alternative=alt,  # type: ignore[arg-type]
        df=df,
    )
    rel_err = abs(res.exact_n - r_exact) / r_exact
    assert rel_err < 0.001
