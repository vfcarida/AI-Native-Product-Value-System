"""Real-time IDP SSE Event Bus & Autonomous Background Scheduler (Wave 15 / v5.6.0).

Provides:
- ``IDPEventBus``: tenant-isolated in-process pub/sub with bounded replay buffer
  (``Last-Event-ID`` support) for W3C Server-Sent Events (``GET /api/v1/idp/events/stream``).
- ``IDPBackgroundScheduler``: periodic autonomous sweeps executing ephemeral TTL cleanup,
  Campaign SLA deadline monitoring, and optional signed webhook alerting.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import uuid
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from product_value_system.idp.evaluator import evaluate_campaign
from product_value_system.idp.executors import compute_hmac_signature, validate_outbound_url
from product_value_system.persistence.idp_models import now_iso

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IDPEvent:
    """Single tenant-scoped real-time IDP lifecycle event."""

    seq: int
    tenant_id: str
    event_type: str
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize event to a JSON-safe dictionary."""
        return {
            "seq": self.seq,
            "tenant_id": self.tenant_id,
            "event_type": self.event_type,
            "payload": dict(self.payload),
            "created_at": self.created_at,
        }

    def format_sse(self) -> str:
        """Render event in W3C Server-Sent Events wire format."""
        data_json = json.dumps(self.to_dict(), separators=(",", ":"))
        return f"id: {self.seq}\nevent: {self.event_type}\ndata: {data_json}\n\n"


class IDPEventBus:
    """Tenant-scoped real-time fan-out event bus for IDP Catalog, Actions & Automations."""

    def __init__(
        self,
        *,
        history_per_tenant: int = 100,
        redis_client: Any | None = None,
        channel_prefix: str = "pvs:idp:",
        pod_id: str | None = None,
    ) -> None:
        self._seq = 0
        self._history_size = max(10, int(history_per_tenant))
        self._redis = redis_client
        self._channel_prefix = channel_prefix
        self._pod_id = pod_id or f"pod-{uuid.uuid4().hex[:8]}"
        self._history: dict[str, deque[IDPEvent]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[IDPEvent]]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    def set_redis_client(self, redis_client: Any | None) -> None:
        """Attach or detach an async Redis client for cross-pod pub/sub fan-out."""
        self._redis = redis_client

    def _deliver_local(self, event: IDPEvent) -> None:
        buf = self._history.setdefault(event.tenant_id, deque(maxlen=self._history_size))
        buf.append(event)
        for queue in list(self._subscribers.get(event.tenant_id, set())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.debug(
                    "Dropping slow IDP SSE subscriber event for tenant %s", event.tenant_id
                )

    def _schedule_redis_publish(self, event: IDPEvent) -> None:
        redis_client = self._redis
        if redis_client is None:
            return
        channel = f"{self._channel_prefix}{event.tenant_id}"
        envelope = json.dumps(
            {"origin_pod": self._pod_id, "event": event.to_dict()},
            separators=(",", ":"),
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _send() -> None:
            try:
                await redis_client.publish(channel, envelope)
            except Exception as exc:
                logger.warning("Redis IDP pub/sub publish failed: %s", exc)

        task = loop.create_task(_send())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def ingest_remote_message(self, raw_json: str) -> IDPEvent | None:
        """Deliver a Redis pub/sub IDP event from a peer pod into local SSE queues."""
        with contextlib.suppress(Exception):
            data = json.loads(raw_json)
            if not isinstance(data, dict) or data.get("origin_pod") == self._pod_id:
                return None
            raw_evt = data.get("event")
            if not isinstance(raw_evt, dict):
                return None
            tenant_id = str(raw_evt.get("tenant_id", ""))
            event_type = str(raw_evt.get("event_type", ""))
            if not tenant_id or not event_type:
                return None
            self._seq = max(self._seq + 1, int(raw_evt.get("seq", self._seq + 1)))
            event = IDPEvent(
                seq=self._seq,
                tenant_id=tenant_id,
                event_type=event_type,
                payload=dict(raw_evt.get("payload") or {}),
                created_at=str(raw_evt.get("created_at") or now_iso()),
            )
            self._deliver_local(event)
            return event
        return None

    def publish(
        self,
        tenant_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> IDPEvent:
        """Publish a tenant-scoped event to replay history, local queues, and Redis."""
        self._seq += 1
        event = IDPEvent(
            seq=self._seq,
            tenant_id=tenant_id,
            event_type=event_type,
            payload=dict(payload or {}),
        )
        self._deliver_local(event)
        self._schedule_redis_publish(event)
        return event

    def recent_events(self, tenant_id: str, *, after_seq: int = 0) -> list[IDPEvent]:
        """Return buffered tenant events with sequence greater than ``after_seq``."""
        return [ev for ev in self._history.get(tenant_id, ()) if ev.seq > after_seq]

    async def subscribe_sse(
        self,
        tenant_id: str,
        *,
        last_event_id: int | None = None,
        max_events: int | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[str]:
        """Yield W3C SSE frames for ``tenant_id`` with optional ``Last-Event-ID`` replay."""
        queue: asyncio.Queue[IDPEvent] = asyncio.Queue(maxsize=128)
        subs = self._subscribers.setdefault(tenant_id, set())
        subs.add(queue)
        emitted = 0
        try:
            connected = IDPEvent(
                seq=self._seq,
                tenant_id=tenant_id,
                event_type="idp.connected",
                payload={"tenant_id": tenant_id, "subscribers": len(subs)},
            )
            yield connected.format_sse()
            emitted += 1
            if max_events is not None and emitted >= max_events:
                return

            if last_event_id is not None:
                for past in self.recent_events(tenant_id, after_seq=last_event_id):
                    yield past.format_sse()
                    emitted += 1
                    if max_events is not None and emitted >= max_events:
                        return

            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    yield event.format_sse()
                    emitted += 1
                    if max_events is not None and emitted >= max_events:
                        return
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(tenant_id, None)

    def get_stats(self) -> dict[str, Any]:
        """Return live subscriber and sequence telemetry."""
        return {
            "total_events": self._seq,
            "active_subscribers": sum(len(s) for s in self._subscribers.values()),
            "active_tenants": sorted(self._subscribers.keys()),
        }


def _parse_iso_dt(raw: str | None) -> datetime | None:
    """Parse an ISO-8601 date or timestamp string into a UTC-aware ``datetime``."""
    if not raw or not raw.strip():
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class IDPBackgroundScheduler:
    """Autonomous background scheduler for IDP TTL cleanup and Campaign SLA alerts."""

    def __init__(
        self,
        *,
        idp_store: Any,
        event_bus: IDPEventBus | None = None,
        interval_seconds: float = 60.0,
        sla_warning_days: int = 7,
        sla_alert_webhook_url: str = "",
        webhook_signing_secret: str = "",
        allowed_hosts: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
        retrospective_store: Any | None = None,
        redis_client: Any | None = None,
        pod_id: str | None = None,
        lock_key: str = "pvs:idp:scheduler:leader",
        lock_ttl_seconds: int = 55,
    ) -> None:
        self._store = idp_store
        self._event_bus = event_bus
        self._retrospective_store = retrospective_store
        self._redis = redis_client
        self._pod_id = pod_id or f"pod-{uuid.uuid4().hex[:8]}"
        self._lock_key = lock_key
        self._lock_ttl_seconds = max(5, int(lock_ttl_seconds))
        self.interval_seconds = max(1.0, float(interval_seconds))
        self.sla_warning_days = max(1, int(sla_warning_days))
        self._sla_webhook_url = (
            sla_alert_webhook_url or os.environ.get("PVS_SLA_ALERT_WEBHOOK_URL", "")
        ).strip()
        self._signing_secret = (
            webhook_signing_secret or os.environ.get("PVS_ACTION_WEBHOOK_SECRET", "")
        ).strip()
        self._allowed_hosts = allowed_hosts
        self._transport = transport
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self.last_sweep_at: str | None = None
        self.total_sweeps: int = 0
        self.total_expired_cleaned: int = 0
        self.total_sla_alerts: int = 0

    def start(self) -> None:
        """Start the periodic asyncio scheduler loop if not already running."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="pvs-idp-scheduler")

    async def stop(self) -> None:
        """Gracefully cancel and await the background scheduler loop."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def set_redis_client(self, redis_client: Any | None) -> None:
        """Attach or detach an async Redis client for distributed leader election."""
        self._redis = redis_client

    async def acquire_leader_lock(self) -> bool:
        """Acquire an atomic Redis ``SET NX EX`` leader lease before sweeping.

        Returns ``True`` unconditionally in single-node mode when Redis is unset.
        """
        if self._redis is None:
            return True
        try:
            acquired = await self._redis.set(
                self._lock_key,
                self._pod_id,
                nx=True,
                ex=self._lock_ttl_seconds,
            )
            return bool(acquired)
        except Exception as exc:
            logger.warning("Redis scheduler leader lock failed (%s); skipping sweep", exc)
            return False

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                if await self.acquire_leader_lock():
                    await self.run_sweep()
            except Exception as exc:
                logger.warning("IDP background sweep failed: %s", exc)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)

    async def _sweep_ttl_for_tenant(self, tenant_id: str, now: datetime) -> list[str]:
        """Delete expired ephemeral entities for ``tenant_id`` and update TTL automations."""
        cleaned: list[str] = []
        entities = await self._store.list_entities(tenant_id=tenant_id)
        for ent in entities:
            exp_dt = _parse_iso_dt(ent.ttl_expires_at)
            if exp_dt is not None and exp_dt < now:
                deleted = await self._store.delete_entity(
                    ent.blueprint_id, ent.identifier, tenant_id=tenant_id
                )
                if deleted:
                    cleaned.append(f"{ent.blueprint_id}/{ent.identifier}")
                    if self._event_bus is not None:
                        self._event_bus.publish(
                            tenant_id,
                            "entity.deleted",
                            {
                                "blueprint_id": ent.blueprint_id,
                                "identifier": ent.identifier,
                                "reason": "ttl_expired",
                            },
                        )

        if cleaned:
            autos = await self._store.list_automations(tenant_id=tenant_id)
            for auto in autos:
                if auto.enabled and auto.action_config.get("operation") == "cleanup_expired_ttl":
                    auto.run_count += 1
                    auto.last_triggered_at = now_iso()
                    await self._store.upsert_automation(auto)
                    if self._event_bus is not None:
                        self._event_bus.publish(
                            tenant_id,
                            "automation.triggered",
                            {
                                "automation_id": auto.automation_id,
                                "title": auto.title,
                                "affected_entities": cleaned,
                            },
                        )
        return cleaned

    async def _dispatch_sla_webhook(self, alert: dict[str, Any]) -> bool:
        """Send an HMAC-signed SLA alert webhook when configured and SSRF-safe."""
        if not self._sla_webhook_url:
            return False
        try:
            url = validate_outbound_url(
                self._sla_webhook_url,
                allowed_hosts=self._allowed_hosts,
                allow_http=bool(self._allowed_hosts),
                resolve_dns=self._transport is None,
            )
            body = json.dumps(alert, separators=(",", ":"), sort_keys=True).encode("utf-8")
            headers = {"Content-Type": "application/json", "User-Agent": "PVS-IDP-Scheduler/5.6"}
            if self._signing_secret:
                headers["X-PVS-Signature-256"] = compute_hmac_signature(body, self._signing_secret)
            kwargs: dict[str, Any] = {
                "timeout": httpx.Timeout(8.0),
                "follow_redirects": False,
            }
            if self._transport is not None:
                kwargs["transport"] = self._transport
            async with httpx.AsyncClient(**kwargs) as client:
                resp = await client.post(url, content=body, headers=headers)
                return 200 <= resp.status_code < 300
        except Exception as exc:
            logger.warning("SLA webhook alert failed: %s", exc)
            return False

    async def _sweep_campaign_slas_for_tenant(
        self, tenant_id: str, now: datetime
    ) -> list[dict[str, Any]]:
        """Identify active campaigns approaching/past SLA deadline with non-compliant entities."""
        campaigns = await self._store.list_campaigns(tenant_id=tenant_id)
        if not campaigns:
            return []
        scorecards = {
            sc.scorecard_id: sc for sc in await self._store.list_scorecards(tenant_id=tenant_id)
        }
        entities = await self._store.list_entities(tenant_id=tenant_id)
        alerts: list[dict[str, Any]] = []
        for camp in campaigns:
            if camp.status != "active":
                continue
            sc = scorecards.get(camp.scorecard_id)
            if sc is None:
                continue
            due_dt = _parse_iso_dt(camp.due_date)
            days_remaining = (due_dt - now).days if due_dt is not None else 999
            if days_remaining > self.sla_warning_days:
                continue
            ev = evaluate_campaign(camp, sc, entities)
            if float(ev.get("compliance_pct", 100.0)) >= 100.0:
                continue
            alert = {
                "tenant_id": tenant_id,
                "campaign_id": camp.campaign_id,
                "title": camp.title,
                "days_remaining": days_remaining,
                "overdue": days_remaining < 0,
                "compliance_pct": ev["compliance_pct"],
                "failing_entities": ev.get("failing_entities", []),
            }
            alert["webhook_delivered"] = await self._dispatch_sla_webhook(alert)
            alerts.append(alert)
            if self._event_bus is not None:
                self._event_bus.publish(tenant_id, "campaign.sla_alert", alert)
        return alerts

    async def run_sweep(self, *, tenant_id: str | None = None) -> dict[str, Any]:
        """Execute one full TTL cleanup + Campaign SLA check across one or all tenants."""
        now = datetime.now(UTC)
        if tenant_id:
            tenants = [tenant_id]
        elif hasattr(self._store, "list_tenant_ids"):
            tenants = list(await self._store.list_tenant_ids())
        else:
            tenants = ["default"]

        expired_all: list[str] = []
        alerts_all: list[dict[str, Any]] = []
        retro_seeded = 0
        for tid in tenants:
            expired_all.extend(await self._sweep_ttl_for_tenant(tid, now))
            alerts_all.extend(await self._sweep_campaign_slas_for_tenant(tid, now))
            if self._retrospective_store is not None:
                await self._retrospective_store.ensure_seeded(tid)
                retro_seeded += 1

        self.last_sweep_at = now_iso()
        self.total_sweeps += 1
        self.total_expired_cleaned += len(expired_all)
        self.total_sla_alerts += len(alerts_all)
        return {
            "swept_at": self.last_sweep_at,
            "tenants_checked": tenants,
            "expired_cleaned": expired_all,
            "sla_alerts": alerts_all,
            "retrospective_tenants_checked": retro_seeded,
        }

    def get_status(self) -> dict[str, Any]:
        """Return scheduler operational telemetry."""
        return {
            "running": self._task is not None and not self._task.done(),
            "interval_seconds": self.interval_seconds,
            "sla_warning_days": self.sla_warning_days,
            "last_sweep_at": self.last_sweep_at,
            "total_sweeps": self.total_sweeps,
            "total_expired_cleaned": self.total_expired_cleaned,
            "total_sla_alerts": self.total_sla_alerts,
            "event_bus": self._event_bus.get_stats() if self._event_bus is not None else {},
        }


__all__ = [
    "IDPBackgroundScheduler",
    "IDPEvent",
    "IDPEventBus",
]
