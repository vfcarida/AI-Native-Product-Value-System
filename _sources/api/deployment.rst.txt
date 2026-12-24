Deployment, Feature Flags, Persistence & Integrations
=====================================================

Progressive delivery controls, LaunchDarkly-compatible feature flags, PostgreSQL/SQLite durable
persistence, Jira/Mixpanel/GitHub enterprise connectors, and SOC2/GDPR audit compliance.

Feature Flags & Progressive Delivery
------------------------------------

.. autoclass:: product_value_system.feature_flags.client.FeatureFlagClient
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.feature_flags.evaluator.FlagEvaluator
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.feature_flags.analytics.FlagAnalyticsTracker
   :members:
   :show-inheritance:

Persistence & Durable Storage
-----------------------------

.. autoclass:: product_value_system.persistence.postgres.PostgresDatabase
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.run_store.DurableRunStore
   :members:
   :show-inheritance:

Enterprise Integrations & Compliance
------------------------------------

.. autoclass:: product_value_system.integrations.jira_integration.JiraOutcomeClient
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.integrations.mixpanel_integration.MixpanelOutcomeClient
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.integrations.github_pr_triage.PreHumanPRTriageEngine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.compliance.audit_logger.AuditLogger
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.compliance.gdpr_handler.GDPRHandler
   :members:
   :show-inheritance:
