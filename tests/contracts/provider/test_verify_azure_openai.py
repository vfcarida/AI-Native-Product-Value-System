"""Opt-in live provider verification for the Azure OpenAI Pact v3 contract (W2-03)."""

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
    pytest.mark.azure_openai,
    pytest.mark.skipif(
        not live_enabled()
        or missing_env("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT"),
        reason=(
            f"{SKIP_LIVE_REASON} "
            "(AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, AZURE_OPENAI_DEPLOYMENT)"
        ),
    ),
]


async def test_verify_azure_openai_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify Azure OpenAI deployment chat/completions matches consumer pact."""
    pact_doc = load_pact_document("AzureOpenAI", pact_dir)
    endpoint = os.environ["AZURE_OPENAI_ENDPOINT"].strip().rstrip("/")
    deployment = os.environ["AZURE_OPENAI_DEPLOYMENT"].strip()
    api_version = os.environ.get(
        "AZURE_OPENAI_API_VERSION", str(pact_doc["metadata"].get("apiVersion", "2024-10-21"))
    )
    auth = {"api-key": os.environ["AZURE_OPENAI_API_KEY"].strip()}

    chat_i = find_interaction(pact_doc, "deployment chat completion request with api-key header")
    passed = False
    try:
        async with httpx.AsyncClient(base_url=endpoint, timeout=30.0) as client:
            await verify_http_interaction(
                client,
                chat_i,
                auth_headers=auth,
                path_override=f"/openai/deployments/{deployment}/chat/completions",
                query_override={"api-version": api_version},
                body_override={
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 16,
                },
                state_handler=provider_state_handler,
            )
        passed = True
    finally:
        publish_verification_result("AzureOpenAI", success=passed, provider_version=api_version)
