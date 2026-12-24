Diagnostics & Troubleshooting Layer
====================================

Automated health checks (54 checks across 6 categories), Root Cause Analysis (RCA),
remediation planning, Rich/JSON reporting, actionable error catalog (55 entries),
and the ``pvs-diagnose`` CLI (W8-02).

Health Check Framework
----------------------

.. autoclass:: product_value_system.diagnostics.health_checks.base.BaseHealthCheck
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.health_checks.base.HealthCheckResult
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.health_checks.base.HealthCheckCategory
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.health_checks.base.HealthCheckStatus
   :members:
   :show-inheritance:

.. autofunction:: product_value_system.diagnostics.health_checks.build_health_checks

.. autofunction:: product_value_system.diagnostics.health_checks.run_all_health_checks_async

.. autofunction:: product_value_system.diagnostics.health_checks.run_all_health_checks

Root Cause Analysis (RCA)
-------------------------

.. autoclass:: product_value_system.diagnostics.rca_engine.RootCauseAnalyzer
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.rca_engine.RootCause
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.rca_engine.TelemetrySnapshot
   :members:
   :show-inheritance:

Remediation Engine
------------------

.. autoclass:: product_value_system.diagnostics.remediation.RemediationEngine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.remediation.RemediationPlan
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.remediation.RemediationStep
   :members:
   :show-inheritance:

Reporters & Actionable Errors
-----------------------------

.. autoclass:: product_value_system.diagnostics.reports.console_reporter.ConsoleReporter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.reports.json_reporter.JSONReporter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.diagnostics.errors.ActionableError
   :members:
   :show-inheritance:

.. autofunction:: product_value_system.diagnostics.errors.build_actionable_error

.. autofunction:: product_value_system.diagnostics.errors.lookup_error_guidance

Developer Experience (DevX) Tooling (W8-04)
-------------------------------------------

.. autoclass:: product_value_system.devx.repl.ProductValueREPL
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.devx.state_inspector.StateInspector
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.devx.telemetry_viewer.TelemetryViewer
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.devx.workflow_replay.WorkflowReplayer
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.devx.error_formatter.ActionableError
   :members:
   :show-inheritance:
