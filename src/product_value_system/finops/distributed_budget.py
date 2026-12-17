"""
Distributed per-squad FinOps budget ledger & enforcement engine (v3.2.0).

Combines:
- Durable append-only ``budget_ledger`` & ``budget_overrides`` persistence in
  SQLite WAL or PostgreSQL (with RLS session binding via ``app.current_tenant``)
- Optional Redis atomic multi-pod spend counters & deduplicated 80% soft-alert locks
- Hard cap enforcement at 100% of effective limit (base budget + active overrides)
- Platform-admin temporary budget overrides recorded in the HMAC ``AuditLogger``
"""

from __future__ import annotations

import inspect
import logging
import sqlite3
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.persistence.platform_store import PlatformCatalogStore

logger = logging.getLogger(__name__)


def _dt(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(val))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def new_ledger_entry_id() -> str:
    """Build a new ledger entry id.

    Returns:
        str: Computed result of ``new_ledger_entry_id``.
    """
    return f"fin-{uuid4().hex[:12]}"


def new_override_id() -> str:
    """Build a new override id.

    Returns:
        str: Computed result of ``new_override_id``.
    """
    return f"ovr-{uuid4().hex[:12]}"


@dataclass(frozen=True)
class BudgetLedgerEntry:
    """Single immutable FinOps spend record for a squad run stage or sandbox."""

    entry_id: str
    squad_id: str
    run_id: str = ""
    stage_name: str = ""
    provider: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    sandbox_seconds: float = 0.0
    cost_usd: float = 0.0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BudgetLedgerEntry`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "entry_id": self.entry_id,
            "squad_id": self.squad_id,
            "run_id": self.run_id,
            "stage_name": self.stage_name,
            "provider": self.provider,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "sandbox_seconds": round(self.sandbox_seconds, 4),
            "cost_usd": round(self.cost_usd, 6),
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class BudgetOverrideRecord:
    """Temporary, HMAC-audited budget cap increase granted by a platform_admin."""

    override_id: str
    squad_id: str
    granted_by: str
    additional_usd: float
    reason: str
    expires_at: datetime
    revoked_at: datetime | None = None
    audit_event_id: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BudgetOverrideRecord`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "override_id": self.override_id,
            "squad_id": self.squad_id,
            "granted_by": self.granted_by,
            "additional_usd": round(self.additional_usd, 4),
            "reason": self.reason,
            "expires_at": self.expires_at.isoformat(),
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "audit_event_id": self.audit_event_id,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class SquadBudgetStatus:
    """Live FinOps utilization snapshot for a squad across daily and monthly windows."""

    squad_id: str
    monthly_budget_usd: float
    daily_budget_usd: float
    active_override_usd: float
    effective_monthly_limit_usd: float
    effective_daily_limit_usd: float
    monthly_spent_usd: float
    daily_spent_usd: float
    monthly_utilization_pct: float
    daily_utilization_pct: float
    soft_alert_pct: float
    soft_alert_triggered: bool
    hard_cap_exceeded: bool
    active_overrides: tuple[BudgetOverrideRecord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``SquadBudgetStatus`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "squad_id": self.squad_id,
            "monthly_budget_usd": round(self.monthly_budget_usd, 4),
            "daily_budget_usd": round(self.daily_budget_usd, 4),
            "active_override_usd": round(self.active_override_usd, 4),
            "effective_monthly_limit_usd": round(self.effective_monthly_limit_usd, 4),
            "effective_daily_limit_usd": round(self.effective_daily_limit_usd, 4),
            "monthly_spent_usd": round(self.monthly_spent_usd, 6),
            "daily_spent_usd": round(self.daily_spent_usd, 6),
            "monthly_utilization_pct": round(self.monthly_utilization_pct, 4),
            "daily_utilization_pct": round(self.daily_utilization_pct, 4),
            "soft_alert_pct": round(self.soft_alert_pct, 4),
            "soft_alert_triggered": self.soft_alert_triggered,
            "hard_cap_exceeded": self.hard_cap_exceeded,
            "active_overrides": [o.to_dict() for o in self.active_overrides],
        }


@dataclass(frozen=True)
class BudgetChargeResult:
    """Outcome of recording a spend charge against a squad's distributed budget."""

    entry: BudgetLedgerEntry
    status: SquadBudgetStatus
    soft_alert_newly_triggered: bool
    hard_cap_exceeded: bool


class SquadBudgetExceededError(RuntimeError):
    """Raised when a squad has reached or would exceed its 100% hard FinOps cap."""

    def __init__(self, status: SquadBudgetStatus, message: str | None = None) -> None:
        self.status = status
        msg = message or (
            f"Squad '{status.squad_id}' exceeded FinOps hard budget cap "
            f"(monthly={status.monthly_spent_usd:.4f}/"
            f"{status.effective_monthly_limit_usd:.2f} USD, "
            f"daily={status.daily_spent_usd:.4f}/{status.effective_daily_limit_usd:.2f} USD). "
            f"Request a platform_admin override to continue."
        )
        super().__init__(msg)


@runtime_checkable
class FinOpsLedgerStore(Protocol):
    """Persistence contract for append-only FinOps ledger entries and admin overrides."""

    async def initialize(self) -> None:
        """Initialize backing schema and runtime connections for ``FinOpsLedgerStore``."""
        ...

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``FinOpsLedgerStore``."""
        ...

    async def record_entry(self, entry: BudgetLedgerEntry) -> BudgetLedgerEntry:
        """Record entry for ``FinOpsLedgerStore``.

        Args:
            entry: Input value for entry.

        Returns:
            BudgetLedgerEntry: Computed result of ``record_entry``.
        """
        ...

    async def sum_spend(
        self, squad_id: str, *, since: datetime, until: datetime | None = None
    ) -> float:
        """Execute sum spend for ``FinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            since: Input value for since.
            until: Input value for until.

        Returns:
            float: Computed result of ``sum_spend``.
        """
        ...

    async def list_entries(
        self, squad_id: str, *, limit: int = 50
    ) -> list[BudgetLedgerEntry]:
        """List entries for ``FinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            limit: Input value for limit.

        Returns:
            list[BudgetLedgerEntry]: Computed result of ``list_entries``.
        """
        ...

    async def record_override(self, override: BudgetOverrideRecord) -> BudgetOverrideRecord:
        """Record override for ``FinOpsLedgerStore``.

        Args:
            override: Input value for override.

        Returns:
            BudgetOverrideRecord: Computed result of ``record_override``.
        """
        ...

    async def list_active_overrides(
        self, squad_id: str, *, now: datetime | None = None
    ) -> list[BudgetOverrideRecord]:
        """List active overrides for ``FinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            now: Input value for now.

        Returns:
            list[BudgetOverrideRecord]: Computed result of ``list_active_overrides``.
        """
        ...


_SQLITE_FINOPS_SCHEMA = """
CREATE TABLE IF NOT EXISTS budget_ledger (
    entry_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    stage_name TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    sandbox_seconds REAL NOT NULL DEFAULT 0.0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_budget_ledger_squad_created
    ON budget_ledger(squad_id, created_at);

CREATE TABLE IF NOT EXISTS budget_overrides (
    override_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    additional_usd REAL NOT NULL,
    reason TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    audit_event_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_budget_overrides_squad_expires
    ON budget_overrides(squad_id, expires_at);
"""


class SQLiteFinOpsLedgerStore:
    """Thread-safe SQLite WAL ledger store for single-node & zero-dependency tests."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    async def initialize(self) -> None:
        """Initialize backing schema and runtime connections for ``SQLiteFinOpsLedgerStore``."""
        with self._lock:
            if self._conn is not None:
                return
            is_mem = self.db_path == ":memory:"
            if not is_mem:
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if not is_mem:
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.executescript(_SQLITE_FINOPS_SCHEMA)
            self._conn.commit()

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SQLiteFinOpsLedgerStore not initialized")
        return self._conn

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``SQLiteFinOpsLedgerStore``."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @staticmethod
    def _row_to_entry(row: Any) -> BudgetLedgerEntry:
        return BudgetLedgerEntry(
            entry_id=str(row["entry_id"]),
            squad_id=str(row["squad_id"]),
            run_id=str(row["run_id"] or ""),
            stage_name=str(row["stage_name"] or ""),
            provider=str(row["provider"] or ""),
            model=str(row["model"] or ""),
            prompt_tokens=int(row["prompt_tokens"]),
            completion_tokens=int(row["completion_tokens"]),
            cache_read_tokens=int(row["cache_read_tokens"]),
            sandbox_seconds=float(row["sandbox_seconds"]),
            cost_usd=float(row["cost_usd"]),
            created_at=_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_override(row: Any) -> BudgetOverrideRecord:
        return BudgetOverrideRecord(
            override_id=str(row["override_id"]),
            squad_id=str(row["squad_id"]),
            granted_by=str(row["granted_by"]),
            additional_usd=float(row["additional_usd"]),
            reason=str(row["reason"]),
            expires_at=_dt(row["expires_at"]),
            revoked_at=_dt(row["revoked_at"]) if row["revoked_at"] else None,
            audit_event_id=str(row["audit_event_id"] or ""),
            created_at=_dt(row["created_at"]),
        )

    async def record_entry(self, entry: BudgetLedgerEntry) -> BudgetLedgerEntry:
        """Record entry for ``SQLiteFinOpsLedgerStore``.

        Args:
            entry: Input value for entry.

        Returns:
            BudgetLedgerEntry: Computed result of ``record_entry``.
        """
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO budget_ledger (
                    entry_id, squad_id, run_id, stage_name, provider, model,
                    prompt_tokens, completion_tokens, cache_read_tokens,
                    sandbox_seconds, cost_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.entry_id,
                    entry.squad_id,
                    entry.run_id,
                    entry.stage_name,
                    entry.provider,
                    entry.model,
                    int(entry.prompt_tokens),
                    int(entry.completion_tokens),
                    int(entry.cache_read_tokens),
                    float(entry.sandbox_seconds),
                    float(entry.cost_usd),
                    entry.created_at.isoformat(),
                ),
            )
            conn.commit()
            return entry

    async def sum_spend(
        self, squad_id: str, *, since: datetime, until: datetime | None = None
    ) -> float:
        """Execute sum spend for ``SQLiteFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            since: Input value for since.
            until: Input value for until.

        Returns:
            float: Computed result of ``sum_spend``.
        """
        with self._lock:
            conn = self._require_conn()
            if until is not None:
                row = conn.execute(
                    """
                    SELECT COALESCE(SUM(cost_usd), 0.0) AS total
                    FROM budget_ledger
                    WHERE squad_id = ? AND created_at >= ? AND created_at <= ?
                    """,
                    (squad_id, since.isoformat(), until.isoformat()),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT COALESCE(SUM(cost_usd), 0.0) AS total
                    FROM budget_ledger
                    WHERE squad_id = ? AND created_at >= ?
                    """,
                    (squad_id, since.isoformat()),
                ).fetchone()
            return float(row["total"]) if row else 0.0

    async def list_entries(
        self, squad_id: str, *, limit: int = 50
    ) -> list[BudgetLedgerEntry]:
        """List entries for ``SQLiteFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            limit: Input value for limit.

        Returns:
            list[BudgetLedgerEntry]: Computed result of ``list_entries``.
        """
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT * FROM budget_ledger
                WHERE squad_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (squad_id, max(1, min(limit, 500))),
            ).fetchall()
            return [self._row_to_entry(r) for r in rows]

    async def record_override(self, override: BudgetOverrideRecord) -> BudgetOverrideRecord:
        """Record override for ``SQLiteFinOpsLedgerStore``.

        Args:
            override: Input value for override.

        Returns:
            BudgetOverrideRecord: Computed result of ``record_override``.
        """
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO budget_overrides (
                    override_id, squad_id, granted_by, additional_usd, reason,
                    expires_at, revoked_at, audit_event_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    override.override_id,
                    override.squad_id,
                    override.granted_by,
                    float(override.additional_usd),
                    override.reason,
                    override.expires_at.isoformat(),
                    override.revoked_at.isoformat() if override.revoked_at else None,
                    override.audit_event_id,
                    override.created_at.isoformat(),
                ),
            )
            conn.commit()
            return override

    async def list_active_overrides(
        self, squad_id: str, *, now: datetime | None = None
    ) -> list[BudgetOverrideRecord]:
        """List active overrides for ``SQLiteFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            now: Input value for now.

        Returns:
            list[BudgetOverrideRecord]: Computed result of ``list_active_overrides``.
        """
        ts = (now or datetime.now(UTC)).isoformat()
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT * FROM budget_overrides
                WHERE squad_id = ? AND revoked_at IS NULL AND expires_at > ?
                ORDER BY created_at DESC
                """,
                (squad_id, ts),
            ).fetchall()
            return [self._row_to_override(r) for r in rows]


class PostgresFinOpsLedgerStore:
    """Async PostgreSQL FinOps ledger store with real RLS session binding."""

    def __init__(self, database: Any) -> None:
        self._db = database

    async def initialize(self) -> None:
        """Initialize backing schema and runtime connections for ``PostgresFinOpsLedgerStore``."""
        return None

    async def close(self) -> None:
        """
        Release underlying network or storage resources held by ``PostgresFinOpsLedgerStore``.
        """
        return None

    async def _exec_tenant(self, tenant_id: str, sql: str, *args: Any) -> str:
        fn = getattr(self._db, "execute_for_tenant", None)
        if callable(fn):
            return str(await fn(tenant_id, sql, *args))
        return str(await self._db.execute(sql, *args))

    async def _fetch_tenant(self, tenant_id: str, sql: str, *args: Any) -> list[dict[str, Any]]:
        fn = getattr(self._db, "fetch_for_tenant", None)
        if callable(fn):
            rows: list[dict[str, Any]] = await fn(tenant_id, sql, *args)
            return rows
        rows_fb: list[dict[str, Any]] = await self._db.fetch(sql, *args)
        return rows_fb

    async def _fetchrow_tenant(
        self, tenant_id: str, sql: str, *args: Any
    ) -> dict[str, Any] | None:
        fn = getattr(self._db, "fetchrow_for_tenant", None)
        if callable(fn):
            row: dict[str, Any] | None = await fn(tenant_id, sql, *args)
            return row
        row_fb: dict[str, Any] | None = await self._db.fetchrow(sql, *args)
        return row_fb

    async def record_entry(self, entry: BudgetLedgerEntry) -> BudgetLedgerEntry:
        """Record entry for ``PostgresFinOpsLedgerStore``.

        Args:
            entry: Input value for entry.

        Returns:
            BudgetLedgerEntry: Computed result of ``record_entry``.
        """
        await self._exec_tenant(
            entry.squad_id,
            """
            INSERT INTO budget_ledger (
                entry_id, squad_id, run_id, stage_name, provider, model,
                prompt_tokens, completion_tokens, cache_read_tokens,
                sandbox_seconds, cost_usd, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
            """,
            entry.entry_id,
            entry.squad_id,
            entry.run_id,
            entry.stage_name,
            entry.provider,
            entry.model,
            int(entry.prompt_tokens),
            int(entry.completion_tokens),
            int(entry.cache_read_tokens),
            float(entry.sandbox_seconds),
            float(entry.cost_usd),
            entry.created_at,
        )
        return entry

    async def sum_spend(
        self, squad_id: str, *, since: datetime, until: datetime | None = None
    ) -> float:
        """Execute sum spend for ``PostgresFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            since: Input value for since.
            until: Input value for until.

        Returns:
            float: Computed result of ``sum_spend``.
        """
        if until is not None:
            row = await self._fetchrow_tenant(
                squad_id,
                """
                SELECT COALESCE(SUM(cost_usd), 0.0) AS total
                FROM budget_ledger
                WHERE squad_id = $1 AND created_at >= $2 AND created_at <= $3
                """,
                squad_id,
                since,
                until,
            )
        else:
            row = await self._fetchrow_tenant(
                squad_id,
                """
                SELECT COALESCE(SUM(cost_usd), 0.0) AS total
                FROM budget_ledger
                WHERE squad_id = $1 AND created_at >= $2
                """,
                squad_id,
                since,
            )
        return float(row["total"]) if row and row.get("total") is not None else 0.0

    async def list_entries(
        self, squad_id: str, *, limit: int = 50
    ) -> list[BudgetLedgerEntry]:
        """List entries for ``PostgresFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            limit: Input value for limit.

        Returns:
            list[BudgetLedgerEntry]: Computed result of ``list_entries``.
        """
        rows = await self._fetch_tenant(
            squad_id,
            """
            SELECT * FROM budget_ledger
            WHERE squad_id = $1
            ORDER BY created_at DESC
            LIMIT $2
            """,
            squad_id,
            max(1, min(limit, 500)),
        )
        return [SQLiteFinOpsLedgerStore._row_to_entry(r) for r in rows]

    async def record_override(self, override: BudgetOverrideRecord) -> BudgetOverrideRecord:
        """Record override for ``PostgresFinOpsLedgerStore``.

        Args:
            override: Input value for override.

        Returns:
            BudgetOverrideRecord: Computed result of ``record_override``.
        """
        await self._exec_tenant(
            override.squad_id,
            """
            INSERT INTO budget_overrides (
                override_id, squad_id, granted_by, additional_usd, reason,
                expires_at, revoked_at, audit_event_id, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
            """,
            override.override_id,
            override.squad_id,
            override.granted_by,
            float(override.additional_usd),
            override.reason,
            override.expires_at,
            override.revoked_at,
            override.audit_event_id,
            override.created_at,
        )
        return override

    async def list_active_overrides(
        self, squad_id: str, *, now: datetime | None = None
    ) -> list[BudgetOverrideRecord]:
        """List active overrides for ``PostgresFinOpsLedgerStore``.

        Args:
            squad_id: Input value for squad id.
            now: Input value for now.

        Returns:
            list[BudgetOverrideRecord]: Computed result of ``list_active_overrides``.
        """
        ts = now or datetime.now(UTC)
        rows = await self._fetch_tenant(
            squad_id,
            """
            SELECT * FROM budget_overrides
            WHERE squad_id = $1 AND revoked_at IS NULL AND expires_at > $2
            ORDER BY created_at DESC
            """,
            squad_id,
            ts,
        )
        return [SQLiteFinOpsLedgerStore._row_to_override(r) for r in rows]


AlertCallback = Callable[[SquadBudgetStatus], Awaitable[None] | None]


class DistributedFinOpsBudget:
    """
    Multi-pod FinOps enforcement coordinator:
    - 80% soft alert (deduplicated per squad/window across replicas via Redis or local set)
    - 100% hard cap blocking new/continuing spend
    - Temporary HMAC-audited ``platform_admin`` overrides
    """

    def __init__(
        self,
        *,
        ledger_store: FinOpsLedgerStore,
        platform_store: PlatformCatalogStore | None = None,
        redis_client: Any | None = None,
        audit_logger: AuditLogger | None = None,
        alert_callback: AlertCallback | None = None,
        default_monthly_budget_usd: float = 500.0,
        default_daily_budget_usd: float = 50.0,
        default_soft_alert_pct: float = 0.80,
        key_prefix: str = "pvs:finops:",
    ) -> None:
        self.ledger_store = ledger_store
        self.platform_store = platform_store
        self._redis = redis_client
        self.audit_logger = audit_logger
        self._alert_callback = alert_callback
        self.default_monthly_budget_usd = max(0.01, float(default_monthly_budget_usd))
        self.default_daily_budget_usd = max(0.01, float(default_daily_budget_usd))
        self.default_soft_alert_pct = min(0.99, max(0.05, float(default_soft_alert_pct)))
        self._key_prefix = key_prefix
        self._local_alerted_windows: set[str] = set()

    def set_redis_client(self, redis_client: Any | None) -> None:
        """Attach or replace async Redis client after lifespan startup."""
        self._redis = redis_client

    async def initialize(self) -> None:
        """Initialize backing schema and runtime connections for ``DistributedFinOpsBudget``."""
        await self.ledger_store.initialize()

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``DistributedFinOpsBudget``."""
        await self.ledger_store.close()

    @staticmethod
    async def _call_redis(fn: Any, *args: Any, **kwargs: Any) -> Any:
        res = fn(*args, **kwargs)
        return await res if inspect.isawaitable(res) else res

    async def _resolve_limits(self, squad_id: str) -> tuple[float, float, float]:
        if self.platform_store is not None:
            try:
                squad = await self.platform_store.get_squad(squad_id)
                if squad is not None:
                    return (
                        max(0.01, float(squad.monthly_budget_usd)),
                        max(0.01, float(squad.daily_budget_usd)),
                        min(0.99, max(0.05, float(squad.soft_alert_pct))),
                    )
            except Exception as exc:
                logger.warning(
                    "Failed to resolve squad '%s' limits (%s); using defaults",
                    squad_id,
                    exc,
                )
        return (
            self.default_monthly_budget_usd,
            self.default_daily_budget_usd,
            self.default_soft_alert_pct,
        )

    async def _read_redis_counter(self, key: str) -> float:
        if self._redis is None or not callable(getattr(self._redis, "get", None)):
            return 0.0
        try:
            raw = await self._call_redis(self._redis.get, key)
            if raw is None:
                return 0.0
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="ignore")
            return float(raw)
        except Exception:
            return 0.0

    async def _bump_redis_counters(self, squad_id: str, cost_usd: float, now: datetime) -> None:
        if self._redis is None or cost_usd <= 0.0:
            return
        incr_fn = getattr(self._redis, "incrbyfloat", None)
        if not callable(incr_fn):
            return
        month_key = f"{self._key_prefix}{squad_id}:month:{now.strftime('%Y-%m')}"
        day_key = f"{self._key_prefix}{squad_id}:day:{now.strftime('%Y-%m-%d')}"
        try:
            await self._call_redis(incr_fn, month_key, float(cost_usd))
            await self._call_redis(incr_fn, day_key, float(cost_usd))
            exp_fn = getattr(self._redis, "expire", None)
            if callable(exp_fn):
                await self._call_redis(exp_fn, month_key, 35 * 86400)
                await self._call_redis(exp_fn, day_key, 2 * 86400)
        except Exception as exc:
            logger.warning(
                "Redis FinOps counter increment degraded (%s); DB ledger authoritative",
                exc,
            )

    async def _claim_soft_alert_once(self, squad_id: str, window_tag: str) -> bool:
        dedup_key = f"{self._key_prefix}{squad_id}:soft_alert:{window_tag}"
        if self._redis is not None and callable(getattr(self._redis, "set", None)):
            try:
                claimed = await self._call_redis(
                    self._redis.set, dedup_key, "1", nx=True, ex=35 * 86400
                )
                return bool(claimed)
            except Exception as exc:
                logger.warning("Redis soft-alert dedup unavailable (%s); using local dedup", exc)
        if dedup_key in self._local_alerted_windows:
            return False
        self._local_alerted_windows.add(dedup_key)
        return True

    async def get_squad_status(
        self, squad_id: str, *, now: datetime | None = None
    ) -> SquadBudgetStatus:
        """Retrieve squad status for ``DistributedFinOpsBudget``.

        Args:
            squad_id: Input value for squad id.
            now: Input value for now.

        Returns:
            SquadBudgetStatus: Computed result of ``get_squad_status``.
        """
        current = now or datetime.now(UTC)
        month_start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)

        monthly_base, daily_base, soft_pct = await self._resolve_limits(squad_id)
        db_month = await self.ledger_store.sum_spend(squad_id, since=month_start)
        db_day = await self.ledger_store.sum_spend(squad_id, since=day_start)

        redis_month = await self._read_redis_counter(
            f"{self._key_prefix}{squad_id}:month:{current.strftime('%Y-%m')}"
        )
        redis_day = await self._read_redis_counter(
            f"{self._key_prefix}{squad_id}:day:{current.strftime('%Y-%m-%d')}"
        )

        monthly_spent = max(db_month, redis_month)
        daily_spent = max(db_day, redis_day)

        overrides = await self.ledger_store.list_active_overrides(squad_id, now=current)
        override_total = sum(max(0.0, o.additional_usd) for o in overrides)
        eff_monthly = monthly_base + override_total
        eff_daily = daily_base + override_total

        monthly_util = monthly_spent / eff_monthly if eff_monthly > 0 else 1.0
        daily_util = daily_spent / eff_daily if eff_daily > 0 else 1.0
        soft_triggered = max(monthly_util, daily_util) >= soft_pct
        hard_exceeded = monthly_spent >= eff_monthly or daily_spent >= eff_daily

        return SquadBudgetStatus(
            squad_id=squad_id,
            monthly_budget_usd=monthly_base,
            daily_budget_usd=daily_base,
            active_override_usd=override_total,
            effective_monthly_limit_usd=eff_monthly,
            effective_daily_limit_usd=eff_daily,
            monthly_spent_usd=monthly_spent,
            daily_spent_usd=daily_spent,
            monthly_utilization_pct=monthly_util,
            daily_utilization_pct=daily_util,
            soft_alert_pct=soft_pct,
            soft_alert_triggered=soft_triggered,
            hard_cap_exceeded=hard_exceeded,
            active_overrides=tuple(overrides),
        )

    async def check_can_start(
        self,
        squad_id: str,
        *,
        estimated_cost_usd: float = 0.0,
        now: datetime | None = None,
    ) -> SquadBudgetStatus:
        """Fail closed with ``SquadBudgetExceededError`` when squad hits 100% hard cap."""
        status = await self.get_squad_status(squad_id, now=now)
        projected_monthly = status.monthly_spent_usd + max(0.0, float(estimated_cost_usd))
        projected_daily = status.daily_spent_usd + max(0.0, float(estimated_cost_usd))
        if (
            status.hard_cap_exceeded
            or projected_monthly > status.effective_monthly_limit_usd
            or projected_daily > status.effective_daily_limit_usd
        ):
            raise SquadBudgetExceededError(status)
        return status

    async def record_spend(
        self,
        *,
        squad_id: str,
        cost_usd: float,
        run_id: str = "",
        stage_name: str = "",
        provider: str = "",
        model: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cache_read_tokens: int = 0,
        sandbox_seconds: float = 0.0,
        now: datetime | None = None,
    ) -> BudgetChargeResult:
        """Record spend for ``DistributedFinOpsBudget``.

        Args:
            squad_id: Input value for squad id.
            cost_usd: Input value for cost usd.
            run_id: Input value for run id.
            stage_name: Input value for stage name.
            provider: Input value for provider.
            model: Input value for model.
            prompt_tokens: Input value for prompt tokens.
            completion_tokens: Input value for completion tokens.
            cache_read_tokens: Input value for cache read tokens.
            sandbox_seconds: Input value for sandbox seconds.
            now: Input value for now.

        Returns:
            BudgetChargeResult: Computed result of ``record_spend``.
        """
        current = now or datetime.now(UTC)
        entry = BudgetLedgerEntry(
            entry_id=new_ledger_entry_id(),
            squad_id=squad_id,
            run_id=run_id,
            stage_name=stage_name,
            provider=provider,
            model=model,
            prompt_tokens=max(0, int(prompt_tokens)),
            completion_tokens=max(0, int(completion_tokens)),
            cache_read_tokens=max(0, int(cache_read_tokens)),
            sandbox_seconds=max(0.0, float(sandbox_seconds)),
            cost_usd=max(0.0, float(cost_usd)),
            created_at=current,
        )
        await self.ledger_store.record_entry(entry)
        await self._bump_redis_counters(squad_id, entry.cost_usd, current)
        status = await self.get_squad_status(squad_id, now=current)

        soft_alert_newly_triggered = False
        if status.soft_alert_triggered:
            window_tag = current.strftime("%Y-%m")
            if await self._claim_soft_alert_once(squad_id, window_tag):
                soft_alert_newly_triggered = True
                logger.warning(
                    "FinOps soft alert (>=%.0f%%) triggered for squad '%s': "
                    "monthly=$%.4f/$%.2f (%.1f%%)",
                    status.soft_alert_pct * 100.0,
                    squad_id,
                    status.monthly_spent_usd,
                    status.effective_monthly_limit_usd,
                    status.monthly_utilization_pct * 100.0,
                )
                if self._alert_callback is not None:
                    cb_res = self._alert_callback(status)
                    if inspect.isawaitable(cb_res):
                        await cb_res

        return BudgetChargeResult(
            entry=entry,
            status=status,
            soft_alert_newly_triggered=soft_alert_newly_triggered,
            hard_cap_exceeded=status.hard_cap_exceeded,
        )

    async def grant_override(
        self,
        *,
        squad_id: str,
        granted_by: str,
        additional_usd: float,
        reason: str,
        ttl_hours: float = 24.0,
        now: datetime | None = None,
    ) -> tuple[BudgetOverrideRecord, SquadBudgetStatus]:
        """Execute grant override for ``DistributedFinOpsBudget``.

        Args:
            squad_id: Input value for squad id.
            granted_by: Input value for granted by.
            additional_usd: Input value for additional usd.
            reason: Input value for reason.
            ttl_hours: Input value for ttl hours.
            now: Input value for now.

        Returns:
            tuple[BudgetOverrideRecord, SquadBudgetStatus]: Computed result of ``grant_override``.
        """
        if additional_usd <= 0.0:
            raise ValueError("additional_usd must be positive")
        if ttl_hours <= 0.0:
            raise ValueError("ttl_hours must be positive")
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValueError("Override reason must be non-empty")

        current = now or datetime.now(UTC)
        expires_at = current + timedelta(hours=float(ttl_hours))
        override_id = new_override_id()
        audit_event_id = ""

        if self.audit_logger is not None:
            evt = AuditEvent(
                event_type=AuditEventType.CONFIG_CHANGED,
                timestamp=current,
                user_id=granted_by,
                subject_id=None,
                action=(
                    f"Granted FinOps budget override +${additional_usd:.2f} "
                    f"for squad '{squad_id}'"
                ),
                resource_type="finops_budget_override",
                resource_id=override_id,
                result="success",
                metadata={
                    "tenant_id": squad_id,
                    "additional_usd": round(additional_usd, 4),
                    "ttl_hours": round(ttl_hours, 2),
                    "expires_at": expires_at.isoformat(),
                    "reason": cleaned_reason,
                },
            )
            await self.audit_logger.log(evt)
            audit_event_id = str(evt.event_id or "")

        override = BudgetOverrideRecord(
            override_id=override_id,
            squad_id=squad_id,
            granted_by=granted_by,
            additional_usd=float(additional_usd),
            reason=cleaned_reason,
            expires_at=expires_at,
            audit_event_id=audit_event_id,
            created_at=current,
        )
        await self.ledger_store.record_override(override)
        status = await self.get_squad_status(squad_id, now=current)
        return override, status
