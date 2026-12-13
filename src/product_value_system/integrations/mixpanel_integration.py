"""
Mixpanel Product Analytics Outcome Connector (W7-03 / CAP-003).

Provides post-launch product outcome queries and recommendation telemetry ingestion:
- Event volume & funnel queries (``ai_recommendation_generated``, ``feature_adopted``)
- 7-day feature adoption rate calculation
- 30-day cohort retention calculation
- PII redaction on custom event properties before storage
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from product_value_system.integrations.product_analytics import redact_feedback_pii
from product_value_system.secrets.vault_client import resolve_secret

_SAFE_EVENT_RE = re.compile(r"^[A-Za-z0-9_.: -]{1,120}$")


@dataclass(frozen=True)
class MixpanelOutcomeSnapshot:
    """Normalized product analytics outcome snapshot retrieved from Mixpanel."""

    event_name: str
    metric_name: str
    value: float
    sample_size: int
    window_days: int
    measured_at: datetime
    metadata: dict[str, Any]


class MixpanelOutcomeClient:
    """Async Mixpanel Query & Track API connector for outcome measurement."""

    def __init__(
        self,
        project_id: str = "default",
        *,
        service_account_user: str | None = None,
        service_account_secret: str | None = None,
        base_url: str = "https://mixpanel.com",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_secret = resolve_secret(
            vault_path="product-value-system/mixpanel",
            key="api_secret",
            env_vars=("MIXPANEL_API_SECRET", "MIXPANEL_SERVICE_SECRET"),
            explicit=service_account_secret,
        )
        headers: dict[str, str] = {"Accept": "application/json", "Content-Type": "application/json"}
        if resolved_secret:
            user = service_account_user or "pvs-service"
            raw_auth = f"{user}:{resolved_secret}".encode()
            headers["Authorization"] = f"Basic {base64.b64encode(raw_auth).decode('ascii')}"

        client_kwargs: dict[str, Any] = {
            "base_url": base_url.rstrip("/"),
            "headers": headers,
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport

        self.project_id = str(project_id)
        self._client = httpx.AsyncClient(**client_kwargs)

    @staticmethod
    def _validate_event_name(event_name: str) -> str:
        cleaned = event_name.strip()
        if not _SAFE_EVENT_RE.match(cleaned):
            raise ValueError(f"Invalid Mixpanel event name: {event_name!r}")
        return cleaned

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self._client.aclose()

    async def query_events(
        self,
        event_name: str,
        *,
        days: int = 30,
    ) -> dict[str, Any]:
        """Query aggregate daily event counts over the past ``days`` days."""
        safe_event = self._validate_event_name(event_name)
        end_dt = datetime.now(UTC)
        start_dt = end_dt - timedelta(days=max(1, int(days)))
        resp = await self._client.get(
            "/api/query/events",
            params={
                "project_id": self.project_id,
                "event": f'["{safe_event}"]',
                "type": "general",
                "unit": "day",
                "from_date": start_dt.strftime("%Y-%m-%d"),
                "to_date": end_dt.strftime("%Y-%m-%d"),
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        values = payload.get("data", {}).get("values", {}).get(safe_event, {})
        total = int(sum(int(v) for v in values.values())) if isinstance(values, dict) else 0
        return {
            "event": safe_event,
            "days": days,
            "total_events": total,
            "daily_series": dict(values) if isinstance(values, dict) else {},
        }

    async def fetch_feature_adoption_rate(
        self,
        feature_event: str,
        *,
        active_users_event: str = "app_session",
        window_days: int = 7,
    ) -> MixpanelOutcomeSnapshot:
        """Compute feature adoption rate = adopting users / active users over ``window_days``."""
        adopters = await self.query_events(feature_event, days=window_days)
        active = await self.query_events(active_users_event, days=window_days)
        denom = max(1, int(active["total_events"]))
        rate = min(1.0, float(adopters["total_events"]) / denom)
        return MixpanelOutcomeSnapshot(
            event_name=feature_event,
            metric_name="feature_adoption_rate_7d",
            value=round(rate, 4),
            sample_size=int(active["total_events"]),
            window_days=window_days,
            measured_at=datetime.now(UTC),
            metadata={
                "source": "mixpanel_analytics",
                "adopters": int(adopters["total_events"]),
                "active_users": int(active["total_events"]),
            },
        )

    async def fetch_cohort_retention(
        self,
        signup_event: str = "user_onboarded",
        return_event: str = "core_action_completed",
        *,
        window_days: int = 30,
    ) -> MixpanelOutcomeSnapshot:
        """Compute cohort retention ratio from Mixpanel retention query API."""
        safe_signup = self._validate_event_name(signup_event)
        safe_return = self._validate_event_name(return_event)
        end_dt = datetime.now(UTC)
        start_dt = end_dt - timedelta(days=max(1, int(window_days)))
        resp = await self._client.get(
            "/api/query/retention",
            params={
                "project_id": self.project_id,
                "born_event": safe_signup,
                "event": safe_return,
                "from_date": start_dt.strftime("%Y-%m-%d"),
                "to_date": end_dt.strftime("%Y-%m-%d"),
                "retention_type": "birth",
            },
        )
        resp.raise_for_status()
        cohorts = resp.json()
        total_born = 0
        total_retained = 0
        if isinstance(cohorts, dict):
            for entry in cohorts.values():
                if isinstance(entry, dict):
                    first = int(entry.get("first", 0))
                    counts = entry.get("counts", [])
                    retained = int(counts[-1]) if counts else 0
                    total_born += first
                    total_retained += min(first, retained)
        rate = (total_retained / total_born) if total_born > 0 else 0.0
        return MixpanelOutcomeSnapshot(
            event_name=safe_return,
            metric_name="day_30_user_retention_rate",
            value=round(rate, 4),
            sample_size=total_born,
            window_days=window_days,
            measured_at=datetime.now(UTC),
            metadata={
                "source": "mixpanel_analytics",
                "born_users": total_born,
                "retained_users": total_retained,
            },
        )

    def sanitize_outcome_event(self, event_payload: dict[str, Any]) -> dict[str, Any]:
        """Scrub email/phone PII from free-text properties before publishing outcome events."""
        sanitized: dict[str, Any] = {}
        for k, v in event_payload.items():
            if isinstance(v, str):
                sanitized[k] = redact_feedback_pii(v)
            else:
                sanitized[k] = v
        return sanitized


__all__ = [
    "MixpanelOutcomeClient",
    "MixpanelOutcomeSnapshot",
]
