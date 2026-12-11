"""End-to-end SQLite WAL integration tests for Saga Pattern orchestration (W5-01)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from product_value_system.orchestrator import (
    InMemorySagaPersistence,
    RecoveryStrategy,
    SagaCoordinator,
    SagaFailedError,
    SagaPersistence,
    SagaRecovery,
    SagaState,
    SagaStep,
    StepStatus,
    TransientSagaError,
)

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "saga_scenarios"


class _SimulatedCrash(BaseException):
    """Uncaught fatal termination sentinel leaving persisted state intact."""


def _load_fixture(name: str) -> dict[str, Any]:
    return dict(json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8")))


async def test_fixture_simple_booking_saga(tmp_path: Path) -> None:
    spec = _load_fixture("simple_saga.json")
    db_store: dict[str, Any] = {}
    api_events: list[dict[str, Any]] = []
    persistence = SagaPersistence(f"sqlite:///{tmp_path / 'simple.db'}")
    await persistence.initialize()
    coord = SagaCoordinator(persistence=persistence, trace_integration=False)

    steps = _build_steps_from_fixture(spec, tmp_path, db_store, api_events)
    res = await coord.execute_saga(spec["saga_id"], steps, metadata=spec["metadata"])
    assert res.status.value == spec["expected"]["status"]
    assert list(res.outputs.keys()) == spec["expected"]["completed_steps"]
    assert "inv-sku-100" in db_store
    assert (tmp_path / "label-order-001.txt").is_file()
    assert len(api_events) == 1
    await persistence.close()


async def test_fixture_compensation_lifo_saga(tmp_path: Path) -> None:
    spec = _load_fixture("compensation_saga.json")
    db_store: dict[str, Any] = {"catalog-latest": "4.17.0-synth"}
    api_events: list[dict[str, Any]] = []
    persistence = SagaPersistence(f"sqlite:///{tmp_path / 'comp.db'}")
    await persistence.initialize()
    coord = SagaCoordinator(persistence=persistence, trace_integration=False)

    steps = _build_steps_from_fixture(spec, tmp_path, db_store, api_events)
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga(spec["saga_id"], steps, metadata=spec["metadata"])

    assert exc_info.value.failed_step_id == spec["expected"]["failed_step"]
    assert exc_info.value.compensated_steps == spec["expected"]["compensated_steps"]
    assert "rel-2026-418" not in db_store
    assert not (tmp_path / "manifest-418.json").exists()
    assert db_store["catalog-latest"] == "4.17.0-synth"
    skipped = [s.step_id for s in steps if s.status == StepStatus.SKIPPED]
    assert skipped == spec["expected"]["skipped_steps"]
    await persistence.close()


async def test_fixture_crash_recovery_saga(tmp_path: Path) -> None:
    spec = _load_fixture("recovery_saga.json")
    db_path = tmp_path / "recovery.db"
    db_store: dict[str, Any] = {}
    api_events: list[dict[str, Any]] = []
    exec_counts: dict[str, int] = {}

    p1 = SagaPersistence(f"sqlite:///{db_path}")
    await p1.initialize()
    c1 = SagaCoordinator(
        persistence=p1,
        recovery_strategy=RecoveryStrategy(spec["recovery_strategy"]),
        trace_integration=False,
    )
    steps_run1 = _build_steps_from_fixture(
        spec,
        tmp_path,
        db_store,
        api_events,
        crash_before=spec["crash_before_step"],
        exec_counts=exec_counts,
    )
    with pytest.raises(_SimulatedCrash):
        await c1.execute_saga(spec["saga_id"], steps_run1)
    assert (await p1.get_saga(spec["saga_id"])).status.value == (
        spec["expected"]["status_before_recovery"]
    )
    await p1.close()

    p2 = SagaPersistence(f"sqlite:///{db_path}")
    await p2.initialize()
    c2 = SagaCoordinator(
        persistence=p2,
        recovery_strategy=RecoveryStrategy(spec["recovery_strategy"]),
        trace_integration=False,
    )
    steps_run2 = _build_steps_from_fixture(
        spec, tmp_path, db_store, api_events, exec_counts=exec_counts
    )
    rec = SagaRecovery(c2)
    outcome = await rec.recover_saga(spec["saga_id"], steps=steps_run2)
    assert outcome.recovered is True
    assert outcome.action_taken == spec["expected"]["recovery_action"]
    assert outcome.status.value == spec["expected"]["status_after_recovery"]
    for sid in spec["expected"]["single_execution_steps"]:
        assert exec_counts[sid] == 1
    await p2.close()


def _build_steps_from_fixture(
    spec: dict[str, Any],
    base_dir: Path,
    db_store: dict[str, Any],
    api_events: list[dict[str, Any]],
    *,
    crash_before: str | None = None,
    exec_counts: dict[str, int] | None = None,
) -> list[SagaStep]:
    built: list[SagaStep] = []
    for item in spec["steps"]:
        sid = str(item["step_id"])
        atype = str(item["action_type"])
        should_fail = bool(item.get("should_fail", False))
        err_msg = str(item.get("error_message", "failed"))
        meta: dict[str, Any] = {}

        if atype == "db.insert":
            rec_id = str(item["record_id"])
            payload = dict(item["payload"])
            meta["compensation_context"] = {"record_id": rec_id, "store": db_store}

            def _make_insert(s: str, r: str, p: dict[str, Any], fail: bool, msg: str) -> Any:
                def _fn() -> dict[str, Any]:
                    if crash_before == s:
                        raise _SimulatedCrash(s)
                    if exec_counts is not None:
                        exec_counts[s] = exec_counts.get(s, 0) + 1
                    if fail:
                        raise ValueError(msg)
                    db_store[r] = p
                    return {"record_id": r}

                return _fn

            built.append(
                SagaStep(
                    sid,
                    _make_insert(sid, rec_id, payload, should_fail, err_msg),
                    action_type=atype,
                    metadata=meta,
                )
            )
        elif atype == "db.update":
            rec_id = str(item["record_id"])
            prev = item["payload"]["previous_value"]
            new_val = item["payload"]["new_value"]
            meta["compensation_context"] = {
                "record_id": rec_id,
                "previous_value": prev,
                "store": db_store,
            }

            def _make_update(s: str, r: str, nv: Any) -> Any:
                def _fn() -> dict[str, Any]:
                    if crash_before == s:
                        raise _SimulatedCrash(s)
                    if exec_counts is not None:
                        exec_counts[s] = exec_counts.get(s, 0) + 1
                    db_store[r] = nv
                    return {"record_id": r, "value": nv}

                return _fn

            built.append(
                SagaStep(sid, _make_update(sid, rec_id, new_val), action_type=atype, metadata=meta)
            )
        elif atype == "file.create":
            fpath = base_dir / str(item["filename"])
            meta["compensation_context"] = {"path": str(fpath)}

            def _make_file(s: str, path: Path, body: dict[str, Any]) -> Any:
                def _fn() -> dict[str, str]:
                    if crash_before == s:
                        raise _SimulatedCrash(s)
                    if exec_counts is not None:
                        exec_counts[s] = exec_counts.get(s, 0) + 1
                    path.write_text(json.dumps(body), encoding="utf-8")
                    return {"path": str(path)}

                return _fn

            built.append(
                SagaStep(
                    sid,
                    _make_file(sid, fpath, dict(item["payload"])),
                    action_type=atype,
                    metadata=meta,
                )
            )
        elif atype == "api.call":
            payload = dict(item["payload"])
            meta["compensation_context"] = {
                "reverse_fn": lambda p, ev=api_events: ev.append({"reversed": p}),
                "payload": payload,
            }

            def _make_api(s: str, p: dict[str, Any], fail: bool, msg: str) -> Any:
                def _fn() -> dict[str, Any]:
                    if crash_before == s:
                        raise _SimulatedCrash(s)
                    if exec_counts is not None:
                        exec_counts[s] = exec_counts.get(s, 0) + 1
                    if fail:
                        raise ValueError(msg)
                    api_events.append(p)
                    return {"sent": True}

                return _fn

            built.append(
                SagaStep(
                    sid,
                    _make_api(sid, payload, should_fail, err_msg),
                    action_type=atype,
                    metadata=meta,
                )
            )
        else:

            def _make_generic(s: str, p: dict[str, Any]) -> Any:
                def _fn() -> dict[str, Any]:
                    if crash_before == s:
                        raise _SimulatedCrash(s)
                    if exec_counts is not None:
                        exec_counts[s] = exec_counts.get(s, 0) + 1
                    return p

                return _fn

            built.append(
                SagaStep(sid, _make_generic(sid, dict(item["payload"])), action_type=atype)
            )
    return built


async def test_1000_run_rollback_consistency_is_100_percent() -> None:
    """Validate 1,000 failing sagas across varied failure offsets achieve 100% rollback."""
    persistence = InMemorySagaPersistence()
    coord = SagaCoordinator(
        persistence=persistence,
        compensation_initial_delay_ms=0.0,
        trace_integration=False,
    )
    ledger: dict[str, int] = {}
    consistent_runs = 0
    total_runs = 1000

    for run_idx in range(total_runs):
        fail_at = (run_idx % 5) + 1
        comp_order: list[int] = []
        steps: list[SagaStep] = []
        for step_idx in range(1, 6):
            key = f"r{run_idx}:s{step_idx}"
            if step_idx == fail_at:

                def _fail(r: int = run_idx, s: int = step_idx) -> None:
                    raise RuntimeError(f"fail {r}:{s}")

                steps.append(SagaStep(f"s{step_idx}", _fail))
            else:

                def _apply(k: str = key) -> str:
                    ledger[k] = 1
                    return k

                def _undo(k: str = key, s: int = step_idx, log: list[int] = comp_order) -> None:
                    ledger.pop(k, None)
                    log.append(s)

                steps.append(SagaStep(f"s{step_idx}", _apply, _undo))

        with pytest.raises(SagaFailedError):
            await coord.execute_saga(f"consistency-{run_idx}", steps)

        expected_order = list(range(fail_at - 1, 0, -1))
        if not ledger and comp_order == expected_order:
            consistent_runs += 1

    assert consistent_runs == total_runs
    assert ledger == {}


async def test_db_update_restores_original_snapshot_on_failure(tmp_path: Path) -> None:
    records = {"acct-1": {"balance": 500}}
    store = SagaPersistence(f"sqlite:///{tmp_path / 'upd.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)

    def _debit() -> dict[str, Any]:
        records["acct-1"] = {"balance": 350}
        return {"balance": 350}

    steps = [
        SagaStep(
            "debit",
            _debit,
            action_type="db.update",
            metadata={
                "compensation_context": {
                    "record_id": "acct-1",
                    "previous_value": {"balance": 500},
                    "store": records,
                }
            },
        ),
        SagaStep("remote_credit", lambda: (_ for _ in ()).throw(RuntimeError("declined"))),
    ]
    with pytest.raises(SagaFailedError):
        await coord.execute_saga("transfer-1", steps)
    assert records["acct-1"] == {"balance": 500}
    await store.close()


async def test_agent_tool_call_and_llm_call_combined_rollback(tmp_path: Path) -> None:
    reverted_tools: list[Any] = []
    store = SagaPersistence(f"sqlite:///{tmp_path / 'agent.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    steps = [
        SagaStep("draft", lambda: "generated-plan", action_type="llm.call"),
        SagaStep(
            "create_branch",
            lambda: "feat/synth",
            action_type="agent.tool_call",
            metadata={
                "compensation_context": {"undo_fn": reverted_tools.append, "result": "feat/synth"}
            },
        ),
        SagaStep("open_pr", lambda: (_ for _ in ()).throw(RuntimeError("api 500"))),
    ]
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga("agent-saga-1", steps)
    assert exc_info.value.compensated_steps == ["create_branch"]
    assert reverted_tools == ["feat/synth"]
    await store.close()


async def test_sqlite_mixed_mode_retries_transient_then_persists_retries_count(
    tmp_path: Path,
) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'retries.db'}")
    await store.initialize()
    coord = SagaCoordinator(
        persistence=store,
        recovery_strategy=RecoveryStrategy.MIXED,
        forward_retry_delay_ms=0.0,
        trace_integration=False,
    )
    attempts = 0

    def _flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TransientSagaError("rate limited")
        return "accepted"

    res = await coord.execute_saga("retry-hist", [SagaStep("call", _flaky)])
    assert res.status == SagaState.COMPLETED
    hist = await coord.get_history("retry-hist")
    assert hist.steps[0].retries == 2
    assert hist.steps[0].result == "accepted"
    await store.close()


async def test_sqlite_reopen_preserves_full_audit_history(tmp_path: Path) -> None:
    db_file = tmp_path / "audit.db"
    p1 = SagaPersistence(f"sqlite:///{db_file}")
    await p1.initialize()
    c1 = SagaCoordinator(persistence=p1, trace_integration=False)
    await c1.execute_saga(
        "audit-1",
        [SagaStep("s1", lambda: {"a": 1}), SagaStep("s2", lambda: {"b": 2})],
        metadata={"tenant": "synth"},
    )
    await p1.close()

    p2 = SagaPersistence(f"sqlite:///{db_file}")
    await p2.initialize()
    hist = await p2.get_saga_history("audit-1")
    assert hist.saga.metadata == {"tenant": "synth"}
    assert [s.step_id for s in hist.steps] == ["s1", "s2"]
    assert all(s.status == StepStatus.COMPLETED for s in hist.steps)
    await p2.close()


def test_fixtures_contain_zero_pii_markers() -> None:
    for path in sorted(FIXTURES_DIR.glob("*.json")):
        raw = path.read_text(encoding="utf-8")
        assert "@" not in raw
        assert "password" not in raw.lower()
        assert "ssn" not in raw.lower()


async def test_sqlite_first_step_failure_requires_zero_compensations(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'first_fail.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga(
            "first-fail",
            [SagaStep("s1", lambda: (_ for _ in ()).throw(ValueError("bad")), lambda: None)],
        )
    assert exc_info.value.compensated_steps == []
    assert (await coord.get_status("first-fail")).status == SagaState.COMPENSATED
    await store.close()


async def test_sqlite_multiple_files_created_and_removed_on_rollback(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'files.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    paths = [tmp_path / f"f{i}.tmp" for i in range(4)]
    steps = [
        SagaStep(
            f"write-{i}",
            lambda p=p: (p.write_text("x", encoding="utf-8"), {"path": str(p)})[1],  # type: ignore[misc]
            action_type="file.create",
        )
        for i, p in enumerate(paths)
    ]
    steps.append(SagaStep("commit", lambda: (_ for _ in ()).throw(RuntimeError("io error"))))
    with pytest.raises(SagaFailedError):
        await coord.execute_saga("multi-file", steps)
    assert all(not p.exists() for p in paths)
    await store.close()


async def test_sqlite_hydrated_backward_recovery_after_restart_removes_files(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "hyd_files.db"
    f1 = tmp_path / "stage1.dat"
    f2 = tmp_path / "stage2.dat"
    p1 = SagaPersistence(f"sqlite:///{db_file}")
    await p1.initialize()
    c1 = SagaCoordinator(persistence=p1, trace_integration=False)
    with pytest.raises(_SimulatedCrash):
        await c1.execute_saga(
            "hyd-restart",
            [
                SagaStep(
                    "w1",
                    lambda: (f1.write_text("1", encoding="utf-8"), {"path": str(f1)})[1],
                    action_type="file.create",
                ),
                SagaStep(
                    "w2",
                    lambda: (f2.write_text("2", encoding="utf-8"), {"path": str(f2)})[1],
                    action_type="file.create",
                ),
                SagaStep("w3", lambda: (_ for _ in ()).throw(_SimulatedCrash("kill"))),
            ],
        )
    await p1.close()
    assert f1.exists() and f2.exists()

    p2 = SagaPersistence(f"sqlite:///{db_file}")
    await p2.initialize()
    rec = SagaRecovery(SagaCoordinator(persistence=p2, trace_integration=False))
    outcome = await rec.recover_saga("hyd-restart", strategy=RecoveryStrategy.BACKWARD)
    assert outcome.recovered is True
    assert outcome.compensated_steps == ["w2", "w1"]
    assert not f1.exists() and not f2.exists()
    await p2.close()


async def test_sqlite_idempotency_across_repeated_booking_submission(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'idem.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    charges: list[int] = []
    steps = [SagaStep("charge", lambda: (charges.append(100), {"charged": 100})[1])]
    first = await coord.execute_saga("order-77", steps)
    second = await coord.execute_saga("order-77", steps)
    assert first.from_cache is False
    assert second.from_cache is True
    assert charges == [100]
    await store.close()


async def test_sqlite_retention_cleanup_preserves_running_saga(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'ret.db'}", retention_days=0)
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    await coord.execute_saga("done", [SagaStep("s1", lambda: 1)])
    await store.create_saga("active")
    await store.update_saga_status("active", SagaState.RUNNING)
    from datetime import UTC, datetime, timedelta

    deleted = await store.cleanup_completed_sagas(now=datetime.now(UTC) + timedelta(seconds=5))
    assert deleted == 1
    assert await store.find_incomplete_sagas() == ["active"]
    await store.close()


@pytest.mark.integration_real
@pytest.mark.skipif(
    not os.environ.get("SAGA_DATABASE_URL"),
    reason="Requires live PostgreSQL 14+ instance via SAGA_DATABASE_URL and optional asyncpg.",
)
async def test_postgresql_live_roundtrip() -> None:
    dsn = os.environ["SAGA_DATABASE_URL"]
    store = SagaPersistence(dsn, storage_type="postgresql")
    await store.initialize()
    assert await store.health_check() is True
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    saga_id = f"live-pg-{os.getpid()}"
    res = await coord.execute_saga(saga_id, [SagaStep("ping", lambda: "pong")])
    assert res.status == SagaState.COMPLETED
    await store.close()
