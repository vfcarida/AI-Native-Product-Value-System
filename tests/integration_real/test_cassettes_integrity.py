"""VCR cassette integrity, secret sanitization, recording, and helper tests (W2-02)."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from product_value_system.adapters.model_adapter import RateLimitError
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    DEFAULT_HASHES_PATH,
    AsyncTokenBucketRateLimiter,
    CassetteMissError,
    VCRCassetteTransport,
    call_with_rate_limit_retry,
    get_vcr_config,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.integration_real]


def _load_script(name: str) -> Any:
    path = REPO_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(f"pvs_w202_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_cassettes_unchanged_and_sanitized() -> None:
    """Validate all 43 YAML cassettes pass schema, secret hygiene, and SHA-256 hash lock."""
    validator = _load_script("validate_cassettes.py")
    report = validator.validate_cassettes(
        DEFAULT_CASSETTE_DIR,
        check_hashes=True,
        hashes_path=DEFAULT_HASHES_PATH,
        use_ml=False,
    )
    assert report.is_valid, f"Cassette validation errors: {report.errors}"
    assert report.cassette_count == 43


async def test_vcr_transport_records_and_sanitizes_credentials(tmp_path: Path) -> None:
    """Ensure live recording redacts auth headers, query keys, and body secrets before write."""
    synthetic_bearer = "sk-" + "liveDemoToken1234567890abcdefghij"
    synthetic_goog = "AIza" + "SyDummyKeyForUnitTestSanitization12"

    class _FakeUpstream(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"content-type": "application/json", "set-cookie": "session=secret"},
                json={"ok": True, "echo": f"Bearer {synthetic_bearer}"},
                request=request,
            )

    cassette = tmp_path / "recorded.yaml"
    rec_transport = VCRCassetteTransport(
        cassette, record_mode="once", live_transport=_FakeUpstream()
    )
    async with httpx.AsyncClient(transport=rec_transport) as client:
        resp = await client.post(
            f"https://api.example.test/v1/chat?key={synthetic_goog}",
            headers={"Authorization": f"Bearer {synthetic_bearer}", "x-api-key": synthetic_bearer},
            json={"prompt": "hello", "api_key": synthetic_bearer},
        )
        assert resp.status_code == 200

    raw_yaml = cassette.read_text(encoding="utf-8")
    assert synthetic_bearer not in raw_yaml
    assert synthetic_goog not in raw_yaml
    doc = yaml.safe_load(raw_yaml)
    assert doc["version"] == 1
    assert doc["metadata"]["recording_source"] == "live_recording"
    req_hdrs = {k.lower(): v for k, v in doc["interactions"][0]["request"]["headers"].items()}
    assert req_hdrs["authorization"] == ["REDACTED"]
    assert req_hdrs["x-api-key"] == ["REDACTED"]

    # Subsequent strict replay ('none') serves from disk with zero upstream transport
    replay_transport = VCRCassetteTransport(cassette, record_mode="none")
    async with httpx.AsyncClient(transport=replay_transport) as client:
        replay = await client.post("https://api.example.test/v1/chat?key=anything", json={})
        assert replay.status_code == 200
        assert json.loads(replay.text)["ok"] is True


async def test_vcr_transport_raises_on_missing_cassette_in_none_mode(tmp_path: Path) -> None:
    """Strict CI mode (VCR_RECORD_MODE=none) fails immediately if cassette is missing."""
    transport = VCRCassetteTransport(tmp_path / "missing.yaml", record_mode="none")
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(CassetteMissError):
            await client.post("https://api.openai.com/v1/chat/completions", json={})


async def test_rate_limiter_and_retry_helper() -> None:
    """Verify cooperative token-bucket pacing and exponential backoff retry behavior."""
    limiter = AsyncTokenBucketRateLimiter(queries_per_minute=6000.0)  # 10ms interval
    t0 = time.perf_counter()
    await limiter.acquire()
    await limiter.acquire()
    assert (time.perf_counter() - t0) >= 0.008

    attempts = 0

    async def _flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RateLimitError(0.01)
        return "ok"

    assert await call_with_rate_limit_retry(_flaky, max_attempts=3, base_delay_sec=0.002) == "ok"
    assert attempts == 3


def test_vcr_config_and_record_script_dry_run() -> None:
    """Verify IC1 vcr_config dictionary and scripts/record_cassettes.py --dry-run."""
    cfg = get_vcr_config()
    assert "authorization" in cfg["filter_headers"]
    assert "x-api-key" in cfg["filter_headers"]
    assert "x-goog-api-key" in cfg["filter_headers"]
    recorder = _load_script("record_cassettes.py")
    assert recorder.main(["--provider", "openai", "--mode", "success_only", "--dry-run"]) == 0
