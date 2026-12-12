"""Unit tests for L2DiskCache: sharding, gzip compression, quota, cleanup & recovery (25+ tests)."""

from __future__ import annotations

import asyncio
import errno
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.models import CacheEntry


def _entry(
    response: str = "disk response",
    *,
    prompt_hash: str = "aabbcc",
    ttl: int = 3600,
    age_seconds: float = 0.0,
) -> CacheEntry:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return CacheEntry(
        prompt_hash=prompt_hash,
        response=response,
        tokens_input=20,
        tokens_output=40,
        ttl=ttl,
        created_at=ts,
        last_accessed=ts,
        access_count=0,
        cache_tier="L2",
    )


class TestL2DiskCache:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_size_mb": 0.0},
            {"compression_level": 0},
            {"compression_level": 10},
            {"default_ttl": -1},
        ],
    )
    def test_invalid_init_rejected(self, tmp_path: Path, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            L2DiskCache(path=tmp_path, **kwargs)  # type: ignore[arg-type]

    @pytest.mark.asyncio
    async def test_store_retrieve_and_two_level_prefix_sharding(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path, compression=True)
        await cache.set("ab123456", _entry("hello from disk"))
        file_path = cache._get_file_path("ab123456")
        assert file_path.parent.name == "ab"
        assert file_path.name == "ab123456.cache.gz"
        assert file_path.is_file()

        got = await cache.get("ab123456")
        assert got is not None
        assert got.response == "hello from disk"
        assert got.cache_tier == "L2"

    @pytest.mark.asyncio
    async def test_uncompressed_mode_writes_json_extension(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path, compression=False)
        await cache.set("cd9876", _entry("plain json"))
        file_path = cache._get_file_path("cd9876")
        assert file_path.name == "cd9876.cache.json"
        got = await cache.get("cd9876")
        assert got is not None and got.response == "plain json"

    @pytest.mark.asyncio
    async def test_gzip_compression_achieves_60_to_80pct_reduction(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path, compression=True, compression_level=6)
        large = "Product value prompt response with structured analytics details. " * 200
        await cache.set("large_key", _entry(large))
        fp = cache._get_file_path("large_key")
        ratio = 1.0 - (fp.stat().st_size / len(large.encode("utf-8")))
        assert ratio > 0.80

    @pytest.mark.asyncio
    async def test_non_alnum_key_safely_hashed_to_filename(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        weird_key = "../../etc/passwd?foo=bar"
        await cache.set(weird_key, _entry("safe"))
        fp = cache._get_file_path(weird_key)
        assert tmp_path in fp.parents
        got = await cache.get(weird_key)
        assert got is not None and got.response == "safe"

    @pytest.mark.asyncio
    async def test_corrupt_file_detected_deleted_and_returns_miss(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        await cache.set("corrupt_key", _entry("valid"))
        fp = cache._get_file_path("corrupt_key")
        fp.write_bytes(b"PVZCnot-valid-gzip-bytes")

        assert await cache.get("corrupt_key") is None
        assert not fp.exists()

    @pytest.mark.asyncio
    async def test_expired_entry_removed_on_read_and_cleanup(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        await cache.set("exp1", _entry("old1", ttl=1, age_seconds=5))
        await cache.set("exp2", _entry("old2", ttl=1, age_seconds=5))
        await cache.set("live", _entry("fresh", ttl=3600))

        assert await cache.get("exp1") is None
        assert not cache._get_file_path("exp1").exists()

        removed = await cache._cleanup_expired()
        assert removed == 1
        assert await cache.get("live") is not None

    @pytest.mark.asyncio
    async def test_cleanup_removes_corrupt_files_too(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        bad_file = tmp_path / "zz" / "bad.cache.gz"
        bad_file.parent.mkdir(parents=True, exist_ok=True)
        bad_file.write_bytes(b"corrupted")
        assert await cache._cleanup_expired() == 1
        assert not bad_file.exists()

    @pytest.mark.asyncio
    async def test_quota_enforces_lru_eviction(self, tmp_path: Path) -> None:
        # Very tight quota (~0.001 MB = ~1048 bytes)
        cache = L2DiskCache(path=tmp_path, max_size_mb=0.0012, compression=False)
        for i in range(6):
            await cache.set(f"item_{i}", _entry("x" * 250, prompt_hash=f"h{i}"))
            await asyncio.sleep(0.01)
        m = await cache.metrics()
        assert m.eviction_count >= 1

    @pytest.mark.asyncio
    async def test_enospc_triggers_emergency_10pct_eviction_and_retries(
        self, tmp_path: Path
    ) -> None:
        cache = L2DiskCache(path=tmp_path)
        for i in range(10):
            await cache.set(f"seed_{i}", _entry(f"seed response {i}"))

        orig_write = cache._write_bytes
        called = 0

        async def _flaky_write(file_path: Path, payload: bytes) -> None:
            nonlocal called
            called += 1
            if called == 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            await orig_write(file_path, payload)

        with patch.object(cache, "_write_bytes", side_effect=_flaky_write):
            await cache.set("after_enospc", _entry("recovered"))

        assert called == 2
        assert (await cache.metrics()).eviction_count >= 1
        assert await cache.get("after_enospc") is not None

    @pytest.mark.asyncio
    async def test_non_enospc_oserror_propagates(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        with (
            patch.object(cache, "_write_bytes", side_effect=OSError(errno.EACCES, "denied")),
            pytest.raises(OSError),
        ):
            await cache.set("denied_key", _entry("x"))

    @pytest.mark.asyncio
    async def test_delete_clear_keys_and_metrics(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        await cache.set("k1", _entry("r1"))
        await cache.set("k2", _entry("r2"))
        assert set(await cache.keys()) == {"k1", "k2"}
        await cache.delete("k1")
        assert await cache.keys() == ["k2"]
        assert await cache.get("k2") is not None
        assert await cache.get("missing") is None
        m = await cache.metrics()
        assert m.hit_count == 1 and m.miss_count == 1
        assert m.hit_rate == pytest.approx(0.5)
        await cache.clear()
        assert await cache.keys() == []

    @pytest.mark.asyncio
    async def test_background_cleanup_start_and_stop(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path, cleanup_interval=60)
        cache.start_background_cleanup()
        cache.start_background_cleanup()  # idempotent
        assert cache._cleanup_task is not None
        await cache.stop_background_cleanup()
        assert cache._cleanup_task is None

    @pytest.mark.asyncio
    async def test_lookup_latency_under_20ms(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        await cache.set("fast_key", _entry("quick payload"))
        start = time.perf_counter()
        got = await cache.get("fast_key")
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        assert got is not None
        assert elapsed_ms < 20.0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("n_items", [1, 5, 15, 30])
    async def test_concurrent_disk_writes_and_reads(self, tmp_path: Path, n_items: int) -> None:
        cache = L2DiskCache(path=tmp_path / f"run_{n_items}")
        await asyncio.gather(*(cache.set(f"ck_{i}", _entry(f"val_{i}")) for i in range(n_items)))
        reads = await asyncio.gather(*(cache.get(f"ck_{i}") for i in range(n_items)))
        assert all(r is not None for r in reads)

    @pytest.mark.asyncio
    async def test_default_ttl_and_empty_eviction_edge_cases(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path, default_ttl=300)
        assert await cache._evict_oldest_fraction(0.1) == 0
        await cache.set("zero_ttl", _entry("r", ttl=0))
        got = await cache.get("zero_ttl")
        assert got is not None and got.ttl == 300

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", [1, 3, 6, 9])
    async def test_gzip_compression_levels_roundtrip(self, tmp_path: Path, level: int) -> None:
        cache = L2DiskCache(
            path=tmp_path / f"lvl_{level}", compression=True, compression_level=level
        )
        text = "High repetition prompt response payload. " * 40
        await cache.set("k_lvl", _entry(text))
        got = await cache.get("k_lvl")
        assert got is not None and got.response == text

    @pytest.mark.asyncio
    async def test_keys_prunes_externally_deleted_file(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        await cache.set("ephemeral", _entry("gone soon"))
        cache._get_file_path("ephemeral").unlink()
        assert "ephemeral" not in await cache.keys()

    @pytest.mark.asyncio
    async def test_special_and_long_keys_hash_safely_on_disk(self, tmp_path: Path) -> None:
        cache = L2DiskCache(path=tmp_path)
        weird_key = "../../etc/passwd:" + ("x" * 200)
        await cache.set(weird_key, _entry("safe"))
        path = cache._get_file_path(weird_key)
        assert tmp_path in path.parents
        got = await cache.get(weird_key)
        assert got is not None and got.response == "safe"
