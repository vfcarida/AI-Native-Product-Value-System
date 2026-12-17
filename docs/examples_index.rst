Code Examples Catalog (52 Executable Scripts)
=============================================

Every example below runs offline at **$0.00 external API cost** and is automatically
executed in CI to prevent documentation drift.

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - Script
     - Description
   * - ``docs/examples/01_basic_product_value.py``
     - Basic Product Value System Diagnostics
   * - ``docs/examples/02_spec_validation.py``
     - Executable Specification Manager & Validation
   * - ``docs/examples/03_discovery_workflow.py``
     - Zero-Cost Discovery Agent Initialization
   * - ``docs/examples/04_outcome_definitions.py``
     - Outcome Taxonomy Across 8 AI Use Cases
   * - ``docs/examples/05_top_level_exports.py``
     - Top-Level Lazy Control-Plane Exports
   * - ``docs/examples/06_mock_adapter_usage.py``
     - Async MockModelAdapter Invocation
   * - ``docs/examples/07_anthropic_cache_config.py``
     - Anthropic Extended Context Caching Configuration
   * - ``docs/examples/08_l1_memory_cache.py``
     - L1 In-Memory LRU Prompt Cache
   * - ``docs/examples/09_l2_disk_cache.py``
     - L2 Compressed Disk Prompt Cache
   * - ``docs/examples/10_semantic_cache_lookup.py``
     - L4 Semantic Similarity Prompt Cache
   * - ``docs/examples/11_optimized_cache_facade.py``
     - Multi-Tier OptimizedCache Facade
   * - ``docs/examples/12_complexity_analysis.py``
     - Real-Time Task Complexity Analysis
   * - ``docs/examples/13_advanced_model_routing.py``
     - Pareto & Complexity-Aware Model Routing
   * - ``docs/examples/14_state_machine_stages.py``
     - Value Stream State Machine Stages
   * - ``docs/examples/15_workflow_conditional_branching.py``
     - Conditional Workflow Branching (If-Then-Else)
   * - ``docs/examples/16_dynamic_stage_dag.py``
     - Dynamic Stage DAG Management & Cycle Safety
   * - ``docs/examples/17_parallel_stage_execution.py``
     - Concurrent Fan-Out / Fan-In Stage Execution
   * - ``docs/examples/18_saga_compensation_rollback.py``
     - Distributed Saga Pattern with LIFO Compensation
   * - ``docs/examples/19_workflow_templates.py``
     - Reusable Prototype & MVP Workflow Templates
   * - ``docs/examples/20_pattern_selector.py``
     - Automatic Cognitive Pattern Selection
   * - ``docs/examples/21_react_reasoning_pattern.py``
     - ReAct Pattern Configuration & Initialization
   * - ``docs/examples/22_checkpoint_and_restore.py``
     - Stateful Agent Checkpoint & Restore
   * - ``docs/examples/23_memory_manager_budget.py``
     - Budget-Enforced 3-Tier Agent Memory Manager
   * - ``docs/examples/24_golden_dataset_loader.py``
     - Golden Dataset Loading & Integrity Check
   * - ``docs/examples/25_trajectory_recording.py``
     - ReAct Trajectory Construction & Serialization
   * - ``docs/examples/26_trajectory_evaluation.py``
     - Multi-Rubric Trajectory Evaluation
   * - ``docs/examples/27_tool_usage_analytics.py``
     - Behavioral Tool Usage Analytics
   * - ``docs/examples/28_reasoning_pattern_detector.py``
     - Cross-Trajectory Reasoning Pattern Detection
   * - ``docs/examples/29_error_recovery_evaluation.py``
     - Error Recovery Resilience Evaluation
   * - ``docs/examples/30_decision_consistency_check.py``
     - Agent Decision Consistency Checker
   * - ``docs/examples/31_behavioral_evaluator_profile.py``
     - Unified Behavioral Evaluator Profile
   * - ``docs/examples/32_prompt_injection_detection.py``
     - OWASP LLM01 Prompt Injection Detection
   * - ``docs/examples/33_hybrid_secret_redaction.py``
     - Hybrid Secret Detection & Redaction
   * - ``docs/examples/34_data_poisoning_defense.py``
     - OWASP LLM03 Training Data Poisoning Defense
   * - ``docs/examples/35_sbom_supply_chain.py``
     - OWASP LLM05 CycloneDX 1.4 SBOM Generation
   * - ``docs/examples/36_misinformation_and_watermarking.py``
     - OWASP LLM09 Confidence Calibration & LLM10 Watermarking
   * - ``docs/examples/37_owasp_complete_controller.py``
     - Unified 10/10 OWASP LLM Top 10 Controller
   * - ``docs/examples/38_zero_trust_sandbox_audit.py``
     - Zero-Trust gVisor, Seccomp, AppArmor & Falco Audit
   * - ``docs/examples/39_slo_engine_evaluation.py``
     - Production SLO & Error Budget Tracking
   * - ``docs/examples/40_devx_space_metrics.py``
     - Non-Punitive SPACE & DORA DevX Telemetry
   * - ``docs/examples/41_finops_budget_guardrails.py``
     - Distributed Multi-Pod FinOps Budget Guardrails
   * - ``docs/examples/42_outcome_tracking_30_60_90.py``
     - Automated 30/60/90-Day Post-Launch Outcome Tracking
   * - ``docs/examples/43_causal_attribution_psm_did.py``
     - Causal Attribution with PSM & DiD
   * - ``docs/examples/44_causal_attribution_rdd_its.py``
     - Causal Attribution with RDD & ITS
   * - ``docs/examples/45_learning_loop_auto_tuning.py``
     - Closed-Loop Learning & Parameter Auto-Tuning
   * - ``docs/examples/46_outcome_roi_dashboard.py``
     - Outcome Impact ROI & Prometheus Export
   * - ``docs/examples/47_feature_flag_gradual_rollout.py``
     - LaunchDarkly-Compatible Feature Flag Evaluation
   * - ``docs/examples/48_cedar_policy_evaluation.py``
     - Cedar Authorization Policy Evaluation
   * - ``docs/examples/49_experiment_power_and_bandits.py``
     - Statistical Power Analysis & Multi-Armed Bandits
   * - ``docs/examples/50_tinytroupe_persona_simulation.py``
     - Synthetic Customer Persona Diversity & Simulation
   * - ``docs/examples/51_pr_triage_and_audit_log.py``
     - Pre-Human PR Triage & Tamper-Evident HMAC Audit Log
   * - ``docs/examples/52_network_egress_filter.py``
     - Default-Deny Sandbox Network Egress Filter

Running All Examples
--------------------

.. code-block:: bash

   pytest tests/docs/test_code_examples.py -v
