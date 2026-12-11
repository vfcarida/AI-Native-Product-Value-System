"""Durable saga state persistence supporting memory, SQLite WAL, and PostgreSQL (W5-01)."""

from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from product_value_system.orchestrator.saga_exceptions import (
    SagaAlreadyExistsError,
    SagaNotFoundError,
    SagaOptimisticLockError,
    SagaPersistenceError,
)
from product_value_system.orchestrator.saga_state_machine import SagaState, StepStatus

StorageKind = Literal["memory", "sqlite", "postgresql"]

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sagas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    saga_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    error TEXT,
    metadata TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_sagas_status ON sagas (status);
CREATE INDEX IF NOT EXISTS idx_sagas_updated_at ON sagas (updated_at);

CREATE TABLE IF NOT EXISTS saga_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    saga_id TEXT NOT NULL,
    step_number INTEGER NOT NULL,
    step_id TEXT NOT NULL,
    action TEXT NOT NULL,
    compensation TEXT,
    status TEXT NOT NULL,
    result TEXT,
    error TEXT,
    retries INTEGER NOT NULL DEFAULT 0,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    started_at TEXT,
    completed_at TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    UNIQUE(saga_id, step_number),
    FOREIGN KEY (saga_id) REFERENCES sagas (saga_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_saga_steps_saga_id ON saga_steps (saga_id, step_number);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_dt(raw: str | datetime | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _format_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _resolve_sqlite_path(connection_string: str) -> str:
    if connection_string in {":memory:", "sqlite:///:memory:", "sqlite://"}:
        return ":memory:"
    if connection_string.startswith("sqlite:///"):
        return connection_string[len("sqlite:///") :]
    return connection_string


def _infer_storage_type(connection_string: str, explicit: str | None) -> StorageKind:
    if explicit is not None:
        cleaned = explicit.strip().lower()
        if cleaned in {"memory", "sqlite", "postgresql"}:
            return cleaned  # type: ignore[return-value]
        raise ValueError(f"Unsupported saga storage_type: {explicit!r}")
    lower = connection_string.strip().lower()
    if lower in {"memory", "memory://"}:
        return "memory"
    if lower.startswith(("postgresql://", "postgres://")):
        return "postgresql"
    return "sqlite"


@dataclass(slots=True)
class SagaStepRecord:
    """Persisted checkpoint record for a single step within a saga."""

    step_number: int
    step_id: str
    action: str
    compensation: str | None
    status: StepStatus
    result: Any = None
    error: str | None = None
    retries: int = 0
    duration_ms: float = 0.0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SagaRecord:
    """Persisted top-level metadata row describing a saga instance."""

    saga_id: str
    status: SagaState
    version: int
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SagaHistory:
    """Complete persisted saga record paired with ordered step checkpoints."""

    saga: SagaRecord
    steps: list[SagaStepRecord] = field(default_factory=list)


class SagaPersistence:
    """Atomic, SQL-injection-safe saga persistence with optimistic version locking."""

    def __init__(
        self,
        connection_string: str = "sqlite:///:memory:",
        *,
        storage_type: StorageKind | None = None,
        retention_days: int = 30,
        pg_pool: Any | None = None,
    ) -> None:
        if retention_days < 0:
            raise ValueError("retention_days must be >= 0")
        self.connection_string = connection_string
        self.storage_type: StorageKind = _infer_storage_type(connection_string, storage_type)
        self.retention_days = int(retention_days)
        self._lock = threading.RLock()
        self._initialized = False
        self._closed = False

        # In-memory tables
        self._mem_sagas: dict[str, SagaRecord] = {}
        self._mem_steps: dict[str, dict[int, SagaStepRecord]] = {}

        # SQLite connection
        self._conn: sqlite3.Connection | None = None

        # Optional asyncpg-compatible pool
        self._pg_pool: Any | None = pg_pool
        self._owns_pg_pool = pg_pool is None

    async def initialize(self) -> None:
        """Open backing connection and ensure saga schema tables exist."""
        if self._initialized and not self._closed:
            return
        if self.storage_type == "memory":
            self._initialized = True
            self._closed = False
            return
        if self.storage_type == "sqlite":
            target = _resolve_sqlite_path(self.connection_string)

            def _open() -> sqlite3.Connection:
                if target != ":memory:":
                    Path(target).parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(target, check_same_thread=False)
                conn.execute("PRAGMA foreign_keys=ON;")
                if target != ":memory:":
                    conn.execute("PRAGMA journal_mode=WAL;")
                    conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA busy_timeout=5000;")
                conn.executescript(_SQLITE_SCHEMA)
                conn.commit()
                return conn

            try:
                self._conn = await asyncio.to_thread(_open)
            except Exception as exc:
                raise SagaPersistenceError(f"[sqlite] Failed to initialize store: {exc}") from exc
            self._initialized = True
            self._closed = False
            return

        # PostgreSQL path (lazy-imports asyncpg when no pool was injected)
        if self._pg_pool is None:
            try:
                import asyncpg
            except ImportError as exc:
                raise SagaPersistenceError(
                    "[postgresql] Optional dependency 'asyncpg' is not installed. "
                    "Install 'asyncpg>=0.29' or configure persistence.storage_type='sqlite'."
                ) from exc
            try:
                self._pg_pool = await asyncpg.create_pool(dsn=self.connection_string)
            except Exception as exc:
                raise SagaPersistenceError(f"[postgresql] Failed to connect: {exc}") from exc
        self._initialized = True
        self._closed = False

    def _ensure_ready(self) -> None:
        if self._closed:
            raise SagaPersistenceError(f"[{self.storage_type}] Persistence store is closed")
        if not self._initialized:
            if self.storage_type == "memory":
                self._initialized = True
                return
            raise SagaPersistenceError(
                f"[{self.storage_type}] Call 'await persistence.initialize()' before use"
            )

    async def health_check(self) -> bool:
        """Return ``True`` when the persistence backend responds cleanly."""
        if self._closed:
            return False
        if self.storage_type == "memory":
            return True
        if not self._initialized:
            return False
        try:
            if self.storage_type == "sqlite":
                assert self._conn is not None

                def _ping() -> bool:
                    with self._lock:
                        row = self._conn.execute("SELECT 1").fetchone() if self._conn else None
                        return bool(row and row[0] == 1)

                return await asyncio.to_thread(_ping)
            assert self._pg_pool is not None
            val = await self._pg_pool.fetchval("SELECT 1")
            return bool(val == 1)
        except Exception:
            return False

    async def create_saga(
        self,
        saga_id: str,
        metadata: Mapping[str, Any] | None = None,
        *,
        started_at: datetime | None = None,
    ) -> SagaRecord:
        """Insert a new ``PENDING`` saga row or raise :class:`SagaAlreadyExistsError`."""
        self._ensure_ready()
        if not saga_id or not saga_id.strip():
            raise ValueError("saga_id must be non-empty")
        now_dt = started_at or datetime.now(UTC)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=UTC)
        now_s = _format_dt(now_dt) or _now_iso()
        meta_dict = dict(metadata or {})

        if self.storage_type == "memory":
            with self._lock:
                if saga_id in self._mem_sagas:
                    raise SagaAlreadyExistsError(f"Saga '{saga_id}' already exists")
                rec = SagaRecord(
                    saga_id=saga_id,
                    status=SagaState.PENDING,
                    version=1,
                    started_at=now_dt,
                    updated_at=now_dt,
                    metadata=copy.deepcopy(meta_dict),
                )
                self._mem_sagas[saga_id] = rec
                self._mem_steps[saga_id] = {}
                return copy.deepcopy(rec)

        meta_json = json.dumps(meta_dict, default=str, separators=(",", ":"))
        if self.storage_type == "sqlite":

            def _insert() -> None:
                with self._lock:
                    assert self._conn is not None
                    try:
                        with self._conn:
                            self._conn.execute(
                                "INSERT INTO sagas (saga_id, status, version, started_at, "
                                "updated_at, metadata) VALUES (?, ?, 1, ?, ?, ?)",
                                (saga_id, SagaState.PENDING.value, now_s, now_s, meta_json),
                            )
                    except sqlite3.IntegrityError as exc:
                        raise SagaAlreadyExistsError(f"Saga '{saga_id}' already exists") from exc

            await asyncio.to_thread(_insert)
            return SagaRecord(
                saga_id=saga_id,
                status=SagaState.PENDING,
                version=1,
                started_at=now_dt,
                updated_at=now_dt,
                metadata=meta_dict,
            )

        assert self._pg_pool is not None
        try:
            await self._pg_pool.execute(
                "INSERT INTO sagas (saga_id, status, version, started_at, updated_at, metadata) "
                "VALUES ($1, $2, 1, $3, $4, $5::jsonb)",
                saga_id,
                SagaState.PENDING.value,
                now_dt,
                now_dt,
                meta_json,
            )
        except Exception as exc:
            if "unique" in str(exc).lower():
                raise SagaAlreadyExistsError(f"Saga '{saga_id}' already exists") from exc
            raise SagaPersistenceError(f"[postgresql] create_saga failed: {exc}") from exc
        return SagaRecord(
            saga_id=saga_id,
            status=SagaState.PENDING,
            version=1,
            started_at=now_dt,
            updated_at=now_dt,
            metadata=meta_dict,
        )

    async def get_saga(self, saga_id: str) -> SagaRecord:
        """Return the stored :class:`SagaRecord` or raise :class:`SagaNotFoundError`."""
        self._ensure_ready()
        if self.storage_type == "memory":
            with self._lock:
                rec = self._mem_sagas.get(saga_id)
                if rec is None:
                    raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                return copy.deepcopy(rec)

        if self.storage_type == "sqlite":

            def _select() -> SagaRecord:
                with self._lock:
                    assert self._conn is not None
                    row = self._conn.execute(
                        "SELECT saga_id, status, version, started_at, updated_at, "
                        "completed_at, error, metadata FROM sagas WHERE saga_id = ?",
                        (saga_id,),
                    ).fetchone()
                if row is None:
                    raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                return SagaRecord(
                    saga_id=str(row[0]),
                    status=SagaState(str(row[1])),
                    version=int(row[2]),
                    started_at=_parse_dt(row[3]) or datetime.now(UTC),
                    updated_at=_parse_dt(row[4]) or datetime.now(UTC),
                    completed_at=_parse_dt(row[5]),
                    error=str(row[6]) if row[6] is not None else None,
                    metadata=json.loads(row[7]) if row[7] else {},
                )

            return await asyncio.to_thread(_select)

        assert self._pg_pool is not None
        row = await self._pg_pool.fetchrow(
            "SELECT saga_id, status, version, started_at, updated_at, "
            "completed_at, error, metadata "
            "FROM sagas WHERE saga_id = $1",
            saga_id,
        )
        if row is None:
            raise SagaNotFoundError(f"Saga '{saga_id}' not found")
        raw_meta = row["metadata"]
        meta = json.loads(raw_meta) if isinstance(raw_meta, str) else dict(raw_meta or {})
        return SagaRecord(
            saga_id=str(row["saga_id"]),
            status=SagaState(str(row["status"])),
            version=int(row["version"]),
            started_at=_parse_dt(row["started_at"]) or datetime.now(UTC),
            updated_at=_parse_dt(row["updated_at"]) or datetime.now(UTC),
            completed_at=_parse_dt(row["completed_at"]),
            error=str(row["error"]) if row["error"] is not None else None,
            metadata=meta,
        )

    async def get_saga_by_id(self, saga_id: str) -> SagaRecord:
        """Alias for :meth:`get_saga` matching FR-4.5 naming."""
        return await self.get_saga(saga_id)

    async def checkpoint_step(
        self,
        saga_id: str,
        step_number: int,
        step_data: Mapping[str, Any],
        result: Any = None,
        *,
        status: StepStatus = StepStatus.COMPLETED,
        error: str | None = None,
        saga_status: SagaState | None = None,
    ) -> None:
        """Atomically persist a step checkpoint and touch (or advance) the parent saga row."""
        self._ensure_ready()
        now_dt = datetime.now(UTC)
        now_s = _format_dt(now_dt) or _now_iso()
        step_id = str(step_data.get("step_id") or step_data.get("action") or f"step-{step_number}")
        action = str(step_data.get("action") or step_id)
        comp = step_data.get("compensation")
        comp_str = str(comp) if comp is not None else None
        retries = int(step_data.get("retries", 0))
        duration_ms = float(step_data.get("duration_ms", 0.0))
        started_dt = _parse_dt(step_data.get("started_at")) or now_dt
        completed_dt = _parse_dt(step_data.get("completed_at")) or now_dt
        meta = dict(step_data.get("metadata") or {})

        if self.storage_type == "memory":
            with self._lock:
                saga = self._mem_sagas.get(saga_id)
                if saga is None:
                    raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                self._mem_steps[saga_id][step_number] = SagaStepRecord(
                    step_number=step_number,
                    step_id=step_id,
                    action=action,
                    compensation=comp_str,
                    status=status,
                    result=copy.deepcopy(result),
                    error=error,
                    retries=retries,
                    duration_ms=duration_ms,
                    started_at=started_dt,
                    completed_at=completed_dt,
                    metadata=copy.deepcopy(meta),
                )
                saga.updated_at = now_dt
                if saga_status is not None:
                    saga.status = saga_status
                    saga.version += 1
                    if saga_status.is_terminal:
                        saga.completed_at = now_dt
                return

        res_json = json.dumps(result, default=str, separators=(",", ":"))
        meta_json = json.dumps(meta, default=str, separators=(",", ":"))
        if self.storage_type == "sqlite":

            def _upsert() -> None:
                with self._lock:
                    assert self._conn is not None
                    with self._conn:
                        exists = self._conn.execute(
                            "SELECT 1 FROM sagas WHERE saga_id = ?", (saga_id,)
                        ).fetchone()
                        if exists is None:
                            raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                        self._conn.execute(
                            "INSERT OR REPLACE INTO saga_steps "
                            "(saga_id, step_number, step_id, action, compensation, status, "
                            "result, error, retries, duration_ms, started_at, completed_at, "
                            "metadata) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                saga_id,
                                step_number,
                                step_id,
                                action,
                                comp_str,
                                status.value,
                                res_json,
                                error,
                                retries,
                                duration_ms,
                                _format_dt(started_dt),
                                _format_dt(completed_dt),
                                meta_json,
                            ),
                        )
                        if saga_status is not None:
                            comp_at = now_s if saga_status.is_terminal else None
                            self._conn.execute(
                                "UPDATE sagas SET status = ?, version = version + 1, "
                                "updated_at = ?, completed_at = COALESCE(?, completed_at) "
                                "WHERE saga_id = ?",
                                (saga_status.value, now_s, comp_at, saga_id),
                            )
                        else:
                            self._conn.execute(
                                "UPDATE sagas SET updated_at = ? WHERE saga_id = ?",
                                (now_s, saga_id),
                            )

            await asyncio.to_thread(_upsert)
            return

        assert self._pg_pool is not None
        await self._pg_pool.execute(
            "INSERT INTO saga_steps (saga_id, step_number, step_id, action, compensation, status, "
            "result, error, retries, duration_ms, started_at, completed_at, metadata) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10,$11,$12,$13::jsonb) "
            "ON CONFLICT (saga_id, step_number) DO UPDATE SET status=EXCLUDED.status, "
            "result=EXCLUDED.result, error=EXCLUDED.error, retries=EXCLUDED.retries, "
            "duration_ms=EXCLUDED.duration_ms, completed_at=EXCLUDED.completed_at",
            saga_id,
            step_number,
            step_id,
            action,
            comp_str,
            status.value,
            res_json,
            error,
            retries,
            duration_ms,
            started_dt,
            completed_dt,
            meta_json,
        )

    async def update_step_status(
        self,
        saga_id: str,
        step_number: int,
        status: StepStatus,
        *,
        error: str | None = None,
    ) -> None:
        """Update the persisted status (e.g., ``COMPENSATED``) of a checkpointed step."""
        self._ensure_ready()
        now_dt = datetime.now(UTC)
        now_s = _format_dt(now_dt) or _now_iso()
        if self.storage_type == "memory":
            with self._lock:
                steps = self._mem_steps.get(saga_id)
                if steps is None or step_number not in steps:
                    return
                steps[step_number].status = status
                if error is not None:
                    steps[step_number].error = error
                self._mem_sagas[saga_id].updated_at = now_dt
                return

        if self.storage_type == "sqlite":

            def _upd() -> None:
                with self._lock:
                    assert self._conn is not None
                    with self._conn:
                        self._conn.execute(
                            "UPDATE saga_steps SET status = ?, error = COALESCE(?, error), "
                            "completed_at = ? WHERE saga_id = ? AND step_number = ?",
                            (status.value, error, now_s, saga_id, step_number),
                        )

            await asyncio.to_thread(_upd)
            return

        assert self._pg_pool is not None
        await self._pg_pool.execute(
            "UPDATE saga_steps SET status = $1, error = COALESCE($2, error), completed_at = $3 "
            "WHERE saga_id = $4 AND step_number = $5",
            status.value,
            error,
            now_dt,
            saga_id,
            step_number,
        )

    async def update_saga_status(
        self,
        saga_id: str,
        status: SagaState,
        error: str | None = None,
        *,
        expected_version: int | None = None,
    ) -> int:
        """Update saga status atomically with optional optimistic locking; returns new version."""
        self._ensure_ready()
        now_dt = datetime.now(UTC)
        now_s = _format_dt(now_dt) or _now_iso()
        is_term = status.is_terminal

        if self.storage_type == "memory":
            with self._lock:
                saga = self._mem_sagas.get(saga_id)
                if saga is None:
                    raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                if expected_version is not None and saga.version != expected_version:
                    raise SagaOptimisticLockError(
                        f"Saga '{saga_id}' version mismatch: expected {expected_version}, "
                        f"found {saga.version}"
                    )
                saga.status = status
                saga.version += 1
                saga.updated_at = now_dt
                if error is not None:
                    saga.error = error
                if is_term:
                    saga.completed_at = now_dt
                return saga.version

        if self.storage_type == "sqlite":

            def _upd() -> int:
                with self._lock:
                    assert self._conn is not None
                    with self._conn:
                        row = self._conn.execute(
                            "SELECT version FROM sagas WHERE saga_id = ?", (saga_id,)
                        ).fetchone()
                        if row is None:
                            raise SagaNotFoundError(f"Saga '{saga_id}' not found")
                        curr_ver = int(row[0])
                        if expected_version is not None and curr_ver != expected_version:
                            raise SagaOptimisticLockError(
                                f"Saga '{saga_id}' version mismatch: expected {expected_version}, "
                                f"found {curr_ver}"
                            )
                        comp_at = now_s if is_term else None
                        cur = self._conn.execute(
                            "UPDATE sagas SET status = ?, version = version + 1, "
                            "updated_at = ?, completed_at = COALESCE(?, completed_at), "
                            "error = COALESCE(?, error) WHERE saga_id = ? AND version = ?",
                            (status.value, now_s, comp_at, error, saga_id, curr_ver),
                        )
                        if cur.rowcount == 0:
                            raise SagaOptimisticLockError(f"Concurrent update on saga '{saga_id}'")
                        return curr_ver + 1

            return await asyncio.to_thread(_upd)

        assert self._pg_pool is not None
        comp_dt = now_dt if is_term else None
        if expected_version is not None:
            new_ver = await self._pg_pool.fetchval(
                "UPDATE sagas SET status = $1, version = version + 1, updated_at = $2, "
                "completed_at = COALESCE($3, completed_at), error = COALESCE($4, error) "
                "WHERE saga_id = $5 AND version = $6 RETURNING version",
                status.value,
                now_dt,
                comp_dt,
                error,
                saga_id,
                expected_version,
            )
            if new_ver is None:
                raise SagaOptimisticLockError(f"Saga '{saga_id}' version mismatch or missing")
            return int(new_ver)
        new_ver = await self._pg_pool.fetchval(
            "UPDATE sagas SET status = $1, version = version + 1, updated_at = $2, "
            "completed_at = COALESCE($3, completed_at), error = COALESCE($4, error) "
            "WHERE saga_id = $5 RETURNING version",
            status.value,
            now_dt,
            comp_dt,
            error,
            saga_id,
        )
        if new_ver is None:
            raise SagaNotFoundError(f"Saga '{saga_id}' not found")
        return int(new_ver)

    async def find_incomplete_sagas(
        self,
        started_before: datetime | None = None,
    ) -> list[str]:
        """Return saga IDs currently in ``RUNNING`` or ``COMPENSATING`` state."""
        self._ensure_ready()
        cutoff = started_before
        if cutoff is not None and cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=UTC)

        if self.storage_type == "memory":
            with self._lock:
                found = [
                    rec.saga_id
                    for rec in self._mem_sagas.values()
                    if rec.status.is_incomplete and (cutoff is None or rec.started_at <= cutoff)
                ]
                return sorted(found)

        if self.storage_type == "sqlite":

            def _query() -> list[str]:
                with self._lock:
                    assert self._conn is not None
                    rows = self._conn.execute(
                        "SELECT saga_id, started_at FROM sagas "
                        "WHERE status IN (?, ?) ORDER BY started_at ASC",
                        (SagaState.RUNNING.value, SagaState.COMPENSATING.value),
                    ).fetchall()
                result: list[str] = []
                for sid, started_raw in rows:
                    dt = _parse_dt(started_raw)
                    if cutoff is None or (dt is not None and dt <= cutoff):
                        result.append(str(sid))
                return result

            return await asyncio.to_thread(_query)

        assert self._pg_pool is not None
        if cutoff is not None:
            rows = await self._pg_pool.fetch(
                "SELECT saga_id FROM sagas WHERE status = ANY($1::text[]) AND started_at <= $2 "
                "ORDER BY started_at ASC",
                [SagaState.RUNNING.value, SagaState.COMPENSATING.value],
                cutoff,
            )
        else:
            rows = await self._pg_pool.fetch(
                "SELECT saga_id FROM sagas WHERE status = ANY($1::text[]) ORDER BY started_at ASC",
                [SagaState.RUNNING.value, SagaState.COMPENSATING.value],
            )
        return [str(r["saga_id"]) for r in rows]

    async def get_saga_history(self, saga_id: str) -> SagaHistory:
        """Load the top-level saga row together with step checkpoints ordered by step number."""
        saga = await self.get_saga(saga_id)
        if self.storage_type == "memory":
            with self._lock:
                steps_map = self._mem_steps.get(saga_id, {})
                ordered = [copy.deepcopy(steps_map[n]) for n in sorted(steps_map.keys())]
                return SagaHistory(saga=saga, steps=ordered)

        if self.storage_type == "sqlite":

            def _steps() -> list[SagaStepRecord]:
                with self._lock:
                    assert self._conn is not None
                    rows = self._conn.execute(
                        "SELECT step_number, step_id, action, compensation, status, result, "
                        "error, retries, duration_ms, started_at, completed_at, metadata "
                        "FROM saga_steps WHERE saga_id = ? ORDER BY step_number ASC",
                        (saga_id,),
                    ).fetchall()
                items: list[SagaStepRecord] = []
                for r in rows:
                    items.append(
                        SagaStepRecord(
                            step_number=int(r[0]),
                            step_id=str(r[1]),
                            action=str(r[2]),
                            compensation=str(r[3]) if r[3] is not None else None,
                            status=StepStatus(str(r[4])),
                            result=json.loads(r[5]) if r[5] is not None else None,
                            error=str(r[6]) if r[6] is not None else None,
                            retries=int(r[7]),
                            duration_ms=float(r[8]),
                            started_at=_parse_dt(r[9]),
                            completed_at=_parse_dt(r[10]),
                            metadata=json.loads(r[11]) if r[11] else {},
                        )
                    )
                return items

            return SagaHistory(saga=saga, steps=await asyncio.to_thread(_steps))

        assert self._pg_pool is not None
        rows = await self._pg_pool.fetch(
            "SELECT step_number, step_id, action, compensation, status, result, error, retries, "
            "duration_ms, started_at, completed_at, metadata "
            "FROM saga_steps WHERE saga_id = $1 ORDER BY step_number ASC",
            saga_id,
        )
        items = [
            SagaStepRecord(
                step_number=int(r["step_number"]),
                step_id=str(r["step_id"]),
                action=str(r["action"]),
                compensation=str(r["compensation"]) if r["compensation"] is not None else None,
                status=StepStatus(str(r["status"])),
                result=json.loads(r["result"]) if isinstance(r["result"], str) else r["result"],
                error=str(r["error"]) if r["error"] is not None else None,
                retries=int(r["retries"]),
                duration_ms=float(r["duration_ms"]),
                started_at=_parse_dt(r["started_at"]),
                completed_at=_parse_dt(r["completed_at"]),
                metadata=(
                    json.loads(r["metadata"])
                    if isinstance(r["metadata"], str)
                    else dict(r["metadata"] or {})
                ),
            )
            for r in rows
        ]
        return SagaHistory(saga=saga, steps=items)

    async def cleanup_completed_sagas(
        self,
        retention_days: int | None = None,
        *,
        now: datetime | None = None,
    ) -> int:
        """Delete terminal sagas whose ``completed_at`` precedes the retention cutoff."""
        self._ensure_ready()
        days = self.retention_days if retention_days is None else int(retention_days)
        ref = now or datetime.now(UTC)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=UTC)
        cutoff = ref - timedelta(days=days)
        terminal = (
            SagaState.COMPLETED.value,
            SagaState.COMPENSATED.value,
            SagaState.FAILED.value,
            SagaState.ABANDONED.value,
        )

        if self.storage_type == "memory":
            with self._lock:
                victims = [
                    sid
                    for sid, rec in self._mem_sagas.items()
                    if rec.status.value in terminal
                    and rec.completed_at is not None
                    and rec.completed_at < cutoff
                ]
                for sid in victims:
                    self._mem_sagas.pop(sid, None)
                    self._mem_steps.pop(sid, None)
                return len(victims)

        if self.storage_type == "sqlite":

            def _purge() -> int:
                with self._lock:
                    assert self._conn is not None
                    rows = self._conn.execute(
                        "SELECT saga_id, completed_at FROM sagas "
                        "WHERE status IN (?, ?, ?, ?) AND completed_at IS NOT NULL",
                        terminal,
                    ).fetchall()
                    victims = [
                        str(sid)
                        for sid, comp_raw in rows
                        if (dt := _parse_dt(comp_raw)) is not None and dt < cutoff
                    ]
                    if not victims:
                        return 0
                    with self._conn:
                        self._conn.executemany(
                            "DELETE FROM sagas WHERE saga_id = ?", [(v,) for v in victims]
                        )
                    return len(victims)

            return await asyncio.to_thread(_purge)

        assert self._pg_pool is not None
        rows = await self._pg_pool.fetch(
            "DELETE FROM sagas WHERE status = ANY($1::text[]) AND completed_at < $2 "
            "RETURNING saga_id",
            list(terminal),
            cutoff,
        )
        return len(rows)

    async def close(self) -> None:
        """Close backing database connection/pool cleanly."""
        if self._closed:
            return
        if self.storage_type == "sqlite" and self._conn is not None:

            def _close_sqlite() -> None:
                with self._lock:
                    if self._conn is not None:
                        self._conn.close()
                        self._conn = None

            await asyncio.to_thread(_close_sqlite)
        elif self.storage_type == "postgresql" and self._pg_pool is not None and self._owns_pg_pool:
            await self._pg_pool.close()
            self._pg_pool = None
        self._closed = True


class InMemorySagaPersistence(SagaPersistence):
    """Convenience zero-I/O persistence backend for unit tests and benchmarks."""

    def __init__(self, *, retention_days: int = 30) -> None:
        super().__init__(
            connection_string="memory://", storage_type="memory", retention_days=retention_days
        )


__all__ = [
    "InMemorySagaPersistence",
    "SagaHistory",
    "SagaPersistence",
    "SagaRecord",
    "SagaStepRecord",
    "StorageKind",
]
