"""Unit tests for CheckpointManager, scheduling strategies, and cleanup policies (W4-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.harness.checkpoint_manager import (
    CheckpointCorruptedError,
    CheckpointError,
    CheckpointManager,
    CheckpointMetadata,
    CheckpointNotFoundError,
    CompositeCleanupPolicy,
    EventBasedStrategy,
    HybridStrategy,
    KeepRecentPolicy,
    StepBasedStrategy,
    StorageQuotaPolicy,
    TimeBasedStrategy,
    TTLPolicy,
)
from product_value_system.harness.serialization import StateSerializer
from product_value_system.harness.storage.base import BaseStorage, StorageKeyNotFoundError
from product_value_system.harness.storage.memory_storage import InMemoryStorage

pytestmark = pytest.mark.unit


class _FlakySaveStorage(InMemoryStorage):
    def __init__(self, fail_times: int = 1, permanent: bool = False) -> None:
        super().__init__()
        self.fail_times = fail_times
        self.permanent = permanent
        self.attempts = 0
        self.deleted_keys: list[str] = []

    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            if self.permanent:
                raise PermissionError("permission denied")
            raise OSError("transient disk busy")
        await super().save(key, data, metadata)

    async def delete(self, key: str) -> bool:
        self.deleted_keys.append(key)
        return await super().delete(key)


class _BrokenLoadStorage(BaseStorage):
    storage_type = "broken"

    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        return None

    async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
        raise RuntimeError("io crash")

    async def list(self, prefix: str | None = None) -> list[str]:
        return []

    async def delete(self, key: str) -> bool:
        return False

    async def health_check(self) -> bool:
        return False


class _RecordingTelemetry:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.items: list[tuple[str, float, dict[str, Any]]] = []

    def record_metric(self, name: str, value: float, labels: dict[str, Any]) -> None:
        if self.fail:
            raise RuntimeError("sink down")
        self.items.append((name, value, labels))


async def test_checkpoint_save_and_load_roundtrip() -> None:
    storage = InMemoryStorage()
    manager = CheckpointManager(storage=storage, strategy=TimeBasedStrategy(300))
    state = {"step": 5, "context": ["msg1", "msg2"], "agent_state": {"thinking": True}}
    cp_id = await manager.save_checkpoint(state, {"agent_type": "discovery", "step_number": 5})
    assert await manager.load_checkpoint(cp_id) == state


async def test_checkpoint_load_with_metadata_fields() -> None:
    manager = CheckpointManager(storage=InMemoryStorage())
    cp_id = await manager.save_checkpoint(
        {"x": 1},
        {"agent_type": "planning", "step_number": 4, "success": False, "run_id": "r-9"},
    )
    state, meta = await manager.load_checkpoint_with_metadata(cp_id)
    assert state == {"x": 1}
    assert meta.agent_type == "planning"
    assert meta.step_number == 4
    assert meta.success is False
    assert meta.version == 1
    assert meta.size_bytes > 0
    assert len(meta.state_hash) == 64
    assert meta.extra == {"run_id": "r-9"}


async def test_checkpoint_increments_version_numbers() -> None:
    manager = CheckpointManager(storage=InMemoryStorage())
    ids = [await manager.save_checkpoint({"i": i}, {"step_number": i}) for i in range(4)]
    versions = [(await manager.load_checkpoint_with_metadata(i))[1].version for i in ids]
    assert versions == [1, 2, 3, 4]


async def test_checkpoint_custom_id_and_json_serializer() -> None:
    ser = StateSerializer(fmt="json", compression="always")
    manager = CheckpointManager(storage=InMemoryStorage(), serializer=ser)
    cp_id = await manager.save_checkpoint({"k": "v"}, checkpoint_id="custom_cp_01")
    assert cp_id == "custom_cp_01"
    assert await manager.load_checkpoint("custom_cp_01") == {"k": "v"}


async def test_checkpoint_not_found_error() -> None:
    manager = CheckpointManager(storage=InMemoryStorage())
    with pytest.raises(CheckpointNotFoundError):
        await manager.load_checkpoint("missing_cp")


async def test_checkpoint_corruption_detection_raw_bytes() -> None:
    storage = InMemoryStorage()
    telemetry = _RecordingTelemetry()
    manager = CheckpointManager(storage=storage, telemetry_client=telemetry)
    cp_id = await manager.save_checkpoint({"data": "test"}, {})
    storage._data[cp_id] = b"corrupted_data"
    with pytest.raises(CheckpointCorruptedError):
        await manager.load_checkpoint(cp_id)
    assert any(name == "harness.checkpoint.corrupted" for name, _, _ in telemetry.items)


async def test_checkpoint_corruption_detection_metadata_hash_tamper() -> None:
    storage = InMemoryStorage()
    manager = CheckpointManager(storage=storage)
    cp_id = await manager.save_checkpoint({"data": "intact"}, {})
    storage._metadata[cp_id]["state_hash"] = "f" * 64
    with pytest.raises(CheckpointCorruptedError):
        await manager.load_checkpoint(cp_id)


async def test_checkpoint_corruption_on_non_mapping_metadata() -> None:
    storage = InMemoryStorage()
    manager = CheckpointManager(storage=storage)
    cp_id = await manager.save_checkpoint({"data": "intact"}, {})
    storage._metadata[cp_id] = "bad-meta"  # type: ignore[assignment]
    with pytest.raises(CheckpointCorruptedError, match="malformed metadata"):
        await manager.load_checkpoint(cp_id)


async def test_checkpoint_load_wraps_unexpected_storage_error() -> None:
    manager = CheckpointManager(storage=_BrokenLoadStorage())
    with pytest.raises(CheckpointError, match="io crash"):
        await manager.load_checkpoint("any")


async def test_checkpoint_rejects_oversized_payload() -> None:
    manager = CheckpointManager(storage=InMemoryStorage(), max_checkpoint_bytes=32)
    with pytest.raises(CheckpointError, match="max_checkpoint_bytes"):
        await manager.save_checkpoint({"blob": "x" * 200})


async def test_checkpoint_rejects_unserializable_state() -> None:
    manager = CheckpointManager(storage=InMemoryStorage())
    with pytest.raises(CheckpointError, match="Failed to serialize"):
        await manager.save_checkpoint({"bad": object()})


async def test_checkpoint_retries_transient_save_failure() -> None:
    storage = _FlakySaveStorage(fail_times=2)
    manager = CheckpointManager(storage=storage, max_retries=3, retry_base_delay_seconds=0.001)
    cp_id = await manager.save_checkpoint({"ok": True})
    assert storage.attempts == 3
    assert await manager.load_checkpoint(cp_id) == {"ok": True}


async def test_checkpoint_save_failure_rolls_back_and_emits_telemetry() -> None:
    storage = _FlakySaveStorage(fail_times=5, permanent=True)
    telemetry = _RecordingTelemetry()
    manager = CheckpointManager(
        storage=storage, max_retries=3, retry_base_delay_seconds=0.001, telemetry_client=telemetry
    )
    with pytest.raises(CheckpointError, match="Failed to persist"):
        await manager.save_checkpoint({"ok": False}, checkpoint_id="cp_fail")
    assert storage.attempts == 1
    assert "cp_fail" in storage.deleted_keys
    assert any(name == "harness.checkpoint.save_error" for name, _, _ in telemetry.items)


async def test_checkpoint_ignores_telemetry_sink_exception() -> None:
    manager = CheckpointManager(
        storage=InMemoryStorage(), telemetry_client=_RecordingTelemetry(fail=True)
    )
    cp_id = await manager.save_checkpoint({"a": 1})
    assert await manager.load_checkpoint(cp_id) == {"a": 1}


async def test_checkpoint_list_filters_by_agent_since_and_status() -> None:
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    manager = CheckpointManager(storage=InMemoryStorage())
    await manager.save_checkpoint(
        {"s": 1}, {"agent_type": "discovery", "step_number": 1, "timestamp": t0, "success": True}
    )
    await manager.save_checkpoint(
        {"s": 2},
        {
            "agent_type": "discovery",
            "step_number": 2,
            "timestamp": t0 + timedelta(hours=2),
            "success": False,
        },
    )
    await manager.save_checkpoint(
        {"s": 3},
        {
            "agent_type": "planning",
            "step_number": 3,
            "timestamp": t0 + timedelta(hours=3),
            "success": True,
        },
    )

    assert len(await manager.list_checkpoints(agent_type="discovery")) == 2
    assert len(await manager.list_checkpoints(since=t0 + timedelta(hours=1))) == 2
    assert (
        len(await manager.list_checkpoints(since=(t0 + timedelta(hours=1)).replace(tzinfo=None)))
        == 2
    )
    assert len(await manager.list_checkpoints(status=False)) == 1
    ordered = await manager.list_checkpoints()
    assert [c.step_number for c in ordered] == [3, 2, 1]


async def test_checkpoint_delete_existing_and_missing() -> None:
    manager = CheckpointManager(storage=InMemoryStorage())
    cp_id = await manager.save_checkpoint({"s": 1})
    assert await manager.delete_checkpoint(cp_id) is True
    assert await manager.delete_checkpoint(cp_id) is False


async def test_checkpoint_cleanup_keeps_recent() -> None:
    base_ts = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    manager = CheckpointManager(
        storage=InMemoryStorage(),
        strategy=StepBasedStrategy(5),
        cleanup_policy=KeepRecentPolicy(keep=3),
    )
    for i in range(10):
        await manager.save_checkpoint(
            {"step": i},
            {"step_number": i, "timestamp": base_ts + timedelta(seconds=i)},
        )
    assert await manager.cleanup() == 7
    remaining = await manager.list_checkpoints()
    assert len(remaining) == 3
    assert all(cp.step_number >= 7 for cp in remaining)


async def test_checkpoint_cleanup_ttl_policy() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    manager = CheckpointManager(storage=InMemoryStorage(), cleanup_policy=TTLPolicy(ttl_days=7))
    await manager.save_checkpoint({"old": True}, {"timestamp": now - timedelta(days=10)})
    await manager.save_checkpoint({"fresh": True}, {"timestamp": now - timedelta(days=2)})
    assert await manager.cleanup(now=now) == 1
    assert len(await manager.list_checkpoints()) == 1


async def test_checkpoint_cleanup_ttl_seconds() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    policy = TTLPolicy(ttl_seconds=60)
    manager = CheckpointManager(storage=InMemoryStorage(), cleanup_policy=policy)
    await manager.save_checkpoint({"old": True}, {"timestamp": now - timedelta(seconds=90)})
    await manager.save_checkpoint({"new": True}, {"timestamp": now - timedelta(seconds=10)})
    assert await manager.cleanup(now=now) == 1


async def test_checkpoint_cleanup_storage_quota_policy() -> None:
    storage = InMemoryStorage()
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    manager = CheckpointManager(storage=storage, serializer=StateSerializer(compression="never"))
    ids = []
    for i in range(4):
        ids.append(
            await manager.save_checkpoint(
                {"idx": i, "pad": f"{i}" * 120},
                {"step_number": i, "timestamp": now + timedelta(seconds=i)},
            )
        )
    one_size = (await manager.load_checkpoint_with_metadata(ids[-1]))[1].size_bytes
    manager.cleanup_policy = StorageQuotaPolicy(max_bytes=one_size * 2 + 5)
    assert await manager.cleanup() == 2
    assert [c.step_number for c in await manager.list_checkpoints()] == [3, 2]


async def test_checkpoint_cleanup_composite_policy() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    policy = CompositeCleanupPolicy([KeepRecentPolicy(keep=3), TTLPolicy(ttl_days=1)])
    manager = CheckpointManager(storage=InMemoryStorage(), cleanup_policy=policy)
    await manager.save_checkpoint({"i": 0}, {"timestamp": now - timedelta(days=3)})
    await manager.save_checkpoint({"i": 1}, {"timestamp": now - timedelta(days=2)})
    await manager.save_checkpoint({"i": 2}, {"timestamp": now - timedelta(hours=1)})
    assert await manager.cleanup(now=now) == 2


async def test_checkpoint_incremental_save_load_and_base_protection() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    manager = CheckpointManager(
        storage=InMemoryStorage(),
        cleanup_policy=KeepRecentPolicy(keep=1),
        enable_incremental=True,
    )
    base_state = {"step": 1, "shared": "payload " * 50, "items": [1]}
    id1 = await manager.save_checkpoint(base_state, {"agent_type": "a", "timestamp": now})
    id2 = await manager.save_checkpoint(
        {**base_state, "step": 2, "items": [1, 2]},
        {"agent_type": "a", "timestamp": now + timedelta(seconds=1)},
    )
    id3 = await manager.save_checkpoint(
        {**base_state, "step": 3, "items": [1, 2, 3]},
        {"agent_type": "a", "timestamp": now + timedelta(seconds=2)},
    )
    assert (await manager.load_checkpoint_with_metadata(id2))[1].incremental is True
    assert await manager.load_checkpoint(id3) == {**base_state, "step": 3, "items": [1, 2, 3]}
    # Cleanup keeps id3 and protects its anchor base id1; deletes only id2.
    assert await manager.cleanup() == 1
    remaining_ids = {c.checkpoint_id for c in await manager.list_checkpoints()}
    assert remaining_ids == {id1, id3}
    assert await manager.load_checkpoint(id3) == {**base_state, "step": 3, "items": [1, 2, 3]}


async def test_checkpoint_incremental_corrupted_references() -> None:
    storage = InMemoryStorage()
    manager = CheckpointManager(storage=storage, enable_incremental=True)
    id1 = await manager.save_checkpoint({"a": 1}, {"agent_type": "a"})
    id2 = await manager.save_checkpoint({"a": 2}, {"agent_type": "a"})
    await manager.delete_checkpoint(id1)
    with pytest.raises(CheckpointCorruptedError, match="missing"):
        await manager.load_checkpoint(id2)

    storage._metadata[id2]["base_checkpoint_id"] = id2
    with pytest.raises(CheckpointCorruptedError, match="references itself"):
        await manager.load_checkpoint(id2)

    storage._metadata[id2]["base_checkpoint_id"] = None
    with pytest.raises(CheckpointCorruptedError, match="lacks base_checkpoint_id"):
        await manager.load_checkpoint(id2)


def test_time_based_strategy() -> None:
    strat = TimeBasedStrategy(interval_seconds=10)
    assert strat.should_checkpoint(elapsed=9.9, step=1) is False
    assert strat.should_checkpoint(elapsed=10.0, step=1) is True
    with pytest.raises(ValueError):
        TimeBasedStrategy(0)


def test_step_based_strategy() -> None:
    strat = StepBasedStrategy(step_interval=5)
    assert strat.should_checkpoint(elapsed=0, step=0) is False
    assert strat.should_checkpoint(elapsed=0, step=4) is False
    assert strat.should_checkpoint(elapsed=0, step=5) is True
    with pytest.raises(ValueError):
        StepBasedStrategy(0)


def test_event_based_strategy() -> None:
    strat = EventBasedStrategy(["tool_call_complete"])
    assert strat.should_checkpoint(0, 1, None) is False
    assert strat.should_checkpoint(0, 1, "TOOL_CALL_COMPLETE") is True


def test_hybrid_strategy_and_manager_delegation() -> None:
    strat = HybridStrategy(time_interval=300, step_interval=10, events=["phase_transition"])
    mgr = CheckpointManager(storage=InMemoryStorage(), strategy=strat)
    assert mgr.should_checkpoint(elapsed_time=50, step_number=5) is False
    assert mgr.should_checkpoint(elapsed_time=50, step_number=10) is True
    assert mgr.should_checkpoint(elapsed_time=301, step_number=1) is True
    assert mgr.should_checkpoint(elapsed_time=1, step_number=1, event="phase_transition") is True


@pytest.mark.parametrize(
    "factory",
    [
        lambda: KeepRecentPolicy(-1),
        lambda: TTLPolicy(0),
        lambda: TTLPolicy(ttl_seconds=0),
        lambda: StorageQuotaPolicy(-1),
        lambda: StorageQuotaPolicy(max_bytes=-1),
    ],
)
def test_cleanup_policies_reject_invalid_args(factory: Any) -> None:
    with pytest.raises(ValueError):
        factory()


def test_checkpoint_metadata_naive_and_missing_timestamp() -> None:
    m1 = CheckpointMetadata.from_dict("id1", {"timestamp": "2026-12-10T10:00:00"})
    assert m1.timestamp.tzinfo is UTC
    m2 = CheckpointMetadata.from_dict("id2", {})
    assert m2.checkpoint_id == "id2"


async def test_checkpoint_health_check_and_vanishing_key_during_list() -> None:
    class VanishingStorage(InMemoryStorage):
        async def list(self, prefix: str | None = None) -> list[str]:
            return ["gone"]

        async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
            raise StorageKeyNotFoundError(key)

    mgr = CheckpointManager(storage=VanishingStorage())
    assert await mgr.health_check() is True
    assert await mgr.list_checkpoints() == []
    assert await mgr.cleanup() == 0
