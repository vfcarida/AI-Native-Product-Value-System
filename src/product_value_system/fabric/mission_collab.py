"""Real-Time Multiplayer Mission Presence & Live Worker Log Streaming Hub (Wave 21 / v6.2.0).

Provides tenant-scoped multiplayer collaboration state for ``/missions``:
- Reviewer presence tracking (active user, role, focused milestone, inline cursor line)
  with deterministic TTL expiry.
- Bounded per-mission worker log ring buffer.
- Async pub/sub fan-out powering ``GET /api/v1/missions/{mission_id}/stream`` SSE frames.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class PresenceParticipant:
    """One active human or agent participant collaborating on a Mission."""

    user_id: str
    role: str
    active_milestone_id: str | None = None
    cursor_line: int | None = None
    last_seen_at: str = field(default_factory=_now_iso)
    _monotonic_ts: float = field(default_factory=time.monotonic, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize participant presence to a JSON-safe dictionary."""
        return {
            "user_id": self.user_id,
            "role": self.role,
            "active_milestone_id": self.active_milestone_id,
            "cursor_line": self.cursor_line,
            "last_seen_at": self.last_seen_at,
        }


@dataclass(frozen=True)
class MissionStreamEvent:
    """One tenant-scoped real-time Mission SSE frame."""

    event_id: str
    event_type: str  # mission.connected | presence.updated | worker.log | visual_proof.captured
    mission_id: str
    payload: dict[str, Any]
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize stream event to a JSON-safe dictionary."""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "mission_id": self.mission_id,
            "payload": dict(self.payload),
            "created_at": self.created_at,
        }


class MissionCollaborationHub:
    """Tenant-scoped presence, worker log ring buffer, and Redis-capable SSE broker."""

    def __init__(
        self,
        *,
        presence_ttl_seconds: float = 120.0,
        max_logs: int = 80,
        redis_client: Any | None = None,
        channel_prefix: str = "pvs:mission:",
        pod_id: str | None = None,
    ) -> None:
        self._presence_ttl = presence_ttl_seconds
        self._max_logs = max_logs
        self._redis = redis_client
        self._channel_prefix = channel_prefix
        self._pod_id = pod_id or f"pod-{uuid.uuid4().hex[:8]}"
        self._presence: dict[tuple[str, str], dict[str, PresenceParticipant]] = {}
        self._logs: dict[tuple[str, str], deque[dict[str, Any]]] = {}
        self._subscribers: dict[tuple[str, str], set[asyncio.Queue[MissionStreamEvent]]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    def set_redis_client(self, redis_client: Any | None) -> None:
        """Attach or detach an async Redis client for cross-pod pub/sub fan-out."""
        self._redis = redis_client

    def _prune_presence(self, key: tuple[str, str]) -> dict[str, PresenceParticipant]:
        now_m = time.monotonic()
        bucket = self._presence.setdefault(key, {})
        expired = [
            uid for uid, p in bucket.items() if (now_m - p._monotonic_ts) > self._presence_ttl
        ]
        for uid in expired:
            bucket.pop(uid, None)
        return bucket

    def upsert_presence(
        self,
        *,
        tenant_id: str,
        mission_id: str,
        user_id: str,
        role: str = "reviewer",
        active_milestone_id: str | None = None,
        cursor_line: int | None = None,
    ) -> list[dict[str, Any]]:
        """Record a reviewer heartbeat/cursor update and broadcast active presence."""
        key = (tenant_id, mission_id)
        bucket = self._prune_presence(key)
        bucket[user_id] = PresenceParticipant(
            user_id=user_id,
            role=role,
            active_milestone_id=active_milestone_id,
            cursor_line=cursor_line,
        )
        participants = [p.to_dict() for p in bucket.values()]
        self.publish(
            tenant_id=tenant_id,
            mission_id=mission_id,
            event_type="presence.updated",
            payload={"participants": participants, "active_count": len(participants)},
        )
        return participants

    def list_presence(self, *, tenant_id: str, mission_id: str) -> list[dict[str, Any]]:
        """Return currently active reviewers for a tenant-scoped mission."""
        bucket = self._prune_presence((tenant_id, mission_id))
        return [p.to_dict() for p in bucket.values()]

    def append_log(
        self,
        *,
        tenant_id: str,
        mission_id: str,
        milestone_id: str,
        message: str,
        level: str = "info",
        actor: str = "mission-worker",
    ) -> dict[str, Any]:
        """Append a worker or operator log line and broadcast to live SSE clients."""
        key = (tenant_id, mission_id)
        entry = {
            "log_id": f"mlg_{uuid.uuid4().hex[:8]}",
            "milestone_id": milestone_id,
            "level": level.lower(),
            "actor": actor,
            "message": message,
            "created_at": _now_iso(),
        }
        buf = self._logs.setdefault(key, deque(maxlen=self._max_logs))
        buf.append(entry)
        self.publish(
            tenant_id=tenant_id,
            mission_id=mission_id,
            event_type="worker.log",
            payload=entry,
        )
        return entry

    def list_logs(self, *, tenant_id: str, mission_id: str) -> list[dict[str, Any]]:
        """Return recent worker logs for a tenant-scoped mission."""
        return list(self._logs.get((tenant_id, mission_id), ()))

    def _deliver_local(
        self, tenant_id: str, mission_id: str, evt: MissionStreamEvent
    ) -> None:
        for q in list(self._subscribers.get((tenant_id, mission_id), ())):
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                pass

    def _schedule_redis_publish(
        self, tenant_id: str, mission_id: str, evt: MissionStreamEvent
    ) -> None:
        redis_client = self._redis
        if redis_client is None:
            return
        channel = f"{self._channel_prefix}{tenant_id}:{mission_id}"
        envelope = json.dumps(
            {
                "origin_pod": self._pod_id,
                "tenant_id": tenant_id,
                "event": evt.to_dict(),
            },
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
                logger.warning("Redis mission pub/sub publish failed: %s", exc)

        task = loop.create_task(_send())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def ingest_remote_message(self, raw_json: str) -> MissionStreamEvent | None:
        """Deliver a Redis pub/sub message received from another pod to local subscribers."""
        with contextlib.suppress(Exception):
            data = json.loads(raw_json)
            if not isinstance(data, dict) or data.get("origin_pod") == self._pod_id:
                return None
            tenant_id = str(data.get("tenant_id", ""))
            raw_evt = data.get("event")
            if not tenant_id or not isinstance(raw_evt, dict):
                return None
            evt = MissionStreamEvent(
                event_id=str(raw_evt.get("event_id", f"mev_{uuid.uuid4().hex[:10]}")),
                event_type=str(raw_evt.get("event_type", "worker.log")),
                mission_id=str(raw_evt.get("mission_id", "")),
                payload=dict(raw_evt.get("payload") or {}),
                created_at=str(raw_evt.get("created_at") or _now_iso()),
            )
            if not evt.mission_id:
                return None
            self._deliver_local(tenant_id, evt.mission_id, evt)
            return evt
        return None

    def publish(
        self,
        *,
        tenant_id: str,
        mission_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> MissionStreamEvent:
        """Broadcast a real-time event locally and via Redis pub/sub when configured."""
        evt = MissionStreamEvent(
            event_id=f"mev_{uuid.uuid4().hex[:10]}",
            event_type=event_type,
            mission_id=mission_id,
            payload=payload,
        )
        self._deliver_local(tenant_id, mission_id, evt)
        self._schedule_redis_publish(tenant_id, mission_id, evt)
        return evt

    def subscribe(
        self, *, tenant_id: str, mission_id: str
    ) -> asyncio.Queue[MissionStreamEvent]:
        """Register an async subscriber queue for ``(tenant_id, mission_id)``."""
        q: asyncio.Queue[MissionStreamEvent] = asyncio.Queue(maxsize=100)
        self._subscribers.setdefault((tenant_id, mission_id), set()).add(q)
        return q

    def unsubscribe(
        self,
        *,
        tenant_id: str,
        mission_id: str,
        queue: asyncio.Queue[MissionStreamEvent],
    ) -> None:
        """Remove a closed subscriber queue cleanly."""
        subs = self._subscribers.get((tenant_id, mission_id))
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop((tenant_id, mission_id), None)


__all__ = [
    "MissionCollaborationHub",
    "MissionStreamEvent",
    "PresenceParticipant",
]
