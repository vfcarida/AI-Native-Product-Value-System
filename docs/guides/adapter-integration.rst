Adapter Integration Guide
=========================

All LLM providers implement :class:`~product_value_system.adapters.model_adapter.ModelAdapter`,
guaranteeing identical behavior across OpenAI, Anthropic Claude, Google Gemini, AWS Bedrock,
Azure OpenAI, Ollama, and the zero-cost :class:`~product_value_system.adapters.mock_adapter.MockModelAdapter`.

Using ``MockModelAdapter`` for Zero-Cost Development
----------------------------------------------------

.. code-block:: python

   import asyncio
   from product_value_system.adapters.mock_adapter import MockModelAdapter
   from product_value_system.adapters.model_adapter import Message, Role

   async def main() -> None:
       adapter = MockModelAdapter()
       response = await adapter.invoke(
           [Message(role=Role.USER, content="Generate 3 launch acceptance criteria for billing v2.")]
       )
       print(response.content)

   asyncio.run(main())

Wrapping Adapters with Multi-Tier Caching & Intelligent Routing
---------------------------------------------------------------

Combine :class:`~product_value_system.caching.optimized_cache.OptimizedCache` with
:class:`~product_value_system.routing.advanced_router.AdvancedRouter` to cut redundant LLM calls
by 40–60% and route simple queries to fast low-cost models automatically.

See :doc:`../api/adapters` for full signatures and :doc:`../examples_index` examples ``06``–``13``.
