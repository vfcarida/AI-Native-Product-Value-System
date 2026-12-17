"""Example 44: Estimate causal lift using Regression Discontinuity Design (RDD)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from product_value_system.outcomes import CausalAttributionModel


def main() -> None:
    """Recover a sharp +10 story-point velocity jump at maturity cutoff 50."""
    rng = np.random.default_rng(44)
    scores = rng.uniform(40.0, 60.0, 160)
    treated = (scores >= 50.0).astype(float)
    y = 35.0 + 0.3 * (scores - 50.0) + 10.0 * treated + rng.normal(0.0, 1.5, 160)
    df = pd.DataFrame(
        {
            "outcome_type": "time_to_market",
            "assignment_score": scores,
            "cutoff_threshold": 50.0,
            "outcome_value": y,
        }
    )
    res = CausalAttributionModel().compute_attribution("rec-ex-44", df, method="rdd")
    assert 8.0 < res.treatment_effect < 12.0
    print(
        f"RDD jump={res.treatment_effect:.2f} CI=({res.confidence_interval[0]:.2f}, "
        f"{res.confidence_interval[1]:.2f})"
    )


if __name__ == "__main__":
    main()
