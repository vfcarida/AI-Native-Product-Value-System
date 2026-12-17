Orchestration, Workflows, Harness & Cognitive Patterns
======================================================

The orchestration layer manages multi-stage product value workflows, DAG branching, distributed
Saga compensation, checkpointed execution harnesses, and adaptive cognitive reasoning patterns.

Value Stream & Workflow Engines
-------------------------------

.. autoclass:: product_value_system.orchestrator.controller.ValueStreamOrchestrator
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.orchestrator.state_machine.ValueStreamStateMachine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.orchestrator.workflow_engine.WorkflowEngine
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.orchestrator.dynamic_stage_manager.DynamicStageManager
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.orchestrator.parallel_executor.ParallelExecutor
   :members:
   :show-inheritance:

Distributed Saga Pattern
------------------------

.. autoclass:: product_value_system.orchestrator.saga_coordinator.SagaCoordinator
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.orchestrator.saga_state_machine.SagaStateMachine
   :members:
   :show-inheritance:

Agent Harness & Stateful Memory
-------------------------------

.. autoclass:: product_value_system.harness.harness.Harness
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.harness.enhanced_harness.EnhancedAgentLoop
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.harness.checkpoint_manager.CheckpointManager
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.harness.memory_manager.MemoryManager
   :members:
   :show-inheritance:

Cognitive Reasoning Patterns
----------------------------

.. autoclass:: product_value_system.agents.patterns.pattern_selector.PatternSelector
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.agents.patterns.react_pattern.ReActPattern
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.agents.patterns.reflexion_pattern.ReflexionPattern
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.agents.patterns.tree_of_thoughts.TreeOfThoughtsPattern
   :members:
   :show-inheritance:
