"""Compact, integrity-checked state serialization for agent checkpoints (W4-03 / ADR-008).

Supports MessagePack (default) and JSON payloads, reversible encoding for common Python domain
objects, optional recursive incremental diffs, automatic gzip compression above a configurable
byte threshold, schema-version enforcement, and canonical SHA-256 hashing.
"""

from __future__ import annotations

import base64
import dataclasses
import gzip
import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import msgpack

SCHEMA_VERSION = 1
SUPPORTED_SCHEMA_VERSIONS: frozenset[int] = frozenset({1})
DEFAULT_COMPRESSION_THRESHOLD_BYTES = 1_048_576  # 1 MiB
_MAGIC = b"PVS1"
_FLAG_MSGPACK = 0b0000_0001
_FLAG_GZIP = 0b0000_0010
_TYPE_MARKER = "__pvs_type__"
_DELETED_MARKER = {"__pvs_diff__": "deleted"}


class SerializationError(Exception):
    """Raised when checkpoint state cannot be encoded, decoded, or hash-verified."""


class UnsupportedSchemaVersionError(SerializationError):
    """Raised when a checkpoint envelope specifies an incompatible schema version."""


def _encode_value(value: Any) -> Any:
    """Convert rich Python objects into canonical JSON/MessagePack-safe structures."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, bytes):
        return {_TYPE_MARKER: "bytes", "v": base64.b64encode(value).decode("ascii")}
    if isinstance(value, bytearray):
        return {_TYPE_MARKER: "bytes", "v": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, datetime):
        return {_TYPE_MARKER: "datetime", "v": value.isoformat()}
    if isinstance(value, date):
        return {_TYPE_MARKER: "date", "v": value.isoformat()}
    if isinstance(value, Decimal):
        return {_TYPE_MARKER: "decimal", "v": str(value)}
    if isinstance(value, UUID):
        return {_TYPE_MARKER: "uuid", "v": str(value)}
    if isinstance(value, Path):
        return {_TYPE_MARKER: "path", "v": str(value)}
    if isinstance(value, tuple):
        return {_TYPE_MARKER: "tuple", "v": [_encode_value(item) for item in value]}
    if isinstance(value, set):
        encoded_items = [_encode_value(item) for item in value]
        encoded_items.sort(key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
        return {_TYPE_MARKER: "set", "v": encoded_items}
    if isinstance(value, frozenset):
        encoded_items = [_encode_value(item) for item in value]
        encoded_items.sort(key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
        return {_TYPE_MARKER: "frozenset", "v": encoded_items}
    if isinstance(value, list):
        return [_encode_value(item) for item in value]
    if isinstance(value, Mapping):
        if _TYPE_MARKER in value:
            return {
                _TYPE_MARKER: "escaped_dict",
                "v": {str(k): _encode_value(v) for k, v in value.items()},
            }
        return {str(k): _encode_value(v) for k, v in value.items()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            str(f.name): _encode_value(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _encode_value(model_dump())
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return _encode_value(to_dict())
    raw_dict = getattr(value, "__dict__", None)
    if isinstance(raw_dict, dict):
        return {str(k): _encode_value(v) for k, v in raw_dict.items() if not str(k).startswith("_")}
    raise SerializationError(f"Unsupported object type in checkpoint state: {type(value).__name__}")


def _decode_value(value: Any) -> Any:
    """Restore tagged domain objects produced by :func:`_encode_value`."""
    if isinstance(value, list):
        return [_decode_value(item) for item in value]
    if isinstance(value, dict):
        marker = value.get(_TYPE_MARKER)
        if marker is not None and "v" in value:
            inner = value["v"]
            match marker:
                case "bytes":
                    return base64.b64decode(inner.encode("ascii"))
                case "datetime":
                    return datetime.fromisoformat(inner)
                case "date":
                    return date.fromisoformat(inner)
                case "decimal":
                    return Decimal(inner)
                case "uuid":
                    return UUID(inner)
                case "path":
                    return Path(inner)
                case "tuple":
                    return tuple(_decode_value(item) for item in inner)
                case "set":
                    return {_decode_value(item) for item in inner}
                case "frozenset":
                    return frozenset(_decode_value(item) for item in inner)
                case "escaped_dict":
                    return {str(k): _decode_value(v) for k, v in inner.items()}
                case _:
                    raise SerializationError(f"Unknown serialization type marker: {marker!r}")
        return {str(k): _decode_value(v) for k, v in value.items()}
    return value


def _canonical_hash_encoded(encoded_state: Mapping[str, Any]) -> str:
    canonical = json.dumps(encoded_state, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_state_hash(state: Mapping[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest for ``state``."""
    encoded = _encode_value(dict(state))
    return _canonical_hash_encoded(encoded)


def compute_state_diff(
    base_state: Mapping[str, Any],
    current_state: Mapping[str, Any],
) -> dict[str, Any]:
    """Compute a recursive diff dict capturing keys added, changed, or removed."""
    base_enc = _encode_value(dict(base_state))
    curr_enc = _encode_value(dict(current_state))
    return _diff_encoded(base_enc, curr_enc)


def _diff_encoded(base: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    diff: dict[str, Any] = {}
    for key in base:
        if key not in current:
            diff[key] = dict(_DELETED_MARKER)
    for key, curr_val in current.items():
        if key not in base:
            diff[key] = curr_val
        else:
            base_val = base[key]
            if base_val == curr_val:
                continue
            if (
                isinstance(base_val, dict)
                and isinstance(curr_val, dict)
                and _TYPE_MARKER not in base_val
                and _TYPE_MARKER not in curr_val
            ):
                nested = _diff_encoded(base_val, curr_val)
                if nested:
                    diff[key] = nested
            else:
                diff[key] = curr_val
    return diff


def apply_state_diff(
    base_state: Mapping[str, Any],
    diff: Mapping[str, Any],
) -> dict[str, Any]:
    """Reconstruct a full decoded state dictionary by patching ``base_state`` with ``diff``."""
    base_enc = _encode_value(dict(base_state))
    merged = _apply_encoded_diff(base_enc, dict(diff))
    decoded = _decode_value(merged)
    if not isinstance(decoded, dict):
        raise SerializationError("Reconstructed checkpoint state must be a dict")
    return decoded


def _apply_encoded_diff(base: dict[str, Any], diff: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, patch_val in diff.items():
        if patch_val == _DELETED_MARKER:
            merged.pop(key, None)
        elif (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(patch_val, dict)
            and _TYPE_MARKER not in merged[key]
            and _TYPE_MARKER not in patch_val
        ):
            merged[key] = _apply_encoded_diff(merged[key], patch_val)
        else:
            merged[key] = patch_val
    return merged


class StateSerializer:
    """Encodes and decodes agent checkpoint state with versioning, hashing, and gzip."""

    def __init__(
        self,
        *,
        fmt: Literal["messagepack", "json"] = "messagepack",
        compression: Literal["auto", "always", "never"] = "auto",
        compression_threshold_bytes: int = DEFAULT_COMPRESSION_THRESHOLD_BYTES,
    ) -> None:
        if fmt not in {"messagepack", "json"}:
            raise ValueError(f"Unsupported serialization format: {fmt!r}")
        if compression not in {"auto", "always", "never"}:
            raise ValueError(f"Unsupported compression mode: {compression!r}")
        if compression_threshold_bytes < 0:
            raise ValueError("compression_threshold_bytes must be >= 0")

        self.fmt: Literal["messagepack", "json"] = fmt
        self.compression: Literal["auto", "always", "never"] = compression
        self.compression_threshold_bytes = compression_threshold_bytes

    def serialize(
        self,
        state: Mapping[str, Any],
        *,
        base_state: Mapping[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """Serialize ``state`` into framed bytes and return ``(payload, state_hash)``.

        When ``base_state`` is provided, only changed/removed keys are written to the envelope
        payload while ``state_hash`` still commits to the complete reconstructed state.
        """
        if not isinstance(state, Mapping):
            raise SerializationError(
                f"Checkpoint state must be a mapping, got {type(state).__name__}"
            )

        encoded_full = _encode_value(dict(state))
        state_hash = _canonical_hash_encoded(encoded_full)
        incremental = base_state is not None
        if base_state is not None:
            encoded_base = _encode_value(dict(base_state))
            body: dict[str, Any] = _diff_encoded(encoded_base, encoded_full)
        else:
            body = encoded_full

        envelope = {
            "v": SCHEMA_VERSION,
            "inc": incremental,
            "hash": state_hash,
            "data": body,
        }

        flags = 0
        try:
            if self.fmt == "messagepack":
                raw = msgpack.packb(envelope, use_bin_type=True)
                flags |= _FLAG_MSGPACK
            else:
                raw = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode(
                    "utf-8"
                )
        except Exception as exc:
            raise SerializationError(
                f"Failed to encode checkpoint using {self.fmt}: {exc}"
            ) from exc

        should_compress = self.compression == "always" or (
            self.compression == "auto" and len(raw) > self.compression_threshold_bytes
        )
        if should_compress:
            raw = gzip.compress(raw, compresslevel=6)
            flags |= _FLAG_GZIP

        return _MAGIC + bytes([flags]) + raw, state_hash

    def deserialize(
        self,
        payload: bytes,
        *,
        expected_hash: str | None = None,
        base_state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Decode and hash-verify framed bytes emitted by :meth:`serialize`."""
        if not isinstance(payload, (bytes, bytearray)) or len(payload) < 6:
            raise SerializationError("Checkpoint payload is empty or truncated")
        if bytes(payload[:4]) != _MAGIC:
            raise SerializationError("Invalid checkpoint magic header (corrupted or foreign data)")

        flags = payload[4]
        raw = bytes(payload[5:])
        if flags & _FLAG_GZIP:
            try:
                raw = gzip.decompress(raw)
            except Exception as exc:
                raise SerializationError(f"Failed to decompress checkpoint payload: {exc}") from exc

        try:
            if flags & _FLAG_MSGPACK:
                envelope = msgpack.unpackb(raw, raw=False)
            else:
                envelope = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise SerializationError(f"Failed to decode checkpoint payload: {exc}") from exc

        if not isinstance(envelope, dict) or not {"v", "hash", "data"}.issubset(envelope.keys()):
            raise SerializationError("Checkpoint envelope missing required metadata fields")

        version = envelope["v"]
        if version not in SUPPORTED_SCHEMA_VERSIONS:
            raise UnsupportedSchemaVersionError(
                f"Unsupported checkpoint schema version {version!r}; "
                f"supported versions: {sorted(SUPPORTED_SCHEMA_VERSIONS)}"
            )

        data = envelope["data"]
        if not isinstance(data, dict):
            raise SerializationError("Checkpoint envelope data section must be a mapping")

        if envelope.get("inc"):
            if base_state is None:
                raise SerializationError(
                    "Incremental checkpoint requires 'base_state' for reconstruction"
                )
            encoded_full = _apply_encoded_diff(_encode_value(dict(base_state)), data)
        else:
            encoded_full = data

        computed_hash = _canonical_hash_encoded(encoded_full)
        embedded_hash = str(envelope["hash"])
        if computed_hash != embedded_hash:
            raise SerializationError(
                f"Checkpoint integrity mismatch: embedded={embedded_hash[:12]} "
                f"computed={computed_hash[:12]}"
            )
        if expected_hash is not None and computed_hash != expected_hash:
            raise SerializationError(
                f"Checkpoint metadata hash mismatch: expected={expected_hash[:12]} "
                f"computed={computed_hash[:12]}"
            )

        decoded = _decode_value(encoded_full)
        if not isinstance(decoded, dict):
            raise SerializationError("Decoded checkpoint state must be a dict")
        return decoded


__all__ = [
    "DEFAULT_COMPRESSION_THRESHOLD_BYTES",
    "SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "SerializationError",
    "StateSerializer",
    "UnsupportedSchemaVersionError",
    "apply_state_diff",
    "compute_state_diff",
    "compute_state_hash",
]
