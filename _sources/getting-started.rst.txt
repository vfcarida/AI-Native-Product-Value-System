Getting Started in 5 Minutes
============================

This guide takes you from ``git clone`` to your first governed, zero-cost AI workflow execution,
security scan, and causal outcome measurement in under 5 minutes.

1. Run System Diagnostics
-------------------------

Verify local environment health with zero external API keys:

.. code-block:: bash

   python -m product_value_system doctor --repo-root .

2. Route a Request & Enforce Multi-Layer Security
-------------------------------------------------

.. code-block:: python

   import asyncio
   from product_value_system.routing.advanced_router import AdvancedRouter
   from product_value_system.security.hybrid_detector import HybridSecretDetector
   from product_value_system.security.owasp_complete import OWASPCompleteController

   async def quickstart() -> None:
       # 1. Inspect inputs/outputs across all 10 OWASP LLM controls
       guard = OWASPCompleteController()
       report = guard.check_all(
           user_id="dev-quickstart",
           query="Draft a launch plan for self-serve onboarding.",
           output="Ship guided onboarding checklist targeting >=48% 30-day retention.",
           confidence=0.90,
       )
       assert report.passed is True

       # 2. Redact accidental credentials in <1ms
       detector = HybridSecretDetector(use_ml=False)
       safe_text = detector.redact("No secrets here")

       # 3. Route tasks by complexity and cost
       router = AdvancedRouter()
       decision = await router.route("Summarize Q4 release notes in 3 bullets")
       print(f"Selected model: {decision.selected_model} | safe={safe_text}")

   asyncio.run(quickstart())

3. Track Post-Launch Outcomes & Causal Lift
-------------------------------------------

.. code-block:: python

   from product_value_system.outcomes import OutcomeTrackerService, LearningLoopSystem

   tracker = OutcomeTrackerService()
   rec = tracker.register_recommendation(
       recommendation_id="rec-quickstart-1",
       use_case="value_chain_strategy",
       product_id="checkout-v2",
   )
   tracker.record_measurement(rec.recommendation_id, 0.78, window_days=90)
   print(tracker.get_tracking_coverage())

4. Next Steps
-------------

- Browse all 50+ executable scripts in :doc:`examples_index`.
- Follow the integration walkthroughs in :doc:`guides/index`.
- Explore full auto-generated module references in :doc:`api/index`.
