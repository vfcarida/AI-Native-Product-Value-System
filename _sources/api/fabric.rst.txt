AI Fabric & Nested Factory Loops
================================

The **AI Fabric** layer (Wave 9.3 / ``v5.0.0``) implements the 6 Uber PortCon / Stripe Minions
nested software factory capabilities on top of the unified control plane:

1. **Factory Config as Code**: ``AGENTS.md``, ``.pvs/validation.yaml``, ``.pvs/review-rules.yaml``,
   ``.pvs/skills/*/SKILL.md``, and ``.pvs/policy.cedar`` with conditional subdirectory resolution.
2. **Enterprise MCP Gateway & Live A2A**: Progressive Tool Discovery (``mcp.search_tools``,
   ``mcp.describe_tool``), OpenAPI/callable ``MCPAutoCrawler`` with owner approval gating,
   gateway secret redaction, live ``A2ATaskDispatcher``, and outbound ``A2AClient``.
3. **Engineering Context Graph**: Async SQLite entity/edge store, incremental AST/multi-language
   indexer, token-budgeted ``query_context``, and reverse-dependency ``compute_blast_radius``.
4. **Loop 1 — Inner Loop & Autonomous Build Blueprint**: ``pvs validate --fix`` (<= 3 retries)
   and deterministic-first 5-stage ``AutonomousBuildBlueprint``.
5. **Loop 2 — Self-Healing CI & Loop 3 — Read-Only AI Review Harness**: Flake classification,
   non-negotiable test/human-commit invariants, strict 5-tool read-only code review over changed
   diff lines only, and developer ``up``/``down`` signal pruning.
6. **Loop 4 — Risk-Gated Green Lane & Loop 5 — Merge Queue Traffic Rules**: Commit-SHA-bound
   auto-approval and peak-hour traffic shaping promoting green batches from ``main`` to
   ``verified-main``.

Factory Config as Code
----------------------

.. autoclass:: product_value_system.fabric.config_as_code.FactoryConfigLoader
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.config_as_code.FactoryRepoConfig
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.config_as_code.ResolvedFactoryContext
   :members:
   :show-inheritance:

Engineering Context Graph
-------------------------

.. autoclass:: product_value_system.context_graph.engine.EngineeringContextGraph
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.context_graph.models.BlastRadiusReport
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.context_graph.models.ContextSubgraph
   :members:
   :show-inheritance:

Enterprise MCP Gateway & A2A
----------------------------

.. autoclass:: product_value_system.protocols.mcp_gateway.MCPGateway
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.protocols.mcp_gateway.MCPAutoCrawler
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.protocols.a2a.A2AClient
   :members:
   :show-inheritance:

Nested Factory Loops (Loops 1–5)
--------------------------------

.. autoclass:: product_value_system.fabric.inner_loop.InnerLoopValidator
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.blueprint.AutonomousBuildBlueprint
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.self_healing_ci.SelfHealingCIController
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.self_healing_ci.SelfHealingInvariants
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.review_harness.ReadOnlyReviewHarness
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.review_harness.ReadOnlyCodeToolBox
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.green_lane.GreenLaneEngine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.fabric.merge_queue.MergeQueueTrafficController
   :members:
   :show-inheritance:

Conversational AG-UI Co-Pilot & Product Platform
------------------------------------------------

.. autoclass:: product_value_system.copilot.engine.PlatformCopilotEngine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.copilot.ag_ui.AGUIEvent
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.product_store.SQLiteProductPlatformStore
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.delivery_store.SQLiteDeliveryStore
   :members:
   :show-inheritance:

Agentic IDP Context Lake & Operations (v5.3.0)
----------------------------------------------

.. autoclass:: product_value_system.persistence.idp_store.SQLiteIDPStore
   :members:
   :show-inheritance:

.. automodule:: product_value_system.idp.evaluator
   :members:

Multi-Pod PostgreSQL RLS, Persistent Flags & Live LLM Gateway (v5.4.0)
----------------------------------------------------------------------

.. autoclass:: product_value_system.gateway.live_assist.LiveModelAssist
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.feature_flags.sqlite_store.SQLiteFlagRepository
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.feature_flags.sqlite_store.DeferredPostgresFlagRepository
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.postgres_product_delivery_stores.PostgresProductPlatformStore
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.postgres_product_delivery_stores.PostgresDeliveryStore
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.postgres_idp_graph_stores.PostgresIDPStore
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.persistence.postgres_idp_graph_stores.PostgresContextGraphStore
   :members:
   :show-inheritance:
