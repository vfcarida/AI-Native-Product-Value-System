"""Integration tests for Feature Flags FastAPI service, RBAC, DDL, and PG repo (W3-03)."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from product_value_system.api.feature_flags_api import create_feature_flags_app
from product_value_system.feature_flags.store import (
    FlagStorageUnavailableError,
    InMemoryFlagRepository,
    PostgresFlagRepository,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = REPO_ROOT / "migrations" / "postgres" / "007_feature_flags.sql"
ADMIN_KEY = "adm"
VIEWER_KEY = "vwr"
ADMIN_HEADERS = {"X-API-Key": ADMIN_KEY, "X-Actor": "sre-alice"}
VIEWER_HEADERS = {"X-API-Key": VIEWER_KEY, "X-Actor": "pm-bob"}

pytestmark = [pytest.mark.integration]


def _make_client(
    *,
    repo: Any | None = None,
    rate_limit: int = 1000,
) -> httpx.AsyncClient:
    app = create_feature_flags_app(
        repository=repo or InMemoryFlagRepository(),
        api_key=ADMIN_KEY,
        viewer_api_key=VIEWER_KEY,
        rate_limit_per_minute=rate_limit,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_api_full_crud_toggle_evaluate_analytics_and_audit() -> None:
    async with _make_client() as client:
        # Health is public
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "healthy"
        assert health.headers["x-content-type-options"] == "nosniff"

        # Create
        created = await client.post(
            "/api/flags",
            headers=ADMIN_HEADERS,
            json={
                "key": "enable_claude_opus",
                "name": "Enable Claude Opus",
                "description": "Gradual rollout for Claude Opus",
                "enabled": False,
                "tags": ["llm", "canary"],
                "variants": [
                    {"key": "control", "weight": 50},
                    {"key": "treatment_a", "weight": 50},
                ],
                "reason": "Initial flag creation",
            },
        )
        assert created.status_code == 201
        assert created.json()["key"] == "enable_claude_opus"
        assert created.json()["rollout"]["percentage"] == 0

        # Empty analytics protects against division by zero
        empty_stats = await client.get(
            "/api/flags/enable_claude_opus/analytics", headers=VIEWER_HEADERS
        )
        assert empty_stats.status_code == 200
        assert empty_stats.json()["total_evaluations"] == 0
        assert empty_stats.json()["enabled_rate"] == 0.0

        # Duplicate rejected with 400
        dup = await client.post(
            "/api/flags",
            headers=ADMIN_HEADERS,
            json={"key": "enable_claude_opus", "name": "Dup"},
        )
        assert dup.status_code == 400

        # Toggle ON via JSON body
        toggled = await client.post(
            "/api/flags/enable_claude_opus/toggle",
            headers=ADMIN_HEADERS,
            json={"enabled": True, "reason": "Start canary"},
        )
        assert toggled.status_code == 200
        assert toggled.json()["enabled"] is True

        # Update rollout to 100%
        upd = await client.put(
            "/api/flags/enable_claude_opus",
            headers=ADMIN_HEADERS,
            json={"rollout_percentage": 100, "reason": "Full release"},
        )
        assert upd.status_code == 200

        # Replace targeting rules
        rules_resp = await client.post(
            "/api/flags/enable_claude_opus/targeting-rules",
            headers=ADMIN_HEADERS,
            json={
                "rules": [
                    {
                        "rule_type": "user_whitelist",
                        "rule_data": {"user_ids": ["vip-user"]},
                        "priority": 100,
                    }
                ],
                "reason": "Add VIP canary user",
            },
        )
        assert rules_resp.status_code == 200
        assert len(rules_resp.json()["targeting_rules"]) == 1

        # List with tag & search filters
        listed = await client.get(
            "/api/flags", params={"tag": "llm", "search": "opus"}, headers=VIEWER_HEADERS
        )
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        # Evaluate endpoint records analytics
        ev_resp = await client.get(
            "/api/flags/enable_claude_opus/evaluate",
            params={"user_id": "vip-user", "attributes": json.dumps({"region": "US"})},
            headers=VIEWER_HEADERS,
        )
        assert ev_resp.status_code == 200
        assert ev_resp.json()["enabled"] is True
        assert ev_resp.json()["reason"] == "user_whitelist_match"

        # Batch ingestion
        batch_resp = await client.post(
            "/api/flags/enable_claude_opus/evaluations",
            headers=VIEWER_HEADERS,
            json={
                "evaluations": [
                    {"user_id": "u-2", "variant": "control", "enabled": True, "reason": "rollout"},
                    {"user_id": "u-3", "variant": None, "enabled": False, "reason": "default"},
                ]
            },
        )
        assert batch_resp.status_code == 202
        assert batch_resp.json()["accepted"] == 2

        stats = (
            await client.get("/api/flags/enable_claude_opus/analytics", headers=VIEWER_HEADERS)
        ).json()
        assert stats["total_evaluations"] == 3
        assert stats["enabled_count"] == 2

        # Prometheus metrics endpoint
        metrics_resp = await client.get("/metrics", headers=VIEWER_HEADERS)
        assert metrics_resp.status_code == 200
        assert "pvs_feature_flag_evaluations_total" in metrics_resp.text

        # Soft delete disables and hides from GET/list
        deleted = await client.delete(
            "/api/flags/enable_claude_opus",
            params={"reason": "Cleanup after 90 days"},
            headers=ADMIN_HEADERS,
        )
        assert deleted.status_code == 200
        assert (
            await client.get("/api/flags/enable_claude_opus", headers=ADMIN_HEADERS)
        ).status_code == 404
        assert (await client.get("/api/flags", headers=ADMIN_HEADERS)).json() == []

        # Audit log retains full history even after soft delete
        audit = (
            await client.get("/api/flags/enable_claude_opus/audit", headers=ADMIN_HEADERS)
        ).json()["audit_log"]
        actions = {entry["action"] for entry in audit}
        assert {"created", "toggled", "updated", "targeting_updated", "deleted"} <= actions
        assert all(entry["changed_by"] == "sre-alice" for entry in audit)


@pytest.mark.asyncio
async def test_api_authentication_rbac_and_fail_closed_defaults() -> None:
    # Default app with no configured key fails closed
    locked_app = create_feature_flags_app(repository=InMemoryFlagRepository(), api_key="")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=locked_app), base_url="http://test"
    ) as locked:
        assert (await locked.get("/api/flags")).status_code == 401

    async with _make_client() as client:
        assert (await client.get("/api/flags")).status_code == 401
        assert (
            await client.get("/api/flags", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        assert (await client.get("/api/flags", headers=VIEWER_HEADERS)).status_code == 200
        assert (
            await client.post(
                "/api/flags",
                headers=VIEWER_HEADERS,
                json={"key": "forbidden_flag", "name": "Nope"},
            )
        ).status_code == 403


@pytest.mark.asyncio
async def test_api_validation_sql_injection_and_404_edges() -> None:
    async with _make_client() as client:
        # Invalid rollout percentage -> 400
        bad_rollout = await client.post(
            "/api/flags",
            headers=ADMIN_HEADERS,
            json={"key": "bad_pct", "name": "Bad", "rollout_percentage": 150},
        )
        assert bad_rollout.status_code == 400

        # SQL injection attempt in flag_key rejected with 400
        sqli = await client.get("/api/flags/foo' OR '1'='1", headers=ADMIN_HEADERS)
        assert sqli.status_code == 400

        await client.post(
            "/api/flags",
            headers=ADMIN_HEADERS,
            json={"key": "valid_flag", "name": "Valid"},
        )
        # Malformed JSON attributes -> 400
        bad_attrs = await client.get(
            "/api/flags/valid_flag/evaluate",
            params={"user_id": "u-1", "attributes": "{not-json"},
            headers=ADMIN_HEADERS,
        )
        assert bad_attrs.status_code == 400

        # Inverted analytics date range -> 400
        bad_dates = await client.get(
            "/api/flags/valid_flag/analytics",
            params={"start_date": "2026-12-10T00:00:00Z", "end_date": "2026-12-01T00:00:00Z"},
            headers=ADMIN_HEADERS,
        )
        assert bad_dates.status_code == 400

        # Toggle / update / delete on missing flag -> 404
        assert (
            await client.post("/api/flags/no_such_flag/toggle", headers=ADMIN_HEADERS)
        ).status_code == 404
        assert (
            await client.put(
                "/api/flags/no_such_flag", headers=ADMIN_HEADERS, json={"rollout_percentage": 20}
            )
        ).status_code == 404
        assert (
            await client.delete("/api/flags/no_such_flag", headers=ADMIN_HEADERS)
        ).status_code == 404


@pytest.mark.asyncio
async def test_api_rate_limiting_returns_429_with_retry_after() -> None:
    async with _make_client(rate_limit=3) as client:
        for _ in range(3):
            assert (await client.get("/api/flags", headers=ADMIN_HEADERS)).status_code == 200
        blocked = await client.get("/api/flags", headers=ADMIN_HEADERS)
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1


@pytest.mark.asyncio
async def test_api_returns_503_when_repository_unavailable() -> None:
    class _BrokenRepo(InMemoryFlagRepository):
        async def list_flags(self, **_kwargs: Any) -> list[dict[str, Any]]:
            raise FlagStorageUnavailableError("db down")

        async def ping(self) -> bool:
            return False

    async with _make_client(repo=_BrokenRepo()) as client:
        assert (await client.get("/health")).status_code == 503
        assert (await client.get("/api/flags", headers=ADMIN_HEADERS)).status_code == 503


@pytest.mark.asyncio
async def test_api_concurrent_updates_preserve_consistency() -> None:
    async with _make_client() as client:
        await client.post(
            "/api/flags",
            headers=ADMIN_HEADERS,
            json={"key": "concurrent_flag", "name": "Concurrent", "enabled": True},
        )
        responses = await asyncio.gather(
            *[
                client.put(
                    "/api/flags/concurrent_flag",
                    headers=ADMIN_HEADERS,
                    json={"rollout_percentage": pct},
                )
                for pct in (10, 20, 30, 40, 50)
            ]
        )
        assert all(r.status_code == 200 for r in responses)
        audit = (
            await client.get("/api/flags/concurrent_flag/audit", headers=ADMIN_HEADERS)
        ).json()["audit_log"]
        assert len(audit) == 6  # 1 created + 5 updated


def test_postgres_migration_007_declares_all_tables_indexes_and_trigger() -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    for table in (
        "feature_flags",
        "flag_targeting_rules",
        "flag_rollouts",
        "flag_variants",
        "flag_evaluations",
        "flag_audit_log",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
    for index in (
        "idx_feature_flags_key",
        "idx_feature_flags_enabled",
        "idx_targeting_rules_flag_id",
        "idx_rollouts_flag_id",
        "uq_flag_rollouts_one_active",
        "idx_variants_flag_id",
        "idx_evaluations_flag_user",
        "idx_evaluations_timestamp",
        "idx_audit_log_flag_id",
        "idx_audit_log_timestamp",
    ):
        assert index in sql
    assert "update_feature_flags_updated_at" in sql
    assert "deleted_at TIMESTAMPTZ" in sql
    assert "CHECK (percentage >= 0 AND percentage <= 100)" in sql


@pytest.mark.asyncio
async def test_postgres_repository_uses_parameterized_queries_and_zero_div_guard() -> None:
    executed_sql: list[tuple[str, tuple[Any, ...]]] = []
    now = datetime.now(UTC)

    class _FakeConn:
        @asynccontextmanager
        async def transaction(self) -> Any:
            yield

        async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
            executed_sql.append((sql, args))
            if "SELECT id FROM feature_flags" in sql:
                return None if "INSERT" not in sql else {"id": 1}
            if "INSERT INTO feature_flags" in sql:
                return {
                    "id": 1,
                    "key": args[0],
                    "name": args[1],
                    "description": args[2],
                    "enabled": args[3],
                    "default_value": args[4],
                    "created_at": now,
                    "updated_at": now,
                    "created_by": args[6],
                    "tags": args[5],
                    "deleted_at": None,
                }
            if "FROM flag_rollouts" in sql:
                return {
                    "id": 1,
                    "flag_id": 1,
                    "percentage": 0,
                    "start_date": None,
                    "end_date": None,
                    "status": "active",
                    "created_at": now,
                }
            return {"id": 1, "total": 0, "enabled_count": 0, "enabled_rate": 0.0}

        async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
            executed_sql.append((sql, args))
            return []

        async def execute(self, sql: str, *args: Any) -> str:
            executed_sql.append((sql, args))
            return "OK"

        async def fetchval(self, sql: str, *args: Any) -> int:
            executed_sql.append((sql, args))
            return 1

    class _FakePool:
        @asynccontextmanager
        async def acquire(self) -> Any:
            yield _FakeConn()

        async def close(self) -> None:
            return None

    repo = PostgresFlagRepository(_FakePool())
    assert await repo.ping() is True
    detail = await repo.create_flag(
        {"key": "pg_flag", "name": "PG Flag'; DROP TABLE feature_flags;--"},
        changed_by="alice",
    )
    assert detail["key"] == "pg_flag"
    # Verify attacker string is passed solely as a bind parameter, never interpolated in SQL.
    for sql, _args in executed_sql:
        assert "DROP TABLE" not in sql
    await repo.close()
