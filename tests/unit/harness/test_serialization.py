"""Unit tests for StateSerializer and incremental state diff helpers (W4-03)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import msgpack  # type: ignore[import-untyped]
import pytest

from product_value_system.harness.serialization import (
    _FLAG_MSGPACK,
    _MAGIC,
    SerializationError,
    StateSerializer,
    UnsupportedSchemaVersionError,
    apply_state_diff,
    compute_state_diff,
    compute_state_hash,
)

pytestmark = pytest.mark.unit


@dataclass
class _SampleDataclass:
    label: str
    score: Decimal


class _ModelDumpObj:
    def model_dump(self) -> dict[str, Any]:
        return {"kind": "pydantic_like", "count": 3}


class _ToDictObj:
    def to_dict(self) -> dict[str, Any]:
        return {"kind": "to_dict_like", "ok": True}


class _PlainObj:
    def __init__(self) -> None:
        self.visible = "yes"
        self._hidden = "no"


@pytest.mark.parametrize("fmt", ["messagepack", "json"])
@pytest.mark.parametrize("compression", ["never", "auto", "always"])
def test_roundtrip_primitives_all_modes(fmt: Any, compression: Any) -> None:
    ser = StateSerializer(fmt=fmt, compression=compression)
    state = {"int": 7, "float": 3.25, "bool": True, "none": None, "str": "olá", "list": [1, 2, 3]}
    blob, digest = ser.serialize(state)
    restored = ser.deserialize(blob, expected_hash=digest)
    assert restored == state


@pytest.mark.parametrize("fmt", ["messagepack", "json"])
def test_roundtrip_rich_python_types(fmt: Any) -> None:
    ser = StateSerializer(fmt=fmt)
    uid = uuid4()
    now = datetime(2026, 12, 10, 14, 30, tzinfo=UTC)
    state = {
        "bytes": b"\x00\x01\xffabc",
        "bytearray": bytearray(b"xyz"),
        "dt": now,
        "date": date(2026, 12, 10),
        "dec": Decimal("12345.6789"),
        "uuid": uid,
        "path": Path("data/checkpoints/cp.db"),
        "tuple": (1, "two", (3, 4)),
        "set": {"alpha", "beta", "gamma"},
        "frozenset": frozenset({10, 20}),
        "escaped": {"__pvs_type__": "user_field", "v": 99},
    }
    blob, digest = ser.serialize(state)
    restored = ser.deserialize(blob, expected_hash=digest)
    assert restored["bytes"] == b"\x00\x01\xffabc"
    assert restored["bytearray"] == b"xyz"
    assert restored["dt"] == now
    assert restored["date"] == date(2026, 12, 10)
    assert restored["dec"] == Decimal("12345.6789")
    assert restored["uuid"] == uid
    assert restored["path"] == Path("data/checkpoints/cp.db")
    assert restored["tuple"] == (1, "two", (3, 4))
    assert restored["set"] == {"alpha", "beta", "gamma"}
    assert restored["frozenset"] == frozenset({10, 20})
    assert restored["escaped"] == {"__pvs_type__": "user_field", "v": 99}


def test_encodes_dataclass_model_dump_to_dict_and_plain_object() -> None:
    ser = StateSerializer(fmt="messagepack")
    state = {
        "dc": _SampleDataclass("roi", Decimal("2.5")),
        "md": _ModelDumpObj(),
        "td": _ToDictObj(),
        "obj": _PlainObj(),
    }
    blob, digest = ser.serialize(state)
    restored = ser.deserialize(blob, expected_hash=digest)
    assert restored == {
        "dc": {"label": "roi", "score": Decimal("2.5")},
        "md": {"kind": "pydantic_like", "count": 3},
        "td": {"kind": "to_dict_like", "ok": True},
        "obj": {"visible": "yes"},
    }


def test_compute_state_hash_is_order_and_format_independent() -> None:
    s1 = {"b": 2, "a": {"y": 1, "x": [3, 4]}, "s": {3, 1, 2}}
    s2 = {"s": {2, 3, 1}, "a": {"x": [3, 4], "y": 1}, "b": 2}
    assert compute_state_hash(s1) == compute_state_hash(s2)
    _, h_mp = StateSerializer(fmt="messagepack").serialize(s1)
    _, h_js = StateSerializer(fmt="json").serialize(s2)
    assert h_mp == h_js


def test_messagepack_more_compact_than_json_for_numeric_payload() -> None:
    state = {"series": list(range(500)), "flags": [True, False] * 100}
    mp_blob, _ = StateSerializer(fmt="messagepack", compression="never").serialize(state)
    js_blob, _ = StateSerializer(fmt="json", compression="never").serialize(state)
    assert len(mp_blob) < len(js_blob)


def test_auto_compression_triggers_above_threshold() -> None:
    state = {"blob": "repeated text segment " * 200}
    ser_auto = StateSerializer(compression="auto", compression_threshold_bytes=256)
    ser_none = StateSerializer(compression="never")
    comp_blob, h1 = ser_auto.serialize(state)
    raw_blob, h2 = ser_none.serialize(state)
    assert h1 == h2
    assert len(comp_blob) < len(raw_blob)
    assert ser_auto.deserialize(comp_blob) == state


def test_incremental_diff_and_reconstruction() -> None:
    base = {"step": 1, "big": "x" * 1000, "nested": {"keep": 1, "change": "old", "drop": True}}
    curr = {"step": 2, "big": "x" * 1000, "nested": {"keep": 1, "change": "new", "add": 42}}
    diff = compute_state_diff(base, curr)
    assert "big" not in diff
    assert apply_state_diff(base, diff) == curr

    ser = StateSerializer(compression="never")
    full_blob, full_hash = ser.serialize(curr)
    inc_blob, inc_hash = ser.serialize(curr, base_state=base)
    assert inc_hash == full_hash
    assert len(inc_blob) < len(full_blob)
    assert ser.deserialize(inc_blob, base_state=base) == curr


def test_incremental_deserialize_without_base_state_raises() -> None:
    ser = StateSerializer()
    inc_blob, _ = ser.serialize({"a": 2}, base_state={"a": 1})
    with pytest.raises(SerializationError, match="base_state"):
        ser.deserialize(inc_blob)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fmt": "pickle"},
        {"compression": "lz4"},
        {"compression_threshold_bytes": -1},
    ],
)
def test_serializer_rejects_invalid_options(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        StateSerializer(**kwargs)


def test_serialize_rejects_non_mapping_and_unserializable_object() -> None:
    ser = StateSerializer()
    with pytest.raises(SerializationError, match="mapping"):
        ser.serialize(["not", "a", "dict"])  # type: ignore[arg-type]
    with pytest.raises(SerializationError, match="Unsupported object type"):
        ser.serialize({"bad": object()})


@pytest.mark.parametrize(
    "bad_blob", [b"", b"short", b"XXXX\x01abc", _MAGIC + b"\x02notgzip", _MAGIC + b"\x00{bad"]
)
def test_deserialize_rejects_corrupted_bytes(bad_blob: bytes) -> None:
    with pytest.raises(SerializationError):
        StateSerializer().deserialize(bad_blob)


def test_deserialize_rejects_unsupported_schema_version() -> None:
    body = msgpack.packb({"v": 99, "inc": False, "hash": "abc", "data": {}}, use_bin_type=True)
    with pytest.raises(UnsupportedSchemaVersionError):
        StateSerializer().deserialize(_MAGIC + bytes([_FLAG_MSGPACK]) + body)


def test_deserialize_rejects_hash_mismatch_and_missing_fields() -> None:
    ser = StateSerializer()
    blob, _ = ser.serialize({"k": "v"})
    with pytest.raises(SerializationError, match="metadata hash mismatch"):
        ser.deserialize(blob, expected_hash="0" * 64)

    tampered = msgpack.packb(
        {"v": 1, "inc": False, "hash": "wrong", "data": {"k": "v"}}, use_bin_type=True
    )
    with pytest.raises(SerializationError, match="integrity mismatch"):
        ser.deserialize(_MAGIC + bytes([_FLAG_MSGPACK]) + tampered)

    incomplete = msgpack.packb({"v": 1}, use_bin_type=True)
    with pytest.raises(SerializationError, match="missing required"):
        ser.deserialize(_MAGIC + bytes([_FLAG_MSGPACK]) + incomplete)


def test_deserialize_rejects_unknown_type_marker() -> None:
    from product_value_system.harness.serialization import _canonical_hash_encoded

    data = {"x": {"__pvs_type__": "mystery", "v": "1"}}
    body = msgpack.packb(
        {"v": 1, "inc": False, "hash": _canonical_hash_encoded(data), "data": data},
        use_bin_type=True,
    )
    with pytest.raises(SerializationError, match="Unknown serialization type marker"):
        StateSerializer().deserialize(_MAGIC + bytes([_FLAG_MSGPACK]) + body)
