"""Opt-in live provider verification for the Ollama local/gateway Pact v3 contract (W2-03)."""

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
    pytest.mark.ollama,
    pytest.mark.skipif(
        not live_enabled() or missing_env("OLLAMA_HOST"),
        reason=f"{SKIP_LIVE_REASON} (OLLAMA_HOST, e.g. http://localhost:11434)",
    ),
]


async def test_verify_ollama_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify Ollama ``/api/chat`` response matches ProductValueSystem-Ollama consumer pact."""
    pact_doc = load_pact_document("Ollama", pact_dir)
    base_url = os.environ["OLLAMA_HOST"].strip().rstrip("/")
    model = os.environ.get("OLLAMA_CONTRACT_MODEL", "llama3.2")
    api_key = os.environ.get("OLLAMA_API_KEY", "").strip()
    auth = {"Authorization": f"Bearer {api_key}"} if api_key else None

    chat_i = find_interaction(pact_doc, "non-streaming Ollama chat request")
    passed = False
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=60.0) as client:
            await verify_http_interaction(
                client,
                chat_i,
                auth_headers=auth,
                body_override={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "stream": False,
                },
                state_handler=provider_state_handler,
            )
        passed = True
    finally:
        publish_verification_result(
            "Ollama",
            success=passed,
            provider_version=str(pact_doc["metadata"].get("apiVersion", "v0.1")),
        )
