"""Session-scoped Pact v3 builder fixtures writing contracts for all 6 LLM adapters."""

from __future__ import annotations

from collections.abc import Generator

import pytest

from tests.contracts.pact_dsl import PACTS_DIR, PactBuilder


def _yield_pact(
    provider: str,
    *,
    adapter_class: str,
    api_version: str,
    base_url: str,
) -> Generator[PactBuilder, None, None]:
    builder = PactBuilder(
        consumer="ProductValueSystem",
        provider=provider,
        pact_dir=PACTS_DIR,
        contract_version="1.0.0",
        adapter_class=adapter_class,
        api_version=api_version,
        base_url=base_url,
    )
    yield builder
    builder.write()


@pytest.fixture(scope="session")
def openai_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "OpenAI",
        adapter_class="product_value_system.adapters.openai_adapter.OpenAIModelAdapter",
        api_version="v1",
        base_url="https://api.openai.com/v1",
    )


@pytest.fixture(scope="session")
def anthropic_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "Anthropic",
        adapter_class="product_value_system.adapters.anthropic_adapter.AnthropicModelAdapter",
        api_version="2023-06-01",
        base_url="https://api.anthropic.com",
    )


@pytest.fixture(scope="session")
def gemini_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "Gemini",
        adapter_class="product_value_system.adapters.gemini_adapter.GeminiModelAdapter",
        api_version="v1beta",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )


@pytest.fixture(scope="session")
def bedrock_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "Bedrock",
        adapter_class="product_value_system.adapters.bedrock_adapter.BedrockAdapter",
        api_version="2024-05-converse",
        base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
    )


@pytest.fixture(scope="session")
def azure_openai_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "AzureOpenAI",
        adapter_class="product_value_system.adapters.azure_openai_adapter.AzureOpenAIModelAdapter",
        api_version="2024-10-21",
        base_url="https://<resource>.openai.azure.com",
    )


@pytest.fixture(scope="session")
def ollama_pact() -> Generator[PactBuilder, None, None]:
    yield from _yield_pact(
        "Ollama",
        adapter_class="product_value_system.adapters.ollama_adapter.OllamaModelAdapter",
        api_version="v0.1",
        base_url="http://localhost:11434",
    )
