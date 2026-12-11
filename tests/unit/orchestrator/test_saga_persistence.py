"""Unit tests for SagaPersistence across memory, SQLite WAL, and fake PostgreSQL pool."""

from __future__ import annotations

import builtins
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from product_value_system.orchestrator import (
    InMemorySagaPersistence,
    SagaAlreadyExistsError,
    SagaNotFoundError,
    SagaOptimisticLockError,
    SagaPersistence,
    SagaPersistenceError,
    SagaState,
    StepStatus,
)

pytestmark = pytest.mark.unit


class _FakeAsyncPGPool:
    """Lightweight asyncpg pool stub exercising SQL parameter flows offline."""

    def __init__(self) -> None:
        self.sagas: dict[str, dict[str, Any]] = {}
        self.steps: dict[str, dict[int, dict[str, Any]]] = {}
        self.closed = False
        self.fail_next_execute: Exception | None = None

    async def fetchval(self, query: str, *args: Any) -> Any:
        if query.strip() == "SELECT 1":
            return 1
        if "AND version = $6 RETURNING version" in query:
            status, updated_at, comp_at, error, saga_id, expected = args
            row = self.sagas.get(saga_id)
            if row is None or row["version"] != expected:
                return None
            row["status"] = status
            row["version"] += 1
            row["updated_at"] = updated_at
            if comp_at is not None:
                row["completed_at"] = comp_at
            if error is not None:
                row["error"] = error
            return row["version"]
        if "WHERE saga_id = $5 RETURNING version" in query:
            status, updated_at, comp_at, error, saga_id = args
            row = self.sagas.get(saga_id)
            if row is None:
                return None
            row["status"] = status
            row["version"] += 1
            row["updated_at"] = updated_at
            if comp_at is not None:
                row["completed_at"] = comp_at
            if error is not None:
                row["error"] = error
            return row["version"]
        return None

    async def execute(self, query: str, *args: Any) -> str:
        if self.fail_next_execute is not None:
            exc = self.fail_next_execute
            self.fail_next_execute = None
            raise exc
        if query.startswith("INSERT INTO sagas"):
            saga_id, status, started_at, updated_at, meta_json = args
            if saga_id in self.sagas:
                raise RuntimeError("duplicate key violates unique constraint")
            self.sagas[saga_id] = {
                "saga_id": saga_id,
                "status": status,
                "version": 1,
                "started_at": started_at,
                "updated_at": updated_at,
                "completed_at": None,
                "error": None,
                "metadata": meta_json,
            }
            self.steps[saga_id] = {}
            return "INSERT 0 1"
        if query.startswith("INSERT INTO saga_steps"):
            (
                saga_id,
                step_num,
                step_id,
                action,
                comp,
                status,
                res_json,
                error,
                retries,
                dur,
                started_at,
                completed_at,
                meta_json,
            ) = args
            self.steps[saga_id][step_num] = {
                "step_number": step_num,
                "step_id": step_id,
                "action": action,
                "compensation": comp,
                "status": status,
                "result": res_json,
                "error": error,
                "retries": retries,
                "duration_ms": dur,
                "started_at": started_at,
                "completed_at": completed_at,
                "metadata": meta_json,
            }
            return "INSERT 0 1"
        if query.startswith("UPDATE saga_steps"):
            status, error, completed_at, saga_id, step_num = args
            step = self.steps[saga_id][step_num]
            step["status"] = status
            if error is not None:
                step["error"] = error
            step["completed_at"] = completed_at
            return "UPDATE 1"
        return "OK"

    async def fetchrow(self, _query: str, saga_id: str) -> dict[str, Any] | None:
        return self.sagas.get(saga_id)

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "FROM sagas WHERE status = ANY($1::text[]) AND started_at <= $2" in query:
            statuses, cutoff = args
            return [
                {"saga_id": r["saga_id"]}
                for r in self.sagas.values()
                if r["status"] in statuses and r["started_at"] <= cutoff
            ]
        if "FROM sagas WHERE status = ANY($1::text[]) ORDER BY" in query:
            (statuses,) = args
            return [
                {"saga_id": r["saga_id"]} for r in self.sagas.values() if r["status"] in statuses
            ]
        if "FROM saga_steps WHERE saga_id = $1" in query:
            (saga_id,) = args
            return [self.steps[saga_id][k] for k in sorted(self.steps.get(saga_id, {}))]
        if query.startswith("DELETE FROM sagas"):
            statuses, cutoff = args
            victims = [
                sid
                for sid, r in list(self.sagas.items())
                if r["status"] in statuses
                and r["completed_at"] is not None
                and r["completed_at"] < cutoff
            ]
            for sid in victims:
                del self.sagas[sid]
            return [{"saga_id": sid} for sid in victims]
        return []

    async def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("backend", ["memory", "sqlite", "postgres"])
async def test_crud_and_history_across_backends(backend: str, tmp_path: Path) -> None:
    if backend == "memory":
        store: SagaPersistence = InMemorySagaPersistence()
    elif backend == "sqlite":
        store = SagaPersistence(f"sqlite:///{tmp_path / 'sagas.db'}")
    else:
        store = SagaPersistence(
            "postgresql://saga-host.internal:5432/sagas_test",
            pg_pool=_FakeAsyncPGPool(),
        )
    await store.initialize()
    assert await store.health_check() is True

    created = await store.create_saga("s-1", metadata={"env": "test"})
    assert created.status == SagaState.PENDING
    assert created.version == 1

    with pytest.raises(SagaAlreadyExistsError):
        await store.create_saga("s-1")

    fetched = await store.get_saga_by_id("s-1")
    assert fetched.metadata == {"env": "test"}

    new_ver = await store.update_saga_status("s-1", SagaState.RUNNING, expected_version=1)
    assert new_ver == 2

    with pytest.raises(SagaOptimisticLockError):
        await store.update_saga_status("s-1", SagaState.COMPLETED, expected_version=1)

    await store.checkpoint_step(
        "s-1",
        1,
        {"step_id": "step-a", "action": "db.insert", "compensation": "db.insert"},
        {"id": 10},
        status=StepStatus.COMPLETED,
    )
    await store.update_step_status("s-1", 1, StepStatus.COMPENSATED, error="rolled back")
    await store.update_saga_status("s-1", SagaState.COMPENSATED, error="done")

    history = await store.get_saga_history("s-1")
    assert history.saga.status == SagaState.COMPENSATED
    assert len(history.steps) == 1
    assert history.steps[0].status == StepStatus.COMPENSATED
    assert history.steps[0].result == {"id": 10}
    await store.close()


@pytest.mark.parametrize("backend", ["memory", "sqlite", "postgres"])
async def test_find_incomplete_and_cleanup_across_backends(backend: str, tmp_path: Path) -> None:
    if backend == "memory":
        store: SagaPersistence = InMemorySagaPersistence(retention_days=7)
    elif backend == "sqlite":
        store = SagaPersistence(str(tmp_path / "clean.db"), retention_days=7)
    else:
        store = SagaPersistence(
            "postgres://saga-host.internal:5432/sagas_test",
            pg_pool=_FakeAsyncPGPool(),
            retention_days=7,
        )
    await store.initialize()
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    await store.create_saga("old-run", started_at=base - timedelta(hours=30))
    await store.update_saga_status("old-run", SagaState.RUNNING)
    await store.create_saga("new-comp", started_at=base - timedelta(hours=1))
    await store.update_saga_status("new-comp", SagaState.COMPENSATING)
    await store.create_saga("done-saga", started_at=base)
    await store.update_saga_status("done-saga", SagaState.COMPLETED)

    assert set(await store.find_incomplete_sagas()) == {"old-run", "new-comp"}
    assert await store.find_incomplete_sagas(started_before=base - timedelta(hours=24)) == [
        "old-run"
    ]
    assert await store.cleanup_completed_sagas(now=datetime.now(UTC) + timedelta(days=1)) == 0
    assert await store.cleanup_completed_sagas(now=datetime.now(UTC) + timedelta(days=10)) == 1
    assert await store.cleanup_completed_sagas(now=datetime.now(UTC) + timedelta(days=10)) == 0
    await store.close()


async def test_sqlite_enables_wal_and_survives_reopen(tmp_path: Path) -> None:
    db_file = tmp_path / "nested" / "wal_sagas.db"
    s1 = SagaPersistence(f"sqlite:///{db_file}")
    await s1.initialize()
    await s1.create_saga("persist-1")
    await s1.checkpoint_step(
        "persist-1",
        1,
        {"step_id": "s1"},
        {"ok": 1},
        saga_status=SagaState.RUNNING,
    )
    await s1.close()

    with sqlite3.connect(db_file) as raw:
        mode = raw.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"

    s2 = SagaPersistence(f"sqlite:///{db_file}")
    await s2.initialize()
    hist = await s2.get_saga_history("persist-1")
    assert hist.saga.status == SagaState.RUNNING
    assert hist.steps[0].result == {"ok": 1}
    await s2.close()


async def test_sqlite_checkpoint_with_terminal_saga_status() -> None:
    store = SagaPersistence("sqlite:///:memory:")
    await store.initialize()
    await store.initialize()  # idempotent
    await store.create_saga("term-1")
    await store.checkpoint_step(
        "term-1", 1, {"step_id": "only"}, "ok", saga_status=SagaState.COMPLETED
    )
    rec = await store.get_saga("term-1")
    assert rec.status == SagaState.COMPLETED
    assert rec.completed_at is not None
    await store.close()


async def test_memory_checkpoint_with_terminal_saga_status_and_missing_step_update() -> None:
    store = InMemorySagaPersistence()
    await store.create_saga("m1", started_at=datetime(2026, 12, 1, 0, 0))
    await store.checkpoint_step("m1", 1, {"step_id": "only"}, "ok", saga_status=SagaState.COMPLETED)
    await store.update_step_status("m1", 99, StepStatus.COMPENSATED)
    await store.update_step_status("missing", 1, StepStatus.COMPENSATED)
    assert (await store.get_saga("m1")).completed_at is not None


def test_init_validation_and_storage_type_inference() -> None:
    with pytest.raises(ValueError, match="retention_days"):
        SagaPersistence(retention_days=-1)
    with pytest.raises(ValueError, match="Unsupported"):
        SagaPersistence("sqlite:///:memory:", storage_type="unknown")  # type: ignore[arg-type]
    assert SagaPersistence("memory://").storage_type == "memory"
    assert SagaPersistence("sqlite://").storage_type == "sqlite"


async def test_uninitialized_and_closed_guards() -> None:
    store = SagaPersistence("sqlite:///:memory:")
    assert await store.health_check() is False
    with pytest.raises(SagaPersistenceError, match="initialize"):
        await store.get_saga("x")
    await store.initialize()
    await store.close()
    await store.close()  # idempotent
    assert await store.health_check() is False
    with pytest.raises(SagaPersistenceError, match="closed"):
        await store.create_saga("x")


@pytest.mark.parametrize("backend", ["memory", "sqlite", "postgres"])
async def test_not_found_errors(backend: str) -> None:
    if backend == "memory":
        store: SagaPersistence = InMemorySagaPersistence()
    elif backend == "sqlite":
        store = SagaPersistence("sqlite:///:memory:")
    else:
        store = SagaPersistence(
            "postgresql://saga-host.internal:5432/sagas_test",
            pg_pool=_FakeAsyncPGPool(),
        )
    await store.initialize()
    with pytest.raises(SagaNotFoundError):
        await store.get_saga("nope")
    with pytest.raises(SagaNotFoundError):
        await store.update_saga_status("nope", SagaState.RUNNING)
    if backend != "postgres":
        with pytest.raises(SagaNotFoundError):
            await store.checkpoint_step("nope", 1, {"step_id": "a"}, 1)
    await store.close()


async def test_create_saga_empty_id_raises() -> None:
    store = InMemorySagaPersistence()
    with pytest.raises(ValueError, match="non-empty"):
        await store.create_saga("   ")


async def test_sql_injection_payload_treated_as_literal(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'sqli.db'}")
    await store.initialize()
    evil_id = "saga-1'; DROP TABLE sagas; --"
    await store.create_saga(evil_id, metadata={"note": "'; DELETE FROM saga_steps; --"})
    rec = await store.get_saga(evil_id)
    assert rec.saga_id == evil_id
    await store.create_saga("victim-safe")
    assert (await store.get_saga("victim-safe")).saga_id == "victim-safe"
    await store.close()


async def test_postgresql_missing_asyncpg_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def _block_asyncpg(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "asyncpg":
            raise ImportError("no asyncpg")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "asyncpg", raising=False)
    monkeypatch.setattr(builtins, "__import__", _block_asyncpg)
    store = SagaPersistence("postgresql://saga-host.internal:5432/sagas_test")
    with pytest.raises(SagaPersistenceError, match="asyncpg"):
        await store.initialize()


async def test_postgresql_lazy_create_pool_success_and_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool = _FakeAsyncPGPool()
    fake_mod = ModuleType("asyncpg")

    async def _create_pool(dsn: str) -> _FakeAsyncPGPool:
        assert dsn.startswith("postgresql://")
        return fake_pool

    fake_mod.create_pool = _create_pool  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "asyncpg", fake_mod)
    store = SagaPersistence("postgresql://saga-host.internal:5432/sagas_test")
    await store.initialize()
    await store.close()
    assert fake_pool.closed is True

    async def _boom(dsn: str) -> Any:
        raise OSError(f"refused {dsn}")

    fake_mod.create_pool = _boom  # type: ignore[attr-defined]
    failing = SagaPersistence("postgresql://saga-host.internal:5432/sagas_test")
    with pytest.raises(SagaPersistenceError, match="Failed to connect"):
        await failing.initialize()


async def test_postgresql_non_unique_create_error_and_health_failure() -> None:
    pool = _FakeAsyncPGPool()
    pool.fail_next_execute = RuntimeError("connection reset")
    store = SagaPersistence("postgresql://saga-host.internal:5432/sagas_test", pg_pool=pool)
    await store.initialize()
    with pytest.raises(SagaPersistenceError, match="connection reset"):
        await store.create_saga("s-err")

    async def _broken_fetchval(_q: str, *_a: Any) -> Any:
        raise RuntimeError("down")

    pool.fetchval = _broken_fetchval  # type: ignore[method-assign]
    assert await store.health_check() is False
    await store.close()
    assert pool.closed is False  # borrowed pool is not closed


async def test_sqlite_init_failure_wrapped(tmp_path: Path) -> None:
    # Point SQLite at an existing directory so open fails reliably.
    store = SagaPersistence(str(tmp_path), storage_type="sqlite")
    with pytest.raises(SagaPersistenceError, match="Failed to initialize"):
        await store.initialize()


async def test_naive_datetimes_accepted_in_queries() -> None:
    store = InMemorySagaPersistence()
    await store.create_saga("n1", started_at=datetime(2026, 1, 1, 0, 0))
    await store.update_saga_status("n1", SagaState.RUNNING)
    found = await store.find_incomplete_sagas(started_before=datetime(2026, 1, 2, 0, 0))
    assert found == ["n1"]
    assert await store.cleanup_completed_sagas(now=datetime(2026, 2, 1, 0, 0)) == 0
