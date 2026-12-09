"""Shared Pact v3 live provider verification utilities and fixtures (W2-03).

Provider verification tests are strictly opt-in: they require both
``RUN_REAL_INTEGRATION_TESTS=1`` and provider-specific credentials so offline CI
(``pytest -m "not integration_real"``) remains deterministic and ``$0``.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.contracts.pact_dsl import PACTS_DIR, assert_matches_pact_body

logger = logging.getLogger(__name__)

LIVE_FLAG_ENV = "RUN_REAL_INTEGRATION_TESTS"
SKIP_LIVE_REASON = f"Set {LIVE_FLAG_ENV}=1 and provider credentials for live contract verification"


def live_enabled() -> bool:
    """Return True when live provider verification is explicitly enabled."""
    return os.environ.get(LIVE_FLAG_ENV, "").strip() == "1"


def missing_env(*names: str, any_of: bool = False) -> bool:
    """Return True if required provider credentials/settings are absent or blank."""
    values = [bool(os.environ.get(name, "").strip()) for name in names]
    return not any(values) if any_of else not all(values)


def load_pact_document(provider: str, pact_dir: Path = PACTS_DIR) -> dict[str, Any]:
    """Load a generated ``ProductValueSystem-<Provider>.json`` Pact v3 document."""
    path = pact_dir / f"ProductValueSystem-{provider}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"Pact file not found at {path}. Run `pytest tests/contracts/consumer/` first."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "interactions" not in data:
        raise ValueError(f"Malformed Pact JSON file: {path}")
    return data


def find_interaction(pact_doc: dict[str, Any], substring: str) -> dict[str, Any]:
    """Return the first interaction whose description contains ``substring``."""
    needle = substring.lower()
    for interaction in pact_doc.get("interactions", []):
        if needle in str(interaction.get("description", "")).lower():
            return dict(interaction)
    raise KeyError(f"No interaction matching {substring!r} in {pact_doc.get('provider')}")


@dataclass
class ProviderStateHandler:
    """Registry mapping Pact ``providerStates`` names to setup/teardown callables."""

    setup_hooks: dict[str, Callable[[dict[str, Any]], None]] = field(default_factory=dict)
    teardown_hooks: dict[str, Callable[[dict[str, Any]], None]] = field(default_factory=dict)

    def register(
        self,
        state_name: str,
        *,
        setup: Callable[[dict[str, Any]], None] | None = None,
        teardown: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        if setup is not None:
            self.setup_hooks[state_name] = setup
        if teardown is not None:
            self.teardown_hooks[state_name] = teardown

    def enter(self, states: list[dict[str, Any]]) -> None:
        for state in states:
            name = str(state.get("name", ""))
            hook = self.setup_hooks.get(name)
            if hook is not None:
                hook(state)

    def exit(self, states: list[dict[str, Any]]) -> None:
        for state in reversed(states):
            name = str(state.get("name", ""))
            hook = self.teardown_hooks.get(name)
            if hook is not None:
                hook(state)


async def verify_http_interaction(
    client: httpx.AsyncClient,
    interaction: dict[str, Any],
    *,
    auth_headers: dict[str, str] | None = None,
    path_override: str | None = None,
    query_override: dict[str, str] | None = None,
    body_override: dict[str, Any] | None = None,
    state_handler: ProviderStateHandler | None = None,
) -> httpx.Response:
    """Execute one Pact v3 HTTP interaction against a live provider and verify its contract."""
    req = interaction["request"]
    exp_resp = interaction["response"]
    states = interaction.get("providerStates") or []

    headers: dict[str, str] = {}
    for key, val in (req.get("headers") or {}).items():
        if key.lower() not in {"authorization", "x-api-key", "x-goog-api-key", "api-key"}:
            headers[key] = str(val)
    if auth_headers:
        headers.update(auth_headers)

    params: dict[str, str] = {
        k: (v[0] if isinstance(v, list) and v else str(v))
        for k, v in (req.get("query") or {}).items()
    }
    if query_override:
        params.update(query_override)

    payload = body_override if body_override is not None else req.get("body")
    path = path_override or str(req["path"])

    if state_handler is not None:
        state_handler.enter(states)
    try:
        response = await client.request(
            method=str(req["method"]).upper(),
            url=path,
            headers=headers,
            params=params or None,
            json=payload if isinstance(payload, (dict, list)) else None,
        )
    finally:
        if state_handler is not None:
            state_handler.exit(states)

    expected_status = int(exp_resp["status"])
    assert response.status_code == expected_status, (
        f"[{interaction['description']}] status mismatch: "
        f"expected {expected_status}, got {response.status_code}"
    )

    exp_headers = {k.lower(): v for k, v in (exp_resp.get("headers") or {}).items()}
    exp_ct = exp_headers.get("content-type", "")
    exp_body = exp_resp.get("body")
    body_rules = (exp_resp.get("matchingRules") or {}).get("body")

    if "text/event-stream" in exp_ct or "application/x-ndjson" in exp_ct:
        text = response.text.strip()
        assert len(text) > 0, f"[{interaction['description']}] received empty stream response"
    elif isinstance(exp_body, (dict, list)):
        actual_json = response.json()
        assert_matches_pact_body(exp_body, actual_json, body_rules)
    return response


def verify_with_native_pact(
    provider_name: str,
    provider_base_url: str,
    pact_file: Path,
    *,
    provider_version: str = "live",
    publish: bool = False,
) -> tuple[int, str] | None:
    """Delegate verification to ``pact.Verifier`` when optional ``pact-python`` is installed."""
    try:
        pact_mod = importlib.import_module("pact")
    except ImportError:
        logger.info("pact-python not installed; using built-in Pact v3 HTTP verifier.")
        return None
    verifier_cls = getattr(pact_mod, "Verifier", None)
    if verifier_cls is None:
        return None
    verifier = verifier_cls(provider=provider_name, provider_base_url=provider_base_url)
    code, logs = verifier.verify_pacts(
        str(pact_file),
        publish_version=provider_version if publish else None,
        publish_verification_results=publish,
    )
    return int(code), str(logs)


def publish_verification_result(
    provider: str,
    *,
    success: bool,
    provider_version: str,
    consumer: str = "ProductValueSystem",
    consumer_version: str | None = None,
    timeout: float = 15.0,
) -> bool:
    """Publish a provider verification outcome to the Pact Broker when configured."""
    broker_url = os.environ.get("PACT_BROKER_BASE_URL", "").strip().rstrip("/")
    if not broker_url or os.environ.get("PUBLISH_VERIFICATION_RESULTS", "").strip() != "1":
        return False

    c_ver = consumer_version or os.environ.get("GIT_SHA", "latest")
    token = os.environ.get("PACT_BROKER_TOKEN", "").strip()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url = (
        f"{broker_url}/pacts/provider/{provider}/consumer/{consumer}"
        f"/version/{c_ver}/verification-results"
    )
    body = {
        "success": success,
        "providerApplicationVersion": provider_version,
        "verifiedBy": {"implementation": "product-value-system-pact-v3"},
    }
    resp = httpx.post(url, headers=headers, json=body, timeout=timeout)
    resp.raise_for_status()
    return True


@pytest.fixture(scope="session")
def provider_state_handler() -> ProviderStateHandler:
    """Default stateless provider state hook registry for external LLM APIs."""
    return ProviderStateHandler()
