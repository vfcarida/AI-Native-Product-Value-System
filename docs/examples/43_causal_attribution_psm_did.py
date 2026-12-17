"""Example 43: Estimate causal treatment effect using Difference-in-Differences (DiD)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from product_value_system.outcomes import CausalAttributionModel


def main() -> None:
    """Recover a known +0.12 feature adoption lift via DiD."""
    rng = np.random.default_rng(43)
    n = 40
    df = pd.DataFrame(
        {
            "outcome_type": ["feature_adoption"] * (4 * n),
            "used_ai_recommendation": [False] * (2 * n) + [True] * (2 * n),
            "period": ["pre"] * n + ["post"] * n + ["pre"] * n + ["post"] * n,
            "outcome_value": np.concatenate(
                [
                    rng.normal(0.20, 0.02, n),
                    rng.normal(0.22, 0.02, n),
                    rng.normal(0.20, 0.02, n),
                    rng.normal(0.34, 0.02, n),
                ]
            ),
        }
    )
    res = CausalAttributionModel().compute_attribution("rec-ex-43", df, method="did")
    assert 0.09 < res.treatment_effect < 0.15
    print(
        f"DiD effect={res.treatment_effect:.3f} p={res.p_value:.4g} "
        f"confidence={res.attribution_confidence:.2f}"
    )


if __name__ == "__main__":
    main()
