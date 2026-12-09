"""Opt-in live provider verification for the Google Gemini Pact v3 contract (W2-03)."""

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
    pytest.mark.gemini,
    pytest.mark.skipif(
        not live_enabled() or missing_env("GEMINI_API_KEY", "GOOGLE_API_KEY", any_of=True),
        reason=f"{SKIP_LIVE_REASON} (GEMINI_API_KEY or GOOGLE_API_KEY)",
    ),
]


async def test_verify_gemini_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify Gemini live generateContent endpoint matches ProductValueSystem-Gemini pact."""
    pact_doc = load_pact_document("Gemini", pact_dir)
    api_key = (
        os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    base_url = os.environ.get(
        "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com"
    ).rstrip("/")
    model = os.environ.get("GEMINI_CONTRACT_MODEL", "gemini-2.0-flash")

    gen_i = find_interaction(pact_doc, "generateContent")
    passed = False
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
            await verify_http_interaction(
                client,
                gen_i,
                auth_headers={"x-goog-api-key": api_key},
                path_override=f"/v1beta/models/{model}:generateContent",
                body_override={
                    "contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}],
                    "generationConfig": {"maxOutputTokens": 16},
                },
                state_handler=provider_state_handler,
            )
        passed = True
    finally:
        publish_verification_result(
            "Gemini",
            success=passed,
            provider_version=str(pact_doc["metadata"].get("apiVersion", "v1beta")),
        )
