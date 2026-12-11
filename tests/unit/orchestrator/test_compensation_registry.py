"""Unit tests for CompensationRegistry and built-in handlers (W5-01)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from product_value_system.orchestrator import CompensationRegistry

pytestmark = pytest.mark.unit


def test_register_and_lookup_case_insensitive() -> None:
    reg = CompensationRegistry()

    def _undo(ctx: Any) -> str:
        return f"undone:{ctx}"

    reg.register("Custom.Action", _undo, description="Undo custom action")
    assert reg.has_compensation("custom.action") is True
    assert reg.is_reversible("CUSTOM.ACTION") is True
    assert reg.get_compensation("custom.action") is _undo
    assert reg.list_registered() == ["custom.action"]


def test_register_compensation_alias() -> None:
    reg = CompensationRegistry()
    reg.register_compensation("alias.op", lambda: "ok")
    assert reg.has_compensation("alias.op") is True


def test_register_validation_errors() -> None:
    reg = CompensationRegistry()
    with pytest.raises(ValueError, match="non-empty"):
        reg.register("   ", lambda: None)
    with pytest.raises(TypeError, match="callable"):
        reg.register("bad.op", "not-callable")  # type: ignore[arg-type]


def test_register_overwrite_guard() -> None:
    reg = CompensationRegistry()
    reg.register("dup.op", lambda: 1)
    with pytest.raises(ValueError, match="already registered"):
        reg.register("dup.op", lambda: 2, overwrite=False)
    reg.register("dup.op", lambda: 2, overwrite=True)
    fn = reg.get_compensation("dup.op")
    assert fn is not None and fn() == 2


def test_unregister_and_unknown_lookup() -> None:
    reg = CompensationRegistry()
    reg.register("temp.op", lambda: None)
    assert reg.unregister("temp.op") is True
    assert reg.unregister("temp.op") is False
    assert reg.has_compensation("missing.op") is False
    assert reg.get_compensation("missing.op") is None
    assert reg.is_reversible("missing.op") is True


def test_register_builtins_direct_and_context_manager() -> None:
    reg1 = CompensationRegistry()
    reg1.register_builtin_compensations()
    assert reg1.list_registered() == [
        "agent.tool_call",
        "api.call",
        "db.insert",
        "db.update",
        "file.create",
    ]
    assert "llm.call" in reg1.list_registered(include_non_reversible=True)
    assert reg1.has_compensation("llm.call") is False
    assert reg1.is_reversible("llm.call") is False
    assert reg1.get_compensation("llm.call") is None

    reg2 = CompensationRegistry()
    with reg2.register_builtin_compensations() as entered:
        assert entered is reg2
        assert reg2.has_compensation("db.insert") is True


async def test_execute_missing_handler_raises_key_error() -> None:
    reg = CompensationRegistry()
    with pytest.raises(KeyError, match="unknown.op"):
        await reg.execute_compensation("unknown.op")


async def test_execute_zero_arg_and_varargs_handlers() -> None:
    reg = CompensationRegistry()
    reg.register("zero.arg", lambda: "done-zero")
    reg.register("var.arg", lambda *args: f"args:{args[0]}")
    assert await reg.execute_compensation("zero.arg", {"ignored": True}) == "done-zero"
    assert await reg.execute_compensation("var.arg", "payload") == "args:payload"


async def test_execute_compensation_with_idempotency_key() -> None:
    reg = CompensationRegistry()
    count = 0

    async def _undo(ctx: dict[str, Any]) -> dict[str, Any]:
        nonlocal count
        count += 1
        return {"count": count, "id": ctx["id"]}

    reg.register("charge.card", _undo)
    r1 = await reg.execute_compensation("charge.card", {"id": "c1"}, idempotency_key="idem-c1")
    r2 = await reg.execute_compensation("charge.card", {"id": "c1"}, idempotency_key="idem-c1")
    assert r1 == r2 == {"count": 1, "id": "c1"}
    assert count == 1


async def test_builtin_db_insert_store_and_callback_and_noop() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    store: dict[str, Any] = {"r1": {"v": 1}}
    res_store = await reg.execute_compensation("db.insert", {"record_id": "r1", "store": store})
    assert res_store["removed"] is True
    assert "r1" not in store

    deleted: list[Any] = []

    async def _del(rec_id: Any) -> None:
        deleted.append(rec_id)

    res_cb = await reg.execute_compensation("db.insert", {"id": "r2", "delete_fn": _del})
    assert res_cb["mode"] == "callback"
    assert deleted == ["r2"]

    res_noop = await reg.execute_compensation("db.insert", {"record_id": "r3"})
    assert res_noop["noop"] is True


async def test_builtin_db_update_store_and_callback_and_noop() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    store: dict[str, Any] = {"r1": "new"}
    res_store = await reg.execute_compensation(
        "db.update", {"record_id": "r1", "previous_value": "old", "store": store}
    )
    assert res_store["restored"] is True
    assert store["r1"] == "old"

    restored: list[tuple[Any, Any]] = []

    async def _upd(rec_id: Any, prev: Any) -> None:
        restored.append((rec_id, prev))

    res_cb = await reg.execute_compensation(
        "db.update", {"id": "r2", "previous_value": 99, "update_fn": _upd}
    )
    assert res_cb["mode"] == "callback"
    assert restored == [("r2", 99)]

    res_sync = await reg.execute_compensation(
        "db.update", {"id": "r3", "previous_value": 1, "update_fn": lambda _i, _p: None}
    )
    assert res_sync["mode"] == "callback"
    assert (await reg.execute_compensation("db.update", {}))["noop"] is True


async def test_builtin_file_create_removes_idempotently(tmp_path: Path) -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    target = tmp_path / "artifact.txt"
    target.write_text("synthetic", encoding="utf-8")

    r1 = await reg.execute_compensation("file.create", {"path": str(target)})
    r2 = await reg.execute_compensation("file.create", target)
    r3 = await reg.execute_compensation("file.create", {})
    assert r1["removed"] is True
    assert target.exists() is False
    assert r2["removed"] is False
    assert r3["removed"] is False


async def test_builtin_api_call_callback_and_noop() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    seen: list[Any] = []

    async def _reverse(payload: Any) -> str:
        seen.append(payload)
        return "reverted"

    r1 = await reg.execute_compensation(
        "api.call", {"reverse_fn": _reverse, "payload": {"ref": "tx-1"}}
    )
    assert r1["result"] == "reverted"
    assert seen == [{"ref": "tx-1"}]
    assert (await reg.execute_compensation("api.call", {}))["noop"] is True


async def test_builtin_agent_tool_call_callback_and_noop() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    r1 = await reg.execute_compensation(
        "agent.tool_call", {"undo_fn": lambda res: f"undo:{res}", "result": "ticket-9"}
    )
    assert r1["result"] == "undo:ticket-9"
    assert (await reg.execute_compensation("agent.tool_call", {}))["noop"] is True


async def test_builtin_llm_call_returns_non_reversible_noop() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    res = await reg.execute_compensation("llm.call", {"prompt": "hello"})
    assert res == {"compensated": "llm.call", "reversible": False, "noop": True}


async def test_custom_non_reversible_handler() -> None:
    reg = CompensationRegistry()
    reg.register("email.send", lambda _c: None, reversible=False)
    assert reg.has_compensation("email.send") is False
    assert reg.is_reversible("email.send") is False
    res = await reg.execute_compensation("email.send", {})
    assert res["reversible"] is False


async def test_db_insert_idempotent_second_delete_from_store() -> None:
    reg = CompensationRegistry()
    reg.register_builtin_compensations()
    store: dict[str, Any] = {"item": 1}
    first = await reg.execute_compensation("db.insert", {"record_id": "item", "store": store})
    second = await reg.execute_compensation("db.insert", {"record_id": "item", "store": store})
    assert first["removed"] is True
    assert second["removed"] is False


def test_list_registered_sorted_order() -> None:
    reg = CompensationRegistry()
    reg.register("z.op", lambda: None)
    reg.register("a.op", lambda: None)
    reg.register("m.op", lambda: None)
    assert reg.list_registered() == ["a.op", "m.op", "z.op"]


async def test_execute_sync_handler_propagates_error() -> None:
    reg = CompensationRegistry()

    def _boom(_ctx: Any) -> None:
        raise RuntimeError("comp boom")

    reg.register("fail.op", _boom)
    with pytest.raises(RuntimeError, match="comp boom"):
        await reg.execute_compensation("fail.op", {})


def test_registry_default_idempotency_store_created() -> None:
    reg = CompensationRegistry()
    assert reg.idempotency_store is not None
