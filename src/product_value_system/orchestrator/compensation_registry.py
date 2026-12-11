"""Type-safe registry of built-in and domain compensation handlers (W5-01 / ADR-009)."""

from __future__ import annotations

import inspect
import logging
import threading
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from product_value_system.orchestrator.idempotency import IdempotencyStore

logger = logging.getLogger(__name__)

CompensationHandler = Callable[..., Any]


async def _invoke_handler(handler: CompensationHandler, payload: Any) -> Any:
    sig = inspect.signature(handler)
    positional = [
        p
        for p in sig.parameters.values()
        if p.kind in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    if has_varargs or len(positional) >= 1:
        res = handler(payload)
    else:
        res = handler()
    return await res if inspect.isawaitable(res) else res


async def _compensate_db_insert(context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Delete a previously inserted record (supports callback ``delete_fn`` or mutable mapping)."""
    ctx = dict(context or {})
    record_id = ctx.get("record_id") if "record_id" in ctx else ctx.get("id")
    delete_fn = ctx.get("delete_fn")
    if callable(delete_fn):
        await _invoke_handler(delete_fn, record_id)
        return {"compensated": "db.insert", "record_id": record_id, "mode": "callback"}
    store = ctx.get("store")
    if isinstance(store, MutableMapping) and record_id is not None:
        existed = store.pop(record_id, None) is not None
        return {"compensated": "db.insert", "record_id": record_id, "removed": existed}
    return {"compensated": "db.insert", "record_id": record_id, "noop": True}


async def _compensate_db_update(context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Restore a record's previous snapshot captured prior to update."""
    ctx = dict(context or {})
    record_id = ctx.get("record_id") if "record_id" in ctx else ctx.get("id")
    previous = ctx.get("previous_value")
    update_fn = ctx.get("update_fn")
    if callable(update_fn):
        raw = update_fn(record_id, previous)
        if inspect.isawaitable(raw):
            await raw
        return {"compensated": "db.update", "record_id": record_id, "mode": "callback"}
    store = ctx.get("store")
    if isinstance(store, MutableMapping) and record_id is not None:
        store[record_id] = previous
        return {"compensated": "db.update", "record_id": record_id, "restored": True}
    return {"compensated": "db.update", "record_id": record_id, "noop": True}


async def _compensate_file_create(
    context: Mapping[str, Any] | str | Path | None = None,
) -> dict[str, Any]:
    """Idempotently remove a file created during a failed saga step."""
    raw_path = context.get("path") if isinstance(context, Mapping) else context
    if not raw_path:
        return {"compensated": "file.create", "removed": False}
    target = Path(str(raw_path))
    existed = target.exists()
    target.unlink(missing_ok=True)
    return {"compensated": "file.create", "path": str(target), "removed": existed}


async def _compensate_api_call(context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Execute a declared compensating reverse API callback when provided."""
    ctx = dict(context or {})
    reverse_fn = ctx.get("reverse_fn")
    if callable(reverse_fn):
        outcome = await _invoke_handler(reverse_fn, ctx.get("payload", ctx))
        return {"compensated": "api.call", "result": outcome}
    return {"compensated": "api.call", "noop": True}


async def _compensate_agent_tool_call(context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Undo a reversible agent tool side effect via ``undo_fn`` or record an audit no-op."""
    ctx = dict(context or {})
    undo_fn = ctx.get("undo_fn")
    if callable(undo_fn):
        outcome = await _invoke_handler(undo_fn, ctx.get("result"))
        return {"compensated": "agent.tool_call", "result": outcome}
    return {"compensated": "agent.tool_call", "noop": True}


async def _noop_llm_compensation(_context: Any = None) -> dict[str, Any]:
    """Explicit no-op placeholder marking external LLM inference calls as non-reversible."""
    logger.debug("saga.compensation.llm_noop LLM inference calls are non-reversible")
    return {"compensated": "llm.call", "reversible": False, "noop": True}


@dataclass(frozen=True, slots=True)
class CompensationEntry:
    """Metadata wrapping a registered compensation handler."""

    action_type: str
    handler: CompensationHandler
    idempotent: bool = True
    reversible: bool = True
    description: str = ""


class _BuiltinRegistrationHandle:
    """Supports both ``registry.register_builtin_compensations()`` and ``with`` usage."""

    def __init__(self, registry: CompensationRegistry, registered_keys: list[str]) -> None:
        self._registry = registry
        self._registered_keys = registered_keys

    def __enter__(self) -> CompensationRegistry:
        return self._registry

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        return None


class CompensationRegistry:
    """Thread-safe catalog mapping canonical ``action_type`` strings to rollback handlers."""

    def __init__(self, idempotency_store: IdempotencyStore | None = None) -> None:
        self._lock = threading.RLock()
        self._entries: dict[str, CompensationEntry] = {}
        self.idempotency_store = idempotency_store or IdempotencyStore()

    def register(
        self,
        action_type: str,
        compensation_handler: CompensationHandler,
        idempotent: bool = True,
        *,
        reversible: bool = True,
        description: str = "",
        overwrite: bool = True,
    ) -> None:
        """Register ``compensation_handler`` for ``action_type`` with strict validation."""
        key = action_type.strip().lower()
        if not key:
            raise ValueError("action_type must be a non-empty string")
        if not callable(compensation_handler):
            raise TypeError(f"compensation_handler for '{key}' must be callable")
        with self._lock:
            if not overwrite and key in self._entries:
                raise ValueError(f"Compensation handler already registered for '{key}'")
            self._entries[key] = CompensationEntry(
                action_type=key,
                handler=compensation_handler,
                idempotent=bool(idempotent),
                reversible=bool(reversible),
                description=description,
            )

    def register_compensation(
        self,
        action_type: str,
        handler: CompensationHandler,
        **kwargs: Any,
    ) -> None:
        """Alias for :meth:`register` matching FR-3.1 naming."""
        self.register(action_type, handler, **kwargs)

    def unregister(self, action_type: str) -> bool:
        """Remove a handler registration; return ``True`` when it existed."""
        key = action_type.strip().lower()
        with self._lock:
            return self._entries.pop(key, None) is not None

    def has_compensation(self, action_type: str) -> bool:
        """Return ``True`` when a reversible compensation handler exists for ``action_type``."""
        key = action_type.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            return entry is not None and entry.reversible

    def is_reversible(self, action_type: str) -> bool:
        """Return ``False`` if ``action_type`` is explicitly tagged non-reversible."""
        key = action_type.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            return True if entry is None else entry.reversible

    def get_compensation(self, action_type: str) -> CompensationHandler | None:
        """Retrieve the registered reversible handler, or ``None`` if absent/non-reversible."""
        key = action_type.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or not entry.reversible:
                return None
            return entry.handler

    def list_registered(self, *, include_non_reversible: bool = False) -> list[str]:
        """Return sorted canonical ``action_type`` identifiers."""
        with self._lock:
            return sorted(
                k
                for k, entry in self._entries.items()
                if include_non_reversible or entry.reversible
            )

    async def execute_compensation(
        self,
        action_type: str,
        context: Any = None,
        *,
        idempotency_key: str | None = None,
    ) -> Any:
        """Invoke the handler for ``action_type`` guarded by optional deduplication."""
        key = action_type.strip().lower()
        with self._lock:
            entry = self._entries.get(key)
        if entry is None:
            raise KeyError(f"No compensation handler registered for action_type '{action_type}'")
        if not entry.reversible:
            return await _noop_llm_compensation(context)

        if idempotency_key is not None:
            value, _from_cache = await self.idempotency_store.execute_once(
                idempotency_key,
                lambda: _invoke_handler(entry.handler, context),
            )
            return value
        return await _invoke_handler(entry.handler, context)

    def register_builtin_compensations(self) -> _BuiltinRegistrationHandle:
        """Register default handlers (callable directly or as a context manager)."""
        builtins: list[tuple[str, CompensationHandler, bool, str]] = [
            ("db.insert", _compensate_db_insert, True, "Delete record inserted by forward action"),
            ("db.update", _compensate_db_update, True, "Restore snapshot captured prior to update"),
            ("file.create", _compensate_file_create, True, "Unlink file created by forward action"),
            ("api.call", _compensate_api_call, True, "Invoke compensating reverse API callback"),
            (
                "agent.tool_call",
                _compensate_agent_tool_call,
                True,
                "Undo reversible agent tool call",
            ),
            ("llm.call", _noop_llm_compensation, False, "Non-reversible external LLM invocation"),
        ]
        names: list[str] = []
        for action_type, handler, reversible, desc in builtins:
            self.register(
                action_type,
                handler,
                idempotent=True,
                reversible=reversible,
                description=desc,
            )
            names.append(action_type)
        return _BuiltinRegistrationHandle(self, names)


__all__ = [
    "CompensationEntry",
    "CompensationHandler",
    "CompensationRegistry",
]
