"""Repository-root pytest fixtures for VCR.py configuration and real LLM adapters (W2-02)."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = str(Path(__file__).resolve().parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter  # noqa: E402
from product_value_system.adapters.gemini_adapter import GeminiAdapter  # noqa: E402
from product_value_system.adapters.openai_adapter import OpenAIAdapter  # noqa: E402
from tests.contracts.pact_dsl import BASELINES_DIR, MATRIX_PATH, PACTS_DIR  # noqa: E402
from tests.integration_real.vcr_transport import (  # noqa: E402
    DEFAULT_CASSETTE_DIR,
    AsyncTokenBucketRateLimiter,
    get_vcr_config,
)


@pytest.fixture(scope="session")
def pact_dir() -> Path:
    """Directory holding generated Pact Specification v3.0.0 JSON contracts (W2-03)."""
    return PACTS_DIR


@pytest.fixture(scope="session")
def pact_baseline_dir() -> Path:
    """Directory holding committed Pact v3 baseline snapshots for breaking-change diffs."""
    return BASELINES_DIR


@pytest.fixture(scope="session")
def compatibility_matrix_path() -> Path:
    """Path to the 6-adapter provider API version compatibility matrix JSON."""
    return MATRIX_PATH


@pytest.fixture(scope="session")
def vcr_config() -> dict[str, Any]:
    """Shared VCR.py v1 configuration dictionary (header & query sanitization enforced)."""
    return get_vcr_config(DEFAULT_CASSETTE_DIR)


@pytest.fixture(scope="session")
def cassette_dir() -> Path:
    """Path to sanitized VCR.py YAML cassette directory."""
    return DEFAULT_CASSETTE_DIR


@pytest.fixture(scope="session")
def provider_rate_limiters() -> dict[str, AsyncTokenBucketRateLimiter]:
    """Per-provider async token-bucket rate limiters used during live VCR recording."""
    return {
        provider: AsyncTokenBucketRateLimiter(qpm)
        for provider, qpm in AsyncTokenBucketRateLimiter.PROVIDER_DEFAULT_QPM.items()
    }


@pytest.fixture
async def openai_adapter_real() -> AsyncIterator[OpenAIAdapter]:
    """Live OpenAI adapter fixture (skips cleanly unless ``OPENAI_API_KEY`` is set)."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        pytest.skip("OPENAI_API_KEY not set - set env var to run live OpenAI tests")
    adapter = OpenAIAdapter(api_key=api_key, model="gpt-3.5-turbo", timeout=30.0)
    try:
        yield adapter
    finally:
        await adapter.close()


@pytest.fixture
async def anthropic_adapter_real() -> AsyncIterator[AnthropicAdapter]:
    """Live Anthropic adapter fixture (skips cleanly unless ``ANTHROPIC_API_KEY`` is set)."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        pytest.skip("ANTHROPIC_API_KEY not set - set env var to run live Anthropic tests")
    adapter = AnthropicAdapter(api_key=api_key, model="claude-3-5-haiku-20241022", timeout=30.0)
    try:
        yield adapter
    finally:
        await adapter.close()


@pytest.fixture
async def gemini_adapter_real() -> AsyncIterator[GeminiAdapter]:
    """Live Gemini adapter fixture (skips cleanly unless ``GEMINI_API_KEY``/``GOOGLE_API_KEY``)."""
    api_key = (
        os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    if not api_key:
        pytest.skip("GEMINI_API_KEY / GOOGLE_API_KEY not set - set env var for live Gemini tests")
    adapter = GeminiAdapter(api_key=api_key, model="gemini-1.5-flash", timeout=30.0)
    try:
        yield adapter
    finally:
        await adapter.close()
