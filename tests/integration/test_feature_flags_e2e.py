"""End-to-end tests for gradual rollout, kill switch, A/B variants, and WebSocket (W3-03)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from product_value_system.api.feature_flags_api import create_feature_flags_app
from product_value_system.feature_flags.client import FeatureFlagClient, FlagContext
from product_value_system.feature_flags.store import InMemoryFlagRepository

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from gradual_rollout import GradualRolloutRunner, SLOHealthReading  # noqa: E402

API_KEY = "e2e-admin-key"
HEADERS = {"Authorization": f"Bearer {API_KEY}", "X-Actor": "release-eng"}

pytestmark = [pytest.mark.integration]


def test_e2e_websocket_auth_ping_pong_and_realtime_broadcast_latency() -> None:
    app = create_feature_flags_app(repository=InMemoryFlagRepository(), api_key=API_KEY)
    with TestClient(app) as tc:
        # Unauthorized WebSocket rejected with code 4401
        with pytest.raises(WebSocketDisconnect) as exc_info, tc.websocket_connect("/ws/flags"):
            pass
        assert exc_info.value.code == 4401

        with tc.websocket_connect(f"/ws/flags?token={API_KEY}") as ws:
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

            t0 = time.perf_counter()
            resp = tc.post(
                "/api/flags",
                headers=HEADERS,
                json={"key": "ws_flag", "name": "WS Flag", "enabled": True},
            )
            assert resp.status_code == 201
            created_event = ws.receive_json()
            latency_ms = (time.perf_counter() - t0) * 1000.0
            assert created_event["type"] == "flag_created"
            assert created_event["flag_key"] == "ws_flag"
            assert latency_ms < 250.0  # local in-process round trip; verify broadcast receipt

            # Emergency kill switch broadcasts flag_updated immediately
            t1 = time.perf_counter()
            toggle = tc.post(
                "/api/flags/ws_flag/toggle",
                headers=HEADERS,
                json={"enabled": False, "reason": "Kill switch E2E"},
            )
            assert toggle.status_code == 200
            updated_event = ws.receive_json()
            assert updated_event["type"] == "flag_updated"
            assert (time.perf_counter() - t1) < 1.0

            # Soft delete broadcasts flag_deleted
            tc.delete("/api/flags/ws_flag", headers=HEADERS)
            deleted_event = ws.receive_json()
            assert deleted_event["type"] == "flag_deleted"


@pytest.mark.asyncio
async def test_e2e_gradual_rollout_0_10_50_100_and_kill_switch() -> None:
    app = create_feature_flags_app(repository=InMemoryFlagRepository(), api_key=API_KEY)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://e2e") as http:
        sdk = FeatureFlagClient(
            api_url="http://e2e",
            api_key=API_KEY,
            cache_ttl=60.0,
            async_http_client=http,
        )
        create = await http.post(
            "/api/flags",
            headers=HEADERS,
            json={"key": "enable_new_feature", "name": "New Feature", "enabled": True},
        )
        assert create.status_code == 201
        await sdk.initialize()

        def count_enabled() -> int:
            return sum(
                1
                for i in range(1000)
                if sdk.is_enabled("enable_new_feature", FlagContext(user_id=f"user-{i}"))
            )

        assert count_enabled() == 0

        for target_pct, low, high in ((10, 70, 130), (50, 450, 550), (100, 1000, 1000)):
            upd = await http.put(
                "/api/flags/enable_new_feature",
                headers=HEADERS,
                json={"rollout_percentage": target_pct},
            )
            assert upd.status_code == 200
            sdk.handle_ws_message({"type": "flag_updated", "flag_key": "enable_new_feature"})
            await sdk.refresh()
            admitted = count_enabled()
            assert low <= admitted <= high

        # Instant kill switch drops exposure from 100% -> 0%
        await http.post(
            "/api/flags/enable_new_feature/toggle",
            headers=HEADERS,
            json={"enabled": False, "reason": "Emergency halt"},
        )
        sdk.handle_ws_message({"type": "flag_updated", "flag_key": "enable_new_feature"})
        await sdk.refresh()
        assert count_enabled() == 0

        flushed = await sdk.flush_analytics()
        assert flushed > 0


@pytest.mark.asyncio
async def test_e2e_gradual_rollout_runner_success_and_slo_breach_rollback() -> None:
    app = create_feature_flags_app(repository=InMemoryFlagRepository(), api_key=API_KEY)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://e2e") as http:
        await http.post(
            "/api/flags",
            headers=HEADERS,
            json={"key": "auto_ramp_ok", "name": "Auto Ramp OK", "enabled": False},
        )
        await http.post(
            "/api/flags",
            headers=HEADERS,
            json={"key": "auto_ramp_fail", "name": "Auto Ramp Fail", "enabled": False},
        )

        class _AlwaysHealthy:
            async def check(self, _flag_key: str, _pct: int) -> SLOHealthReading:
                return SLOHealthReading(error_rate=0.002, latency_p95_ms=320.0, healthy=True)

        class _BreachAtFifty:
            async def check(self, _flag_key: str, pct: int) -> SLOHealthReading:
                if pct >= 50:
                    return SLOHealthReading(
                        error_rate=0.04,
                        latency_p95_ms=6200.0,
                        healthy=False,
                        reason="error_rate 0.0400 > 0.0100",
                    )
                return SLOHealthReading(error_rate=0.001, latency_p95_ms=280.0, healthy=True)

        async def _no_sleep(_sec: float) -> None:
            return None

        ok_runner = GradualRolloutRunner(
            api_url="http://e2e",
            api_key=API_KEY,
            slo_checker=_AlwaysHealthy(),
            stage_duration_sec=0.0,
            http_client=http,
            sleep_fn=_no_sleep,
        )
        ok_report = await ok_runner.run("auto_ramp_ok")
        assert ok_report.status == "completed"
        assert ok_report.final_percentage == 100

        fail_runner = GradualRolloutRunner(
            api_url="http://e2e",
            api_key=API_KEY,
            slo_checker=_BreachAtFifty(),
            stage_duration_sec=0.0,
            http_client=http,
            sleep_fn=_no_sleep,
        )
        fail_report = await fail_runner.run("auto_ramp_fail")
        assert fail_report.status == "rolled_back"
        assert fail_report.rolled_back is True
        assert fail_report.final_percentage == 0
        flag_state = (await http.get("/api/flags/auto_ramp_fail", headers=HEADERS)).json()
        assert flag_state["enabled"] is False
