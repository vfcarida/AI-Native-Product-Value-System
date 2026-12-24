API Reference
=============

This section provides the complete auto-generated API reference for the **AI-Native Product Value
System**, organized into 9 architectural layers directly from Google-style source docstrings.

.. toctree::
   :maxdepth: 2
   :caption: Platform Layers

   core
   orchestrator
   adapters
   security
   evaluation
   observability
   deployment
   diagnostics
   fabric

Layer Map
---------

.. list-table::
   :header-rows: 1
   :widths: 22 78

   * - Layer
     - Primary Packages & Capabilities
   * - :doc:`core`
     - ``spec_kit``, ``agents``, ``outcomes``, ``experiment``, ``simulation``
   * - :doc:`orchestrator`
     - ``orchestrator``, ``harness``, ``agents.patterns`` (ReAct, Reflexion, ToT, Saga, DAG)
   * - :doc:`adapters`
     - ``gateway`` (``ModelGateway``), ``adapters`` (7 LLM providers), ``caching`` (L1–L4), ``routing`` (Pareto + Thompson)
   * - :doc:`security`
     - ``security`` (OWASP LLM 10/10, Presidio ML), ``policy`` (Cedar), ``sandbox`` (gVisor/Falco)
   * - :doc:`evaluation`
     - ``evaluation`` (Golden datasets, trajectory & behavioral analytics, regression gates)
   * - :doc:`observability`
     - ``observability``, ``monitoring`` (15 SLOs), ``metrics`` (SPACE/DORA), ``analytics``, ``finops``
   * - :doc:`deployment`
     - ``feature_flags``, ``persistence``, ``integrations`` (Jira/Mixpanel/GitHub), ``compliance``
   * - :doc:`diagnostics`
     - ``diagnostics`` & ``devx`` (``pvs-diagnose``, ``pvs-repl``, 54 health checks, RCA engine, unified 58 ``PVS-*`` error codes)
   * - :doc:`fabric`
     - ``fabric`` (Loops 1–5: Inner Loop, Blueprints, Self-Healing CI, Read-Only Review Harness, Green Lane, Merge Queue), ``context_graph``, ``protocols.mcp_gateway``
