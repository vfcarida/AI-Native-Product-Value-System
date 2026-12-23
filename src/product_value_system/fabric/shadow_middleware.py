"""Live ASGI/HTTP Shadow Traffic Replay Middleware & Probe Runner (Wave 20 / v6.1.0).

Implements Anthropic's **Single-Execution Split Replay** over real ASGI/HTTP traffic:
- Never double-executes side effects: only shadows read-only requests (``GET``/``HEAD``/
  ``OPTIONS``) or requests explicitly carrying ``X-PVS-Side-Effects-Isolated: true``.
- Strips secrets, auth tokens, cookies, emails, and raw PII before evaluating
  checkpoint-by-checkpoint structural diffs through :class:`ShadowDifferentialVerifier`.
- Persists zero-PII :class:`ShadowParityReport` results asynchronously into the active
  ``shadow_store`` without blocking the primary HTTP response.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from product_value_system.fabric.shadow_verifier import (
    ShadowDifferentialVerifier,
    ShadowParityReport,
    ShadowSampleInput,
)
from product_value_system.idp.executors import validate_outbound_url

logger = logging.getLogger(__name__)

_SAFE_READ_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})
_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "email",
    "ssn",
    "credit_card",
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE)

CandidateFn = Callable[[str, str, dict[str, Any]], Awaitable[tuple[int, Any]]]


def redact_shadow_payload(value: Any) -> Any:
    """Recursively scrub secrets, credentials, and email PII from shadow payloads."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_low = str(k).lower()
            if any(tok in key_low for tok in _SENSITIVE_KEY_TOKENS):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = redact_shadow_payload(v)
        return sanitized
    if isinstance(value, list):
        return [redact_shadow_payload(item) for item in value]
    if isinstance(value, str):
        cleaned = _BEARER_RE.sub("Bearer [REDACTED]", value)
        return _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    return value


def _parse_json_safe(raw: bytes) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {"raw_length": len(raw)}


def _is_side_effect_isolated(method: str, headers: dict[str, str]) -> bool:
    if method.upper() in _SAFE_READ_METHODS:
        return True
    return headers.get("x-pvs-side-effects-isolated", "").strip().lower() == "true"


async def invoke_live_shadow_probe(
    *,
    service_name: str,
    endpoint: str,
    method: str = "GET",
    primary_payload: dict[str, Any],
    candidate_payload: dict[str, Any] | None = None,
    candidate_url: str = "",
    side_effects_isolated: bool = True,
    tenant_id: str = "default",
    primary_label: str = "python-primary",
    candidate_label: str = "candidate-live",
    allowed_hosts: tuple[str, ...] = (),
    transport: httpx.AsyncBaseTransport | None = None,
) -> ShadowParityReport:
    """Run a live split-replay shadow comparison with SSRF guard & PII redaction."""
    safe_primary = redact_shadow_payload(primary_payload)
    resolved_candidate: Any = candidate_payload

    if candidate_url and side_effects_isolated:
        validated = validate_outbound_url(
            candidate_url,
            allowed_hosts=allowed_hosts,
            allow_http=bool(allowed_hosts),
            resolve_dns=transport is None,
        )
        async with httpx.AsyncClient(
            timeout=10.0, transport=transport, follow_redirects=False
        ) as client:
            resp = await client.request(method.upper(), validated)
        resolved_candidate = {
            "status_code": resp.status_code,
            "body": redact_shadow_payload(_parse_json_safe(resp.content)),
        }
    elif resolved_candidate is None:
        resolved_candidate = dict(safe_primary)
    else:
        resolved_candidate = redact_shadow_payload(resolved_candidate)

    sample = ShadowSampleInput(
        sample_id=f"live_{uuid.uuid4().hex[:10]}",
        endpoint=endpoint,
        primary_checkpoints={"http_response": safe_primary},
        candidate_checkpoints={"http_response": resolved_candidate},
        side_effects_isolated=side_effects_isolated,
    )
    return ShadowDifferentialVerifier().evaluate(
        [sample],
        tenant_id=tenant_id,
        service_name=service_name,
        primary_label=primary_label,
        candidate_label=candidate_label,
    )


class ShadowReplayMiddleware:
    """Pure ASGI middleware performing zero-PII split shadow replay on opted-in routes."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        candidate_fn: CandidateFn | None = None,
        shadow_store: Any | None = None,
        route_prefixes: tuple[str, ...] = (),
        service_name: str = "control-plane-api",
        candidate_label: str = "shadow-candidate",
    ) -> None:
        self.app = app
        self._candidate_fn = candidate_fn
        self._shadow_store = shadow_store
        self._route_prefixes = route_prefixes
        self._service_name = service_name
        self._candidate_label = candidate_label
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    def _should_shadow(self, path: str, headers: dict[str, str]) -> bool:
        if self._candidate_fn is None:
            return False
        if headers.get("x-pvs-shadow-replay", "").strip().lower() == "true":
            return True
        return any(path.startswith(prefix) for prefix in self._route_prefixes)

    async def _run_shadow_comparison(
        self,
        *,
        method: str,
        path: str,
        tenant_id: str,
        isolated: bool,
        primary_status: int,
        primary_body: bytes,
    ) -> None:
        if self._candidate_fn is None:
            return
        try:
            primary_cp = {
                "status_code": primary_status,
                "body": redact_shadow_payload(_parse_json_safe(primary_body)),
            }
            cand_cp: dict[str, Any]
            if isolated:
                cand_status, cand_raw = await self._candidate_fn(method, path, {})
                cand_cp = {
                    "status_code": cand_status,
                    "body": redact_shadow_payload(cand_raw),
                }
            else:
                cand_cp = {}

            report = ShadowDifferentialVerifier().evaluate(
                [
                    ShadowSampleInput(
                        sample_id=f"asgi_{uuid.uuid4().hex[:8]}",
                        endpoint=f"{method} {path}",
                        primary_checkpoints={"http_response": primary_cp},
                        candidate_checkpoints={"http_response": cand_cp},
                        side_effects_isolated=isolated,
                    )
                ],
                tenant_id=tenant_id,
                service_name=self._service_name,
                primary_label="primary-asgi",
                candidate_label=self._candidate_label,
            )
            if self._shadow_store is not None:
                await self._shadow_store.save_run(report)
        except Exception as exc:
            logger.warning("Live shadow replay skipped for %s %s: %s", method, path, exc)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Intercept HTTP traffic and schedule non-blocking zero-PII shadow parity replay."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", ())
        }
        if not self._should_shadow(path, headers):
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        isolated = _is_side_effect_isolated(method, headers)
        tenant_id = headers.get("x-tenant-id", "default") or "default"
        status_code = 200
        chunks: list[bytes] = []

        async def _capture_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
            elif message["type"] == "http.response.body":
                body_part = message.get("body", b"")
                if body_part and sum(len(c) for c in chunks) < 131_072:
                    chunks.append(body_part)
            await send(message)

        await self.app(scope, receive, _capture_send)

        task = asyncio.create_task(
            self._run_shadow_comparison(
                method=method,
                path=path,
                tenant_id=tenant_id,
                isolated=isolated,
                primary_status=status_code,
                primary_body=b"".join(chunks),
            )
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)


__all__ = [
    "CandidateFn",
    "ShadowReplayMiddleware",
    "invoke_live_shadow_probe",
    "redact_shadow_payload",
]
