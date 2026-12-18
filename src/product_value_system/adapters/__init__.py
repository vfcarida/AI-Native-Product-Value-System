"""
External adapter interfaces and implementations (models, sandboxes, knowledge).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.adapters.anthropic_adapter import (
        AnthropicAdapter,
        AnthropicCacheStats,
        AnthropicModelAdapter,
    )
    from product_value_system.adapters.azure_openai_adapter import (
        AzureOpenAIAdapter,
        AzureOpenAIModelAdapter,
    )
    from product_value_system.adapters.bedrock_adapter import (
        BedrockAdapter,
        BedrockModelAdapter,
    )
    from product_value_system.adapters.embedding_adapter import (
        EmbeddingAdapter,
        GeminiEmbeddingAdapter,
        LocalHashEmbeddingAdapter,
        OpenAIEmbeddingAdapter,
        SentenceTransformerEmbeddingAdapter,
        create_embedding_adapter,
    )
    from product_value_system.adapters.gemini_adapter import (
        GeminiAdapter,
        GeminiModelAdapter,
    )
    from product_value_system.adapters.llm_adapter import CachedLLMAdapter, LLMAdapter
    from product_value_system.adapters.mock_adapter import MockModelAdapter
    from product_value_system.adapters.model_adapter import (
        AuthenticationError,
        LLMAdapterError,
        Message,
        ModelAdapter,
        ModelChunk,
        ModelError,
        ModelResponse,
        ModelUsage,
        NetworkError,
        RateLimitError,
        Role,
        StructuredOutputError,
        Tool,
        ToolCall,
        Usage,
        extract_json_payload,
        parse_structured_output,
        schema_to_json_schema,
    )
    from product_value_system.adapters.ollama_adapter import (
        OllamaAdapter,
        OllamaModelAdapter,
    )
    from product_value_system.adapters.openai_adapter import (
        OpenAIAdapter,
        OpenAIModelAdapter,
    )
    from product_value_system.adapters.provider_resolution import (
        auto_detect_provider,
        infer_provider_from_model,
        is_provider_configured,
        resolve_provider_adapter,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AnthropicAdapter": ("product_value_system.adapters.anthropic_adapter", "AnthropicAdapter"),
    "AnthropicCacheStats": (
        "product_value_system.adapters.anthropic_adapter",
        "AnthropicCacheStats",
    ),
    "AnthropicModelAdapter": (
        "product_value_system.adapters.anthropic_adapter",
        "AnthropicModelAdapter",
    ),
    "AuthenticationError": (
        "product_value_system.adapters.model_adapter",
        "AuthenticationError",
    ),
    "AzureOpenAIAdapter": (
        "product_value_system.adapters.azure_openai_adapter",
        "AzureOpenAIAdapter",
    ),
    "AzureOpenAIModelAdapter": (
        "product_value_system.adapters.azure_openai_adapter",
        "AzureOpenAIModelAdapter",
    ),
    "BedrockAdapter": ("product_value_system.adapters.bedrock_adapter", "BedrockAdapter"),
    "BedrockModelAdapter": (
        "product_value_system.adapters.bedrock_adapter",
        "BedrockModelAdapter",
    ),
    "CachedLLMAdapter": ("product_value_system.adapters.llm_adapter", "CachedLLMAdapter"),
    "EmbeddingAdapter": ("product_value_system.adapters.embedding_adapter", "EmbeddingAdapter"),
    "GeminiAdapter": ("product_value_system.adapters.gemini_adapter", "GeminiAdapter"),
    "GeminiEmbeddingAdapter": (
        "product_value_system.adapters.embedding_adapter",
        "GeminiEmbeddingAdapter",
    ),
    "GeminiModelAdapter": ("product_value_system.adapters.gemini_adapter", "GeminiModelAdapter"),
    "LLMAdapter": ("product_value_system.adapters.llm_adapter", "LLMAdapter"),
    "LLMAdapterError": ("product_value_system.adapters.model_adapter", "LLMAdapterError"),
    "LocalHashEmbeddingAdapter": (
        "product_value_system.adapters.embedding_adapter",
        "LocalHashEmbeddingAdapter",
    ),
    "Message": ("product_value_system.adapters.model_adapter", "Message"),
    "MockModelAdapter": ("product_value_system.adapters.mock_adapter", "MockModelAdapter"),
    "ModelAdapter": ("product_value_system.adapters.model_adapter", "ModelAdapter"),
    "ModelChunk": ("product_value_system.adapters.model_adapter", "ModelChunk"),
    "ModelError": ("product_value_system.adapters.model_adapter", "ModelError"),
    "ModelResponse": ("product_value_system.adapters.model_adapter", "ModelResponse"),
    "ModelUsage": ("product_value_system.adapters.model_adapter", "ModelUsage"),
    "NetworkError": ("product_value_system.adapters.model_adapter", "NetworkError"),
    "OllamaAdapter": ("product_value_system.adapters.ollama_adapter", "OllamaAdapter"),
    "OllamaModelAdapter": ("product_value_system.adapters.ollama_adapter", "OllamaModelAdapter"),
    "OpenAIAdapter": ("product_value_system.adapters.openai_adapter", "OpenAIAdapter"),
    "OpenAIEmbeddingAdapter": (
        "product_value_system.adapters.embedding_adapter",
        "OpenAIEmbeddingAdapter",
    ),
    "OpenAIModelAdapter": ("product_value_system.adapters.openai_adapter", "OpenAIModelAdapter"),
    "RateLimitError": ("product_value_system.adapters.model_adapter", "RateLimitError"),
    "Role": ("product_value_system.adapters.model_adapter", "Role"),
    "SentenceTransformerEmbeddingAdapter": (
        "product_value_system.adapters.embedding_adapter",
        "SentenceTransformerEmbeddingAdapter",
    ),
    "StructuredOutputError": (
        "product_value_system.adapters.model_adapter",
        "StructuredOutputError",
    ),
    "Tool": ("product_value_system.adapters.model_adapter", "Tool"),
    "ToolCall": ("product_value_system.adapters.model_adapter", "ToolCall"),
    "Usage": ("product_value_system.adapters.model_adapter", "Usage"),
    "auto_detect_provider": (
        "product_value_system.adapters.provider_resolution",
        "auto_detect_provider",
    ),
    "create_embedding_adapter": (
        "product_value_system.adapters.embedding_adapter",
        "create_embedding_adapter",
    ),
    "extract_json_payload": (
        "product_value_system.adapters.model_adapter",
        "extract_json_payload",
    ),
    "infer_provider_from_model": (
        "product_value_system.adapters.provider_resolution",
        "infer_provider_from_model",
    ),
    "is_provider_configured": (
        "product_value_system.adapters.provider_resolution",
        "is_provider_configured",
    ),
    "parse_structured_output": (
        "product_value_system.adapters.model_adapter",
        "parse_structured_output",
    ),
    "resolve_provider_adapter": (
        "product_value_system.adapters.provider_resolution",
        "resolve_provider_adapter",
    ),
    "schema_to_json_schema": (
        "product_value_system.adapters.model_adapter",
        "schema_to_json_schema",
    ),
}


def create_adapter(provider: str, model: str | None = None, **kwargs: Any) -> ModelAdapter:
    """Instantiate a concrete ``ModelAdapter`` by provider identifier.

    Supported providers: ``openai``, ``anthropic``, ``gemini`` (or ``google``),
    ``azure_openai`` (or ``azure``), ``bedrock``, ``ollama`` (or ``local``), and ``mock``.
    """
    normalized = provider.strip().lower().replace("-", "_")
    if normalized == "openai":
        return cast(
            "ModelAdapter", __getattr__("OpenAIModelAdapter")(model=model or "gpt-4o", **kwargs)
        )
    if normalized == "anthropic":
        return cast(
            "ModelAdapter",
            __getattr__("AnthropicModelAdapter")(
                model=model or "claude-3-5-sonnet-20241022", **kwargs
            ),
        )
    if normalized in {"gemini", "google", "google_gemini", "vertex_ai"}:
        return cast(
            "ModelAdapter",
            __getattr__("GeminiModelAdapter")(model=model or "gemini-2.5-flash", **kwargs),
        )
    if normalized in {"azure", "azure_openai"}:
        deployment = kwargs.pop("deployment", None) or model
        return cast(
            "ModelAdapter",
            __getattr__("AzureOpenAIModelAdapter")(
                deployment=deployment, model=model, **kwargs
            ),
        )
    if normalized in {"bedrock", "aws_bedrock"}:
        return cast(
            "ModelAdapter", __getattr__("BedrockModelAdapter")(model=model, **kwargs)
        )
    if normalized in {"ollama", "local"}:
        return cast(
            "ModelAdapter",
            __getattr__("OllamaModelAdapter")(model=model or "llama3.2", **kwargs),
        )
    if normalized == "mock":
        return cast("ModelAdapter", __getattr__("MockModelAdapter")(**kwargs))
    raise ValueError(
        f"Unsupported model provider: {provider!r}. Expected one of: "
        "openai, anthropic, gemini, azure_openai, bedrock, ollama, mock."
    )


__all__ = [
    "AnthropicAdapter",
    "AnthropicCacheStats",
    "AnthropicModelAdapter",
    "AuthenticationError",
    "AzureOpenAIAdapter",
    "AzureOpenAIModelAdapter",
    "BedrockAdapter",
    "BedrockModelAdapter",
    "CachedLLMAdapter",
    "EmbeddingAdapter",
    "GeminiAdapter",
    "GeminiEmbeddingAdapter",
    "GeminiModelAdapter",
    "LLMAdapter",
    "LLMAdapterError",
    "LocalHashEmbeddingAdapter",
    "Message",
    "MockModelAdapter",
    "ModelAdapter",
    "ModelChunk",
    "ModelError",
    "ModelResponse",
    "ModelUsage",
    "NetworkError",
    "OllamaAdapter",
    "OllamaModelAdapter",
    "OpenAIAdapter",
    "OpenAIEmbeddingAdapter",
    "OpenAIModelAdapter",
    "RateLimitError",
    "Role",
    "SentenceTransformerEmbeddingAdapter",
    "StructuredOutputError",
    "Tool",
    "ToolCall",
    "Usage",
    "auto_detect_provider",
    "create_adapter",
    "create_embedding_adapter",
    "extract_json_payload",
    "infer_provider_from_model",
    "is_provider_configured",
    "parse_structured_output",
    "resolve_provider_adapter",
    "schema_to_json_schema",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve adapter exports without eagerly loading optional SDKs."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
