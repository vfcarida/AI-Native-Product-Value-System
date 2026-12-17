"""Example 46: Generate ROI snapshot and Prometheus metrics via OutcomeImpactDashboard."""

from __future__ import annotations

import numpy as np
import pandas as pd

from product_value_system.analytics import OutcomeImpactDashboard
from product_value_system.outcomes import LearningLoopSystem, OutcomeTrackerService


def main() -> None:
    """Build an impact snapshot and render Prometheus exposition metrics."""
    tracker = OutcomeTrackerService()
    loop = LearningLoopSystem()
    rec = tracker.register_recommendation("rec-ex-46", "market_positioning", "prod-roi")
    rng = np.random.default_rng(46)
    n = 30
    df = pd.DataFrame(
        {
            "outcome_type": ["feature_adoption"] * (4 * n),
            "used_ai_recommendation": [False] * (2 * n) + [True] * (2 * n),
            "period": ["pre"] * n + ["post"] * n + ["pre"] * n + ["post"] * n,
            "outcome_value": np.concatenate(
                [
                    rng.normal(0.20, 0.02, n),
                    rng.normal(0.21, 0.02, n),
                    rng.normal(0.20, 0.02, n),
                    rng.normal(0.35, 0.02, n),
                ]
            ),
        }
    )
    attr = tracker.evaluate_attribution(rec.recommendation_id, df)
    loop.ingest_outcome_feedback(attr, rec.to_recommendation_data())

    dash = OutcomeImpactDashboard(tracker, loop, system_cost_usd=50_000.0)
    snap = dash.build_snapshot()
    prom = dash.render_prometheus_metrics()
    assert snap.roi.attributed_value_usd > 0.0
    assert "pvs_outcome_roi_multiple" in prom
    print(f"Attributed value=${snap.roi.attributed_value_usd:,.2f} | ROI={snap.roi.roi_multiple}x")


if __name__ == "__main__":
    main()
