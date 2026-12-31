AI-Native Product Value System Documentation
============================================

Welcome to the official API and developer documentation for the **AI-Native Product Value System**
— a deterministic control plane, governed multi-agent orchestration runtime, FinOps-controlled
model routing layer, and post-launch causal outcome learning platform.

Get Started in 5 Minutes
------------------------

.. code-block:: bash

   git clone https://github.com/vfcarida/AI-Native-Product-Value-System.git
   cd AI-Native-Product-Value-System
   pip install -e ".[dev,docs]"
   python -m product_value_system doctor --repo-root .

Quick Reference
---------------

Core entry points across all 7 platform layers:

- **Core, Outcomes & Intelligence**: :class:`~product_value_system.spec_kit.manager.SpecManager`,
  :class:`~product_value_system.outcomes.outcome_tracker.OutcomeTrackerService`,
  :class:`~product_value_system.outcomes.unified.UnifiedOutcomeHub`,
  :class:`~product_value_system.outcomes.attribution_model.CausalAttributionModel`,
  :class:`~product_value_system.experiment.power_analysis.PowerAnalysis`
- **Orchestration & Patterns**: :class:`~product_value_system.orchestrator.controller.ValueStreamOrchestrator`,
  :class:`~product_value_system.orchestrator.workflow_engine.WorkflowEngine`,
  :class:`~product_value_system.orchestrator.saga_coordinator.SagaCoordinator`,
  :class:`~product_value_system.harness.enhanced_harness.EnhancedAgentLoop`
- **Gateway, Adapters, Caching & Routing**: :class:`~product_value_system.gateway.model_gateway.ModelGateway`,
  :class:`~product_value_system.adapters.anthropic_adapter.AnthropicAdapter`,
  :class:`~product_value_system.adapters.openai_adapter.OpenAIModelAdapter`,
  :class:`~product_value_system.caching.optimized_cache.OptimizedCache`,
  :class:`~product_value_system.routing.advanced_router.AdvancedRouter`
- **Security & Zero-Trust**: :class:`~product_value_system.security.input_validator.InputValidator`,
  :class:`~product_value_system.security.hybrid_detector.HybridSecretDetector`,
  :class:`~product_value_system.security.owasp_complete.OWASPCompleteController`,
  :class:`~product_value_system.sandbox.zero_trust.ZeroTrustSandboxAuditor`
- **Evaluation**: :class:`~product_value_system.evaluation.eval_runner.EvalRunner`,
  :class:`~product_value_system.evaluation.trajectory_evaluator.TrajectoryEvaluator`,
  :class:`~product_value_system.evaluation.behavioral_evaluator.BehavioralEvaluator`
- **Observability & FinOps**: :class:`~product_value_system.monitoring.slo_engine.SLOEngine`,
  :class:`~product_value_system.monitoring.error_budget.ErrorBudgetTracker`,
  :class:`~product_value_system.analytics.outcome_dashboard.OutcomeImpactDashboard`,
  :class:`~product_value_system.finops.distributed_budget.DistributedFinOpsBudget`
- **Deployment & Integrations**: :class:`~product_value_system.feature_flags.client.FeatureFlagClient`,
  :class:`~product_value_system.persistence.postgres.PostgresDatabase`,
  :class:`~product_value_system.integrations.jira_integration.JiraOutcomeClient`,
  :class:`~product_value_system.compliance.audit_logger.AuditLogger`
- **AI Fabric & Nested Factory Loops**: :class:`~product_value_system.fabric.config_as_code.FactoryConfigLoader`,
  :class:`~product_value_system.context_graph.engine.EngineeringContextGraph`,
  :class:`~product_value_system.protocols.mcp_gateway.MCPGateway`,
  :class:`~product_value_system.fabric.review_harness.ReadOnlyReviewHarness`,
  :class:`~product_value_system.fabric.green_lane.GreenLaneEngine`

.. toctree::
   :maxdepth: 2
   :caption: Getting Started

   getting-started
   installation
   tutorials/quickstart

.. toctree::
   :maxdepth: 2
   :caption: Diátaxis Guides & ADRs

   how-to/enterprise-sso-rls
   how-to/banking-pr-governance
   how-to/everydaybench-measurement-science
   reference/cli/commands
   explanation/architecture-and-open-core
   adr/ADR-0007-unified-asyncpg-and-force-rls
   adr/ADR-0008-zero-trust-bff-aead-and-least-agency
   adr/ADR-0009-open-core-protocol-seams
   adr/ADR-0010-asymmetric-pr-governance-and-four-role-sod
   adr/ADR-0011-three-route-open-outcome-eval-and-blind-calibration

.. toctree::
   :maxdepth: 2
   :caption: API Reference

   api/index

.. toctree::
   :maxdepth: 2
   :caption: Integration Guides & Examples

   guides/index
   examples_index

Indices and Tables
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
