"""Reference Enterprise ``AuditPort`` with SHA-256 hash chaining & SIEM sink (v7.2.0)."""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class EnterpriseAuditEntry:
    """Single immutable SHA-256 hash-chained enterprise audit log entry."""

    sequence: int
    timestamp: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str


class EnterpriseHashChainedAuditAdapter:
    """Reference ``AuditPort`` providing tamper-evident SHA-256 hash chaining + SIEM sink."""

    GENESIS_HASH = "0" * 64

    def __init__(
        self,
        *,
        siem_sink: Callable[[EnterpriseAuditEntry], Any] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._entries: list[EnterpriseAuditEntry] = []
        self._siem_sink = siem_sink

    @staticmethod
    def _serialize_event(event: Any) -> dict[str, Any]:
        if isinstance(event, Mapping):
            return dict(event)
        to_dict = getattr(event, "to_dict", None)
        if callable(to_dict):
            return dict(to_dict())
        if hasattr(event, "__dict__"):
            return {k: str(v) for k, v in vars(event).items() if not k.startswith("_")}
        return {"raw": str(event)}

    @staticmethod
    def _compute_hash(
        sequence: int,
        timestamp: str,
        payload: dict[str, Any],
        prev_hash: str,
    ) -> str:
        canonical = json.dumps(
            {
                "sequence": sequence,
                "timestamp": timestamp,
                "payload": payload,
                "prev_hash": prev_hash,
            },
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def log(self, event: Any) -> EnterpriseAuditEntry:
        """Append ``event`` to the hash chain and forward to an optional SIEM sink."""
        payload = self._serialize_event(event)
        timestamp = datetime.now(UTC).isoformat()
        with self._lock:
            seq = len(self._entries) + 1
            prev_hash = self._entries[-1].entry_hash if self._entries else self.GENESIS_HASH
            entry_hash = self._compute_hash(seq, timestamp, payload, prev_hash)
            entry = EnterpriseAuditEntry(
                sequence=seq,
                timestamp=timestamp,
                payload=payload,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
            self._entries.append(entry)

        if self._siem_sink is not None:
            result = self._siem_sink(entry)
            if inspect.isawaitable(result):
                await result
        return entry

    @property
    def entries(self) -> list[EnterpriseAuditEntry]:
        """Return a snapshot copy of all recorded hash-chained audit entries."""
        with self._lock:
            return list(self._entries)

    def verify_chain(self) -> bool:
        """Recompute every SHA-256 link from genesis and return True iff unbroken."""
        with self._lock:
            expected_prev = self.GENESIS_HASH
            for idx, entry in enumerate(self._entries, start=1):
                if entry.sequence != idx or entry.prev_hash != expected_prev:
                    return False
                recomputed = self._compute_hash(
                    entry.sequence,
                    entry.timestamp,
                    entry.payload,
                    entry.prev_hash,
                )
                if not hmac.compare_digest(recomputed, entry.entry_hash):
                    return False
                expected_prev = entry.entry_hash
        return True


__all__ = ["EnterpriseAuditEntry", "EnterpriseHashChainedAuditAdapter"]
