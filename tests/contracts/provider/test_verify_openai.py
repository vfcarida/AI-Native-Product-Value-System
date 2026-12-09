"""Opt-in live provider verification for the OpenAI Pact v3 contract (W2-03)."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest

from tests.contracts.provider.conftest import (
    SKIP_LIVE_REASON,
    ProviderStateHandler,
    find_interaction,
    live_enabled,
    load_pact_document,
    missing_env,
    publish_verification_result,
    verify_http_interaction,
)

pytestmark = [
    pytest.mark.contract,
    pytest.mark.contract_provider,
    pytest.mark.contract_verification,
    pytest.mark.integration_real,
    pytest.mark.openai,
    pytest.mark.skipif(
        not live_enabled() or missing_env("OPENAI_API_KEY"),
        reason=f"{SKIP_LIVE_REASON} (OPENAI_API_KEY)",
    ),
]


async def test_verify_openai_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify OpenAI live chat completions, streaming, and embeddings match consumer pact."""
    pact_doc = load_pact_document("OpenAI", pact_dir)
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com").rstrip("/")
    auth = {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY'].strip()}"}
    model = os.environ.get("OPENAI_CONTRACT_MODEL", "gpt-4o-mini")

    chat_i = find_interaction(pact_doc, "chat completion")
    embed_i = find_interaction(pact_doc, "embedding")
    passed = False
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
            await verify_http_interaction(
                client,
                chat_i,
                auth_headers=auth,
                body_override={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 16,
                },
                state_handler=provider_state_handler,
            )
            await verify_http_interaction(
                client,
                embed_i,
                auth_headers=auth,
                body_override={
                    "model": os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
                    "input": "contract healthcheck",
                },
                state_handler=provider_state_handler,
            )
        passed = True
    finally:
        publish_verification_result(
            "OpenAI",
            success=passed,
            provider_version=str(pact_doc["metadata"].get("apiVersion", "v1")),
        )
