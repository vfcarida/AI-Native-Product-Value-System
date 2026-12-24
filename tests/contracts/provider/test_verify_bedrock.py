"""Opt-in live provider verification for the AWS Bedrock Converse Pact v3 contract (W2-03)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.contracts.pact_dsl import assert_matches_pact_body
from tests.contracts.provider.conftest import (
    SKIP_LIVE_REASON,
    ProviderStateHandler,
    find_interaction,
    live_enabled,
    load_pact_document,
    missing_env,
    publish_verification_result,
)

boto3 = pytest.importorskip("boto3")

pytestmark = [
    pytest.mark.contract,
    pytest.mark.contract_provider,
    pytest.mark.contract_verification,
    pytest.mark.integration_real,
    pytest.mark.bedrock,
    pytest.mark.skipif(
        not live_enabled() or missing_env("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"),
        reason=f"{SKIP_LIVE_REASON} (AWS_ACCESS_KEY_ID & AWS_SECRET_ACCESS_KEY)",
    ),
]


def test_verify_bedrock_provider_contract(
    pact_dir: Path, provider_state_handler: ProviderStateHandler
) -> None:
    """Verify AWS Bedrock runtime Converse response shape matches consumer pact."""
    pact_doc = load_pact_document("Bedrock", pact_dir)
    interaction = find_interaction(pact_doc, "converse completion")
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    model_id = os.environ.get("BEDROCK_CONTRACT_MODEL", "anthropic.claude-3-5-haiku-20241022-v1:0")
    client = boto3.client("bedrock-runtime", region_name=region)

    states = interaction.get("providerStates") or []
    passed = False
    provider_state_handler.enter(states)
    try:
        response = client.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": "Reply with OK"}]}],
            inferenceConfig={"maxTokens": 16},
        )
        exp_resp = interaction["response"]
        body_rules = (exp_resp.get("matchingRules") or {}).get("body")
        assert_matches_pact_body(exp_resp["body"], response, body_rules)
        passed = True
    finally:
        provider_state_handler.exit(states)
        publish_verification_result(
            "Bedrock",
            success=passed,
            provider_version=str(pact_doc["metadata"].get("apiVersion", "2024-05-converse")),
        )
