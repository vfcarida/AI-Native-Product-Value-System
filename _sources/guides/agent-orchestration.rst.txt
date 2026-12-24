Agent Orchestration Guide
=========================

The orchestration layer combines:

1. **Conditional DAG Workflows** (:class:`~product_value_system.orchestrator.workflow_engine.WorkflowEngine`)
   with runtime dynamic stages (:class:`~product_value_system.orchestrator.dynamic_stage_manager.DynamicStageManager`)
   and parallel execution (:class:`~product_value_system.orchestrator.parallel_executor.ParallelExecutor`).
2. **Distributed Saga Compensation** (:class:`~product_value_system.orchestrator.saga_coordinator.SagaCoordinator`)
   ensuring automatic LIFO rollback on partial failures.
3. **Cognitive Reasoning Patterns** (:class:`~product_value_system.agents.patterns.pattern_selector.PatternSelector`,
   :class:`~product_value_system.agents.patterns.react_pattern.ReActPattern`,
   :class:`~product_value_system.agents.patterns.reflexion_pattern.ReflexionPattern`,
   :class:`~product_value_system.agents.patterns.tree_of_thoughts.TreeOfThoughtsPattern`).
4. **Enhanced Checkpointed Harness** (:class:`~product_value_system.harness.enhanced_harness.EnhancedAgentLoop`).

See :doc:`../api/orchestrator` and executable examples ``14``–``23`` in :doc:`../examples_index`.
