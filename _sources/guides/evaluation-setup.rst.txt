Evaluation & Outcome Setup Guide
================================

Quality assurance operates across three complementary tiers:

1. **Pre-Release Golden Dataset Regression Gate**:
   Load curated JSONL golden datasets with
   :class:`~product_value_system.evaluation.golden_dataset.GoldenDatasetLoader` and block PRs
   on statistically significant drops using :class:`~product_value_system.evaluation.eval_runner.EvalRunner`.
2. **Behavioral & Trajectory Evaluation**:
   Capture full thought-action-observation traces via
   :class:`~product_value_system.evaluation.trajectory.Trajectory` and detect reasoning loops or
   redundant tool usage with :class:`~product_value_system.evaluation.behavioral_evaluator.BehavioralEvaluator`.
3. **Post-Launch Causal Outcome Learning**:
   Track 30/60/90-day outcomes using :class:`~product_value_system.outcomes.outcome_tracker.OutcomeTrackerService`,
   estimate causal lift via :class:`~product_value_system.outcomes.attribution_model.CausalAttributionModel`
   (PSM, DiD, RDD, ITS), and auto-tune prompts via :class:`~product_value_system.outcomes.learning_loop.LearningLoopSystem`.

See :doc:`../api/evaluation` and :doc:`../api/core`.
