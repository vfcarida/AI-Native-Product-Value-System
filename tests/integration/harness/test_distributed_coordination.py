"""Multi-instance coordination integration tests using shared RedisStorage fake (W4-03).

Live Redis server tests are guarded behind ``@pytest.mark.integration_real`` and skipped unless
``REDIS_URL`` is explicitly provisioned in the environment.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest

from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    KeepRecentPolicy,
    StepBasedStrategy,
)
from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.memory_manager import MemoryBudget, MemoryManager
from product_value_system.harness.quality_tracker import QualityTracker
from product_value_system.harness.storage.memory_storage import InMemoryStorage
from product_value_system.harness.storage.redis_storage import RedisStorage
from tests.unit.harness.storage.test_redis_storage import FakeAsyncRedis

pytestmark = pytest.mark.integration


def _deterministic_worker(
    _t: str, step: int, state: dict[str, Any], _c: dict[str, Any]
) -> StepOutcome:
    items = list(state.get("items", [])) + [f"{state.get('worker', 'w')}-{step}"]
    return StepOutcome(
        thought=f"Step {step}: analyze shard output and verify ordering.",
        action=f"process_{step}",
        result=items,
        success=True,
        done=(step >= 6),
        state_patch={"items": items},
    )


async def test_cross_instance_handoff_via_shared_redis_storage() -> None:
    shared_redis = FakeAsyncRedis()
    store_a = RedisStorage(client=shared_redis, key_prefix="cluster:")
    store_b = RedisStorage(client=shared_redis, key_prefix="cluster:")

    mgr_a = CheckpointManager(storage=store_a, strategy=StepBasedStrategy(3))
    mgr_b = CheckpointManager(storage=store_b, strategy=StepBasedStrategy(3))

    node_a = EnhancedAgentLoop(
        agent_type="discovery",
        checkpoint_manager=mgr_a,
        step_executor=_deterministic_worker,
        max_steps=6,
    )
    res_a = await node_a.run("Cluster task", context={"worker": "shard1"})
    step3_id = res_a.checkpoint_ids[0]

    node_b = EnhancedAgentLoop(
        agent_type="discovery",
        checkpoint_manager=mgr_b,
        step_executor=_deterministic_worker,
        max_steps=6,
    )
    res_b = await node_b.resume(step3_id)
    assert res_b.success is True
    assert res_b.total_steps == 3
    assert res_b.output == res_a.output


async def test_namespace_prefix_isolates_tenants_on_shared_redis() -> None:
    shared_redis = FakeAsyncRedis()
    t1 = CheckpointManager(storage=RedisStorage(client=shared_redis, key_prefix="tenant1:"))
    t2 = CheckpointManager(storage=RedisStorage(client=shared_redis, key_prefix="tenant2:"))
    await t1.save_checkpoint({"tenant": 1}, {"agent_type": "a"})
    await t2.save_checkpoint({"tenant": 2}, {"agent_type": "a"})
    assert len(await t1.list_checkpoints()) == 1
    assert len(await t2.list_checkpoints()) == 1


async def test_12_concurrent_harness_instances_have_no_interference_nfr15() -> None:
    shared_redis = FakeAsyncRedis()

    async def run_one(idx: int) -> tuple[int, Any]:
        store = RedisStorage(client=shared_redis, key_prefix="pool:")
        mgr = CheckpointManager(storage=store, strategy=StepBasedStrategy(3))
        loop = EnhancedAgentLoop(
            agent_type=f"agent_{idx:02d}",
            checkpoint_manager=mgr,
            memory_manager=MemoryManager(budget=MemoryBudget(total_max_tokens=1000)),
            quality_tracker=QualityTracker(),
            step_executor=_deterministic_worker,
            max_steps=6,
        )
        res = await loop.run(f"Parallel task {idx}", context={"worker": f"w{idx}"})
        assert res.success is True
        return idx, res.output

    outcomes = await asyncio.gather(*(run_one(i) for i in range(12)))
    for idx, output in outcomes:
        assert output == [f"w{idx}-{s}" for s in range(1, 7)]


async def test_distributed_cleanup_visible_across_nodes() -> None:
    shared_redis = FakeAsyncRedis()
    mgr_a = CheckpointManager(
        storage=RedisStorage(client=shared_redis, key_prefix="clean:"),
        cleanup_policy=KeepRecentPolicy(keep=2),
    )
    mgr_b = CheckpointManager(storage=RedisStorage(client=shared_redis, key_prefix="clean:"))
    for i in range(6):
        await mgr_a.save_checkpoint({"i": i}, {"step_number": i})
    deleted = await mgr_a.cleanup()
    assert deleted == 4
    assert len(await mgr_b.list_checkpoints()) == 2


async def test_from_config_with_redis_backend_and_injected_client(tmp_path: Path) -> None:
    cfg = tmp_path / "redis_harness.yaml"
    cfg.write_text(
        "\n".join(
            [
                "enhanced_harness:",
                "  enabled: true",
                "  checkpoint:",
                "    enabled: true",
                "    storage:",
                "      type: redis",
                "      redis_url: redis://localhost:6379/0",
                "      key_prefix: 'cfg:'",
                "      default_ttl_seconds: 300",
                "    strategy:",
                "      type: step",
                "      step_interval: 2",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    fake = FakeAsyncRedis()
    loop = EnhancedAgentLoop.from_config(cfg, agent_type="dist", redis_client=fake, max_steps=4)
    assert await loop.initialize() is True
    res = await loop.run("Config redis run")
    assert res.checkpoints_created == 2


@pytest.mark.parametrize("transient_faults", [1, 2])
async def test_distributed_resume_recovers_from_transient_redis_timeouts(
    transient_faults: int,
) -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, max_retries=3, retry_base_delay_seconds=0.001)
    mgr = CheckpointManager(storage=store, strategy=StepBasedStrategy(3))
    loop = EnhancedAgentLoop(
        agent_type="resilient",
        checkpoint_manager=mgr,
        step_executor=_deterministic_worker,
        max_steps=6,
    )
    res1 = await loop.run("Transient read test")
    fake.fail_next_get = transient_faults
    res2 = await loop.resume(res1.checkpoint_ids[0])
    assert res2.output == res1.output


async def test_redis_unhealthy_node_fails_initialize_early() -> None:
    fake = FakeAsyncRedis()
    fake.ping_ok = False
    mgr = CheckpointManager(storage=RedisStorage(client=fake))
    loop = EnhancedAgentLoop(checkpoint_manager=mgr)
    with pytest.raises(Exception, match="health check"):
        await loop.initialize()


async def test_backend_swap_sqlite_to_memory_via_constructor() -> None:
    mem_mgr = CheckpointManager(storage=InMemoryStorage(), strategy=StepBasedStrategy(2))
    redis_mgr = CheckpointManager(
        storage=RedisStorage(client=FakeAsyncRedis()), strategy=StepBasedStrategy(2)
    )
    r_mem = await EnhancedAgentLoop(checkpoint_manager=mem_mgr, max_steps=4).run("Swap test")
    r_red = await EnhancedAgentLoop(checkpoint_manager=redis_mgr, max_steps=4).run("Swap test")
    assert r_mem.output == r_red.output
    assert r_mem.checkpoints_created == r_red.checkpoints_created == 2


async def test_redis_ttl_metadata_recorded_for_saved_checkpoints() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, key_prefix="ttl:", default_ttl_seconds=900)
    mgr = CheckpointManager(storage=store)
    cp_id = await mgr.save_checkpoint({"k": "v"})
    assert fake.ttls[f"ttl:data:{cp_id}"] == 900
    assert fake.ttls[f"ttl:meta:{cp_id}"] == 900


@pytest.mark.integration_real
async def test_live_redis_roundtrip_stub() -> None:
    url = os.getenv("REDIS_URL")
    if not url:
        pytest.skip("REDIS_URL not configured; skipping live Redis integration test.")
    pytest.skip("Run with an active Redis instance and optional 'redis>=5.0' installed.")
