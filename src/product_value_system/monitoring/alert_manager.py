"""Resilient AlertManager v2 client with deduplication and offline buffering (W3-01)."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class BufferedAlert:
    """Queued AlertManager payload retained while the endpoint is unreachable (EH2)."""

    dedup_key: str
    payload: dict[str, Any]
    queued_at_monotonic: float


def format_alertmanager_payload(
    *,
    slo_id: str,
    slo_name: str,
    category: str,
    severity: str,
    current_value: float,
    target_value: float,
    degradation_pct: float,
    runbook_url: str,
    error_budget_remaining: float,
    burn_rate: float,
    starts_at_iso: str,
    extra_labels: dict[str, str] | None = None,
    unit: str = "ratio",
) -> dict[str, Any]:
    """Build a standards-compliant AlertManager v2 alert dictionary (IC2)."""
    safe_alert_slug = slo_id.replace("-", "_").title()
    labels: dict[str, str] = {
        "alertname": f"SLO_{safe_alert_slug}_Violated",
        "severity": severity,
        "slo_id": slo_id,
        "slo_name": slo_name,
        "category": category,
        "service": "product-value-system",
    }
    if extra_labels:
        for key, val in extra_labels.items():
            labels[str(key)] = str(val)

    burn_str = "inf" if math.isinf(burn_rate) else f"{burn_rate:.2f}x"
    unit_suffix = "s" if unit == "seconds" else ""
    return {
        "labels": labels,
        "annotations": {
            "summary": f"SLO Violation: {slo_name}",
            "description": (
                f"Current: {current_value:.4f}{unit_suffix}, "
                f"Target: {target_value:.4f}{unit_suffix}, "
                f"Degradation: {degradation_pct:.1%}"
            ),
            "runbook_url": runbook_url,
            "error_budget_remaining": f"{error_budget_remaining:.1%}",
            "burn_rate": burn_str,
        },
        "startsAt": starts_at_iso,
        "generatorURL": runbook_url,
    }


class SLOAlertManager:
    """Dispatches SLO violation alerts to AlertManager ``/api/v2/alerts``.

    Implements Error Handling contract EH2:
    - Deduplicates identical ``(slo_id, severity)`` alerts inside ``dedup_window_seconds``.
    - Retries transient HTTP failures with bounded exponential backoff.
    - Buffers undelivered alerts up to ``max_buffer_size`` and logs locally when unreachable.
    - Drains pending alerts on the next successful call or explicit :meth:`flush_buffer`.
    """

    def __init__(
        self,
        alertmanager_url: str | None = None,
        *,
        api_path: str = "/api/v2/alerts",
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        retry_base_delay: float = 0.25,
        buffer_ttl_seconds: float = 300.0,
        max_buffer_size: int = 256,
        dedup_window_seconds: float = 0.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.alertmanager_url = alertmanager_url.rstrip("/") if alertmanager_url else None
        self.api_path = api_path if api_path.startswith("/") else f"/{api_path}"
        self.max_retries = max(1, max_retries)
        self.retry_base_delay = max(0.0, retry_base_delay)
        self.buffer_ttl_seconds = max(0.0, buffer_ttl_seconds)
        self.dedup_window_seconds = max(0.0, dedup_window_seconds)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._buffer: deque[BufferedAlert] = deque(maxlen=max_buffer_size)
        self._last_sent: dict[str, float] = {}
        self.delivered_count = 0
        self.fallback_logged_count = 0

    @property
    def pending_count(self) -> int:
        """Number of alerts currently buffered awaiting AlertManager recovery."""
        self._prune_expired()
        return len(self._buffer)

    def _prune_expired(self) -> None:
        if not self._buffer:
            return
        now = time.monotonic()
        while (
            self._buffer and (now - self._buffer[0].queued_at_monotonic) > self.buffer_ttl_seconds
        ):
            self._buffer.popleft()

    async def _post_batch(self, alerts: list[dict[str, Any]]) -> bool:
        if not self.alertmanager_url:
            for item in alerts:
                logger.warning(
                    "SLO alert (local fallback — no AlertManager configured): %s | %s | runbook=%s",
                    item["labels"].get("alertname"),
                    item["annotations"].get("description"),
                    item["annotations"].get("runbook_url"),
                )
                self.fallback_logged_count += 1
            return False

        endpoint = f"{self.alertmanager_url}{self.api_path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self._client.post(endpoint, json=alerts)
                response.raise_for_status()
                self.delivered_count += len(alerts)
                return True
            except (httpx.HTTPError, OSError) as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries and self.retry_base_delay > 0.0:
                    await asyncio.sleep(self.retry_base_delay * (2**attempt))

        logger.error(
            "AlertManager unreachable at %s after %d attempts (%s); buffered %d alert(s)",
            endpoint,
            self.max_retries,
            last_exc,
            len(alerts),
        )
        return False

    async def send_alert(self, payload: dict[str, Any], *, dedup_key: str | None = None) -> bool:
        """Send an alert (flushing buffered items first); queue locally on delivery failure."""
        labels = payload.get("labels") or {}
        key = dedup_key or f"{labels.get('slo_id', 'unknown')}:{labels.get('severity', 'unknown')}"
        now = time.monotonic()
        if self.dedup_window_seconds > 0.0:
            prev = self._last_sent.get(key)
            if prev is not None and (now - prev) < self.dedup_window_seconds:
                logger.debug("Suppressing duplicate SLO alert for %s within dedup window", key)
                return False

        if not self.alertmanager_url:
            await self._post_batch([payload])
            self._last_sent[key] = now
            return False

        await self.flush_buffer()
        sent = await self._post_batch([payload])
        if sent:
            self._last_sent[key] = now
            return True

        self._prune_expired()
        self._buffer.append(BufferedAlert(dedup_key=key, payload=payload, queued_at_monotonic=now))
        self.fallback_logged_count += 1
        return False

    async def flush_buffer(self) -> int:
        """Attempt to deliver all non-expired queued alerts; return count delivered."""
        self._prune_expired()
        if not self._buffer or not self.alertmanager_url:
            return 0
        snapshot = list(self._buffer)
        if await self._post_batch([item.payload for item in snapshot]):
            now = time.monotonic()
            for item in snapshot:
                self._last_sent[item.dedup_key] = now
            self._buffer.clear()
            return len(snapshot)
        return 0

    async def aclose(self) -> None:
        """Close the underlying ``httpx.AsyncClient`` if owned by this instance."""
        if self._owns_client:
            await self._client.aclose()
