"""Opt-in live provider verification for the Anthropic Claude Pact v3 contract (W2-03)."""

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
    pytest.mark.anthropic,
    pytest.mark.skipif(
        not live_enabled() or missing_env("ANTHROPIC_API_KEY"),
        reason=f"{SKIP_LIVE_REASON} (ANTHROPIC_API_KEY)",
    ),
]


async def test_verify_anthropic_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify Anthropic live Messages API matches the ProductValueSystem-Anthropic pact."""
    pact_doc = load_pact_document("Anthropic", pact_dir)
    base_url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    api_version = str(pact_doc["metadata"].get("apiVersion", "2023-06-01"))
    auth = {
        "x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(),
        "anthropic-version": api_version,
    }
    model = os.environ.get("ANTHROPIC_CONTRACT_MODEL", "claude-3-5-haiku-20241022")

    msg_i = find_interaction(pact_doc, "a messages completion request")
    passed = False
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
            await verify_http_interaction(
                client,
                msg_i,
                auth_headers=auth,
                body_override={
                    "model": model,
                    "max_tokens": 16,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                },
                state_handler=provider_state_handler,
            )
        passed = True
    finally:
        publish_verification_result("Anthropic", success=passed, provider_version=api_version)
