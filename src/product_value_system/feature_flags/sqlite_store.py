"""Persistent SQLite and Deferred PostgreSQL Feature Flag repositories (Wave 13 / v5.4.0).

Ensures Feature Flags survive pod restarts across both local SQLite deployments and
multi-pod PostgreSQL deployments (eliminating volatile ``InMemoryFlagRepository`` defaults).
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.feature_flags.store import (
    FlagStorageUnavailableError,
    InMemoryFlagRepository,
    PostgresFlagRepository,
)

_SQLITE_FLAG_SCHEMA = """
CREATE TABLE IF NOT EXISTS feature_flags_state (
    state_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class SQLiteFlagRepository(InMemoryFlagRepository):
    """Durable SQLite-backed Feature Flag repository with full ``FlagRepository`` parity."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        super().__init__()
        self._db_path = str(db_path)
        self._db_lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._loaded = False

    def _connect_sync(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path != ":memory:":
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SQLITE_FLAG_SCHEMA)
            conn.commit()
            self._conn = conn
        return self._conn

    def _load_sync(self) -> dict[str, Any] | None:
        with self._db_lock:
            conn = self._connect_sync()
            row = conn.execute(
                "SELECT payload_json FROM feature_flags_state WHERE state_key = 'snapshot'"
            ).fetchone()
            if row is None:
                return None
            parsed = json.loads(str(row["payload_json"]))
            return parsed if isinstance(parsed, dict) else None

    def _persist_sync(self, payload: str) -> None:
        with self._db_lock:
            conn = self._connect_sync()
            conn.execute(
                """
                INSERT INTO feature_flags_state (state_key, payload_json, updated_at)
                VALUES ('snapshot', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(state_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (payload,),
            )
            conn.commit()

    async def initialize(self) -> None:
        """Load persisted feature flags from SQLite into the repository."""
        snap = await asyncio.to_thread(self._load_sync)
        async with self._lock:
            if snap and not self._loaded:
                self._next_flag_id = int(snap.get("next_flag_id", 1))
                self._next_rule_id = int(snap.get("next_rule_id", 1))
                self._next_rollout_id = int(snap.get("next_rollout_id", 1))
                self._next_variant_id = int(snap.get("next_variant_id", 1))
                self._next_audit_id = int(snap.get("next_audit_id", 1))
                self._flags = dict(snap.get("flags", {}))
                self._rules = defaultdict(
                    list, {int(k): list(v) for k, v in snap.get("rules", {}).items()}
                )
                self._rollouts = {
                    int(k): dict(v)
                    for k, v in snap.get("rollouts", {}).items()
                    if isinstance(v, dict)
                }
                self._variants = defaultdict(
                    list, {int(k): list(v) for k, v in snap.get("variants", {}).items()}
                )
                self._evaluations = defaultdict(
                    list,
                    {
                        int(k): [self._restore_eval(dict(ev)) for ev in v]
                        for k, v in snap.get("evaluations", {}).items()
                    },
                )
                self._audit = defaultdict(
                    list, {int(k): list(v) for k, v in snap.get("audit", {}).items()}
                )
            self._loaded = True

    @staticmethod
    def _restore_eval(ev: dict[str, Any]) -> dict[str, Any]:
        ts = ev.get("timestamp")
        if isinstance(ts, str):
            try:
                parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                ev["timestamp"] = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
            except ValueError:
                ev["timestamp"] = datetime.now(UTC)
        return ev

    async def _flush(self) -> None:
        async with self._lock:
            snapshot = {
                "next_flag_id": self._next_flag_id,
                "next_rule_id": self._next_rule_id,
                "next_rollout_id": self._next_rollout_id,
                "next_variant_id": self._next_variant_id,
                "next_audit_id": self._next_audit_id,
                "flags": self._flags,
                "rules": {str(k): v for k, v in self._rules.items()},
                "rollouts": {str(k): v for k, v in self._rollouts.items()},
                "variants": {str(k): v for k, v in self._variants.items()},
                "evaluations": {str(k): v[-500:] for k, v in self._evaluations.items()},
                "audit": {str(k): v[-200:] for k, v in self._audit.items()},
            }
        payload = json.dumps(
            snapshot, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v)
        )
        await asyncio.to_thread(self._persist_sync, payload)

    async def create_flag(
        self, payload: Mapping[str, Any], *, changed_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Create a feature flag and flush state durably to SQLite."""
        res = await super().create_flag(payload, changed_by=changed_by, reason=reason)
        await self._flush()
        return res

    async def update_flag(
        self,
        flag_key: str,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Update a feature flag and flush state durably to SQLite."""
        res = await super().update_flag(flag_key, payload, changed_by=changed_by, reason=reason)
        await self._flush()
        return res

    async def toggle_flag(
        self,
        flag_key: str,
        enabled: bool | None,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Toggle a feature flag and flush state durably to SQLite."""
        res = await super().toggle_flag(flag_key, enabled, changed_by=changed_by, reason=reason)
        await self._flush()
        return res

    async def delete_flag(
        self, flag_key: str, *, changed_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Soft-delete a feature flag and flush state durably to SQLite."""
        res = await super().delete_flag(flag_key, changed_by=changed_by, reason=reason)
        await self._flush()
        return res

    async def replace_targeting_rules(
        self,
        flag_key: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Replace targeting rules and flush state durably to SQLite."""
        res = await super().replace_targeting_rules(
            flag_key, rules, changed_by=changed_by, reason=reason
        )
        await self._flush()
        return res

    async def record_evaluation(
        self,
        flag_key: str,
        *,
        user_id: str,
        variant: str | None,
        enabled: bool,
        reason: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Record a flag evaluation and flush state durably to SQLite."""
        await super().record_evaluation(
            flag_key,
            user_id=user_id,
            variant=variant,
            enabled=enabled,
            reason=reason,
            timestamp=timestamp,
        )
        await self._flush()

    async def close(self) -> None:
        """Close the backing SQLite connection cleanly."""

        def _close() -> None:
            with self._db_lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)


class DeferredPostgresFlagRepository:
    """Lazy ``PostgresFlagRepository`` sharing a lifespan-managed ``PostgresDatabase`` pool."""

    def __init__(self, database: Any) -> None:
        self._db = database
        self._delegate: PostgresFlagRepository | None = None

    def _require_delegate(self) -> PostgresFlagRepository:
        if self._delegate is not None:
            return self._delegate
        pool = getattr(self._db, "_pool", None)
        if pool is None:
            raise FlagStorageUnavailableError(
                "PostgreSQL pool not initialized yet; wait for ASGI lifespan startup."
            )
        self._delegate = PostgresFlagRepository(pool)
        return self._delegate

    async def initialize(self) -> None:
        """Bind to the initialized ``PostgresDatabase`` pool when available."""
        pool = getattr(self._db, "_pool", None)
        if pool is not None:
            self._delegate = PostgresFlagRepository(pool)

    async def close(self) -> None:
        """Detach delegate without closing the shared ``PostgresDatabase`` pool."""
        self._delegate = None

    async def list_flags(self, **kwargs: Any) -> list[dict[str, Any]]:
        """List all non-deleted feature flags from PostgreSQL."""
        return await self._require_delegate().list_flags(**kwargs)

    async def get_flag(self, flag_key: str) -> dict[str, Any]:
        """Fetch full flag details from PostgreSQL."""
        return await self._require_delegate().get_flag(flag_key)

    async def create_flag(
        self, payload: Mapping[str, Any], *, changed_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Create a feature flag inside PostgreSQL."""
        return await self._require_delegate().create_flag(
            payload, changed_by=changed_by, reason=reason
        )

    async def update_flag(
        self,
        flag_key: str,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Update a feature flag inside PostgreSQL."""
        return await self._require_delegate().update_flag(
            flag_key, payload, changed_by=changed_by, reason=reason
        )

    async def toggle_flag(
        self,
        flag_key: str,
        enabled: bool | None,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Toggle a feature flag inside PostgreSQL."""
        return await self._require_delegate().toggle_flag(
            flag_key, enabled, changed_by=changed_by, reason=reason
        )

    async def delete_flag(
        self, flag_key: str, *, changed_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Soft-delete a feature flag inside PostgreSQL."""
        return await self._require_delegate().delete_flag(
            flag_key, changed_by=changed_by, reason=reason
        )

    async def replace_targeting_rules(
        self,
        flag_key: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Replace targeting rules inside PostgreSQL."""
        return await self._require_delegate().replace_targeting_rules(
            flag_key, rules, changed_by=changed_by, reason=reason
        )

    async def record_evaluation(
        self,
        flag_key: str,
        *,
        user_id: str,
        variant: str | None,
        enabled: bool,
        reason: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Record a feature flag evaluation inside PostgreSQL."""
        await self._require_delegate().record_evaluation(
            flag_key,
            user_id=user_id,
            variant=variant,
            enabled=enabled,
            reason=reason,
            timestamp=timestamp,
        )

    async def get_analytics(
        self,
        flag_key: str,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Fetch feature flag analytics from PostgreSQL."""
        return await self._require_delegate().get_analytics(
            flag_key, start_date=start_date, end_date=end_date
        )

    async def get_audit_log(self, flag_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Fetch feature flag audit history from PostgreSQL."""
        return await self._require_delegate().get_audit_log(flag_key, limit=limit)

    async def ping(self) -> bool:
        """Check PostgreSQL flag repository connectivity."""
        return await self._require_delegate().ping()


__all__ = ["DeferredPostgresFlagRepository", "SQLiteFlagRepository"]
