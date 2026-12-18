LLM Adapters, Multi-Tier Caching & Intelligent Routing
======================================================

Unified multi-provider LLM adapters with contract-verified parity, 4-tier prompt caching
(L1 memory, L2 compressed disk, L3 Redis, L4 semantic vector cache), and Pareto/Thompson
model routing.

Unified Model Gateway
---------------------

.. autoclass:: product_value_system.gateway.model_gateway.ModelGateway
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.gateway.model_gateway.GatewayConfig
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.gateway.model_gateway.BudgetTier
   :members:
   :show-inheritance:

LLM Provider Adapters
---------------------

.. autoclass:: product_value_system.adapters.model_adapter.ModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.mock_adapter.MockModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.openai_adapter.OpenAIModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.anthropic_adapter.AnthropicAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.gemini_adapter.GeminiModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.azure_openai_adapter.AzureOpenAIModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.ollama_adapter.OllamaModelAdapter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.adapters.llm_adapter.LLMAdapter
   :members:
   :show-inheritance:

Multi-Tier Prompt Caching
-------------------------

.. autoclass:: product_value_system.caching.optimized_cache.OptimizedCache
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.caching.l1_memory_cache.L1MemoryCache
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.caching.l2_disk_cache.L2DiskCache
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.caching.semantic_cache.SemanticCache
   :members:
   :show-inheritance:

Intelligent Model Routing
-------------------------

.. autoclass:: product_value_system.routing.advanced_router.AdvancedRouter
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.routing.complexity_analyzer.TaskComplexityAnalyzer
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.routing.cost_optimizer.CostOptimizer
   :members:
   :show-inheritance:

.. autoclass:: product_value_system.routing.bandit_router.ThompsonSamplingRouter
   :members:
   :show-inheritance:
