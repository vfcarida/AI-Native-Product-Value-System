"""
Hexagonal repository port and storage adapters for Feature Flags API (W3-03).

Provides:
- ``InMemoryFlagRepository``: lock-guarded store with full CRUD, soft deletes,
  rollout history, targeting rules, A/B variants, evaluation logs, and audit trail.
- ``PostgresFlagRepository``: parameterized ``asyncpg`` adapter targeting
  ``migrations/postgres/007_feature_flags.sql`` (lazy-imports ``asyncpg``).
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from product_value_system.feature_flags.evaluator import normalize_targeting

FLAG_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
ALLOWED_RULE_TYPES = frozenset({"user_whitelist", "user_blacklist", "cohort", "custom"})


class FlagNotFoundError(LookupError):
    """Raised when a requested feature flag does not exist (or was soft-deleted)."""


class FlagAlreadyExistsError(ValueError):
    """Raised when creating a feature flag whose key already exists."""


class FlagStorageUnavailableError(RuntimeError):
    """Raised when the backing database is unreachable or timed out."""


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_dt(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _cohort_targeting_rows(targeting: Mapping[str, Any]) -> list[dict[str, Any]]:
    cohort_rules = [
        dict(r) for r in (targeting.get("cohort_rules") or ()) if isinstance(r, Mapping)
    ]
    if not cohort_rules:
        return []
    if str(targeting.get("cohort_logic", "and")).lower() == "or":
        return [
            {
                "rule_type": "cohort",
                "rule_data": {"logic": "or", "rules": cohort_rules},
                "priority": 50,
            }
        ]
    return [
        {"rule_type": "cohort", "rule_data": rule, "priority": 50 - idx}
        for idx, rule in enumerate(cohort_rules)
    ]


def _custom_targeting_rows(targeting: Mapping[str, Any]) -> list[dict[str, Any]]:
    custom_rules = targeting.get("custom_rules") or ()
    if isinstance(custom_rules, Mapping):
        return [{"rule_type": "custom", "rule_data": dict(custom_rules), "priority": 25}]
    if isinstance(custom_rules, Sequence) and not isinstance(custom_rules, (str, bytes)):
        return [
            {"rule_type": "custom", "rule_data": dict(group), "priority": 25 - idx}
            for idx, group in enumerate(custom_rules)
            if isinstance(group, Mapping)
        ]
    return []


def _targeting_dict_to_rows(targeting: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key, prio in (("user_whitelist", 100), ("user_blacklist", 90)):
        users = [str(u) for u in (targeting.get(key) or ()) if str(u).strip()]
        if users:
            rows.append({"rule_type": key, "rule_data": {"user_ids": users}, "priority": prio})
    rows.extend(_cohort_targeting_rows(targeting))
    rows.extend(_custom_targeting_rows(targeting))
    return rows


def _normalize_variants(variants: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    if not variants:
        return []
    normalized: list[dict[str, Any]] = []
    for item in variants:
        v_key = str(item.get("variant_key") or item.get("key") or "").strip()
        if not v_key:
            continue
        weight = int(item.get("weight", 0))
        if not 0 <= weight <= 100:
            raise ValueError(f"Variant '{v_key}' weight must be within [0, 100], got {weight}")
        meta = item.get("metadata")
        normalized.append(
            {
                "key": v_key,
                "variant_key": v_key,
                "variant_name": str(item.get("variant_name") or item.get("name") or v_key),
                "weight": weight,
                "metadata": dict(meta) if isinstance(meta, Mapping) else {},
            }
        )
    return normalized


@runtime_checkable
class FlagRepository(Protocol):
    """Async repository interface decoupled from FastAPI HTTP transport."""

    async def list_flags(
        self,
        *,
        tag: str | None = None,
        enabled: bool | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """List all non-deleted feature flag summaries."""

    async def get_flag(self, flag_key: str) -> dict[str, Any]:
        """Return full feature flag details including targeting, rollout, and variants."""

    async def create_flag(
        self,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create a new feature flag, initial rollout, optional rules/variants, and audit row."""

    async def update_flag(
        self,
        flag_key: str,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Update mutable properties of an existing feature flag and write an audit row."""

    async def toggle_flag(
        self,
        flag_key: str,
        enabled: bool | None,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Set or flip a flag's master enabled switch (kill switch) and write an audit row."""

    async def delete_flag(
        self,
        flag_key: str,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Soft-delete a feature flag and disable it atomically."""

    async def replace_targeting_rules(
        self,
        flag_key: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Replace all targeting rules attached to ``flag_key``."""

    async def record_evaluation(
        self,
        flag_key: str,
        *,
        user_id: str,
        variant: str | None,
        enabled: bool,
        reason: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Persist an evaluation record for analytics reporting."""

    async def get_analytics(
        self,
        flag_key: str,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Return aggregated evaluation analytics for ``flag_key``."""

    async def get_audit_log(self, flag_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Return newest-first audit log entries for ``flag_key``."""

    async def ping(self) -> bool:
        """Verify repository availability."""

    async def close(self) -> None:
        """Release underlying connection resources."""


class InMemoryFlagRepository:
    """In-memory async-safe repository mirroring the PostgreSQL W3-03 schema."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._next_flag_id = 1
        self._next_rule_id = 1
        self._next_rollout_id = 1
        self._next_variant_id = 1
        self._next_audit_id = 1
        self._flags: dict[str, dict[str, Any]] = {}
        self._rules: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._rollouts: dict[int, dict[str, Any]] = {}
        self._variants: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._evaluations: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._audit: dict[int, list[dict[str, Any]]] = defaultdict(list)

    def _build_detail(self, record: dict[str, Any]) -> dict[str, Any]:
        fid = int(record["id"])
        rules = copy.deepcopy(sorted(self._rules[fid], key=lambda r: r["priority"], reverse=True))
        rollout = copy.deepcopy(self._rollouts.get(fid))
        variants = copy.deepcopy(self._variants[fid])
        evals = self._evaluations[fid]
        total = len(evals)
        enabled_cnt = sum(1 for item in evals if item["enabled"])
        dist: dict[str | None, int] = defaultdict(int)
        for item in evals:
            dist[item["variant"]] += 1

        detail: dict[str, Any] = {
            **copy.deepcopy(record),
            "rollout_percentage": rollout["percentage"] if rollout else 0,
            "rollout": rollout,
            "targeting_rules": rules,
            "variants": variants,
            "analytics": {
                "flag_key": record["key"],
                "total_evaluations": total,
                "enabled_count": enabled_cnt,
                "enabled_rate": round(enabled_cnt / total, 6) if total > 0 else 0.0,
                "variant_distribution": [
                    {"variant": k, "count": v}
                    for k, v in sorted(dist.items(), key=lambda pair: pair[0] or "")
                ],
            },
        }
        detail["targeting"] = normalize_targeting({"targeting_rules": rules})
        return detail

    def _require_active(self, flag_key: str) -> dict[str, Any]:
        record = self._flags.get(flag_key)
        if record is None or record.get("deleted_at") is not None:
            raise FlagNotFoundError(f"Flag not found: {flag_key}")
        return record

    def _append_audit(
        self,
        flag_id: int,
        action: str,
        changed_by: str,
        changes: dict[str, Any],
        reason: str | None,
    ) -> None:
        self._audit[flag_id].append(
            {
                "id": self._next_audit_id,
                "flag_id": flag_id,
                "action": action,
                "changed_by": changed_by,
                "changes": copy.deepcopy(changes),
                "reason": reason,
                "timestamp": _iso(datetime.now(UTC)),
            }
        )
        self._next_audit_id += 1

    def _store_rules(
        self, flag_id: int, rules: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        now_iso = _iso(datetime.now(UTC))
        stored: list[dict[str, Any]] = []
        for raw in rules:
            r_type = str(raw.get("rule_type", "")).strip().lower()
            if r_type not in ALLOWED_RULE_TYPES:
                raise ValueError(f"Unsupported targeting rule_type: {r_type!r}")
            r_data = raw.get("rule_data")
            if not isinstance(r_data, Mapping):
                raise ValueError("targeting rule_data must be a JSON object")
            entry = {
                "id": self._next_rule_id,
                "flag_id": flag_id,
                "rule_type": r_type,
                "rule_data": copy.deepcopy(dict(r_data)),
                "priority": int(raw.get("priority", 0)),
                "created_at": now_iso,
            }
            self._next_rule_id += 1
            stored.append(entry)
        self._rules[flag_id] = stored
        return copy.deepcopy(stored)

    def _store_variants(self, flag_id: int, variants: Sequence[Mapping[str, Any]]) -> None:
        now_iso = _iso(datetime.now(UTC))
        normalized = _normalize_variants(variants)
        stored: list[dict[str, Any]] = []
        for item in normalized:
            stored.append(
                {
                    "id": self._next_variant_id,
                    "flag_id": flag_id,
                    **item,
                    "created_at": now_iso,
                }
            )
            self._next_variant_id += 1
        self._variants[flag_id] = stored

    async def list_flags(
        self,
        *,
        tag: str | None = None,
        enabled: bool | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """List flags for ``InMemoryFlagRepository``.

        Args:
            tag: Input value for tag.
            enabled: Input value for enabled.
            search: Input value for search.

        Returns:
            list[dict[str, Any]]: Computed result of ``list_flags``.
        """
        async with self._lock:
            items = [
                self._build_detail(rec)
                for rec in self._flags.values()
                if rec.get("deleted_at") is None
            ]
        if tag is not None:
            items = [f for f in items if tag in (f.get("tags") or ())]
        if enabled is not None:
            items = [f for f in items if bool(f["enabled"]) is enabled]
        if search:
            needle = search.lower()
            items = [
                f
                for f in items
                if needle in f["key"].lower()
                or needle in f["name"].lower()
                or needle in str(f.get("description") or "").lower()
            ]
        items.sort(key=lambda f: f["id"], reverse=True)
        return items

    async def get_flag(self, flag_key: str) -> dict[str, Any]:
        """Retrieve flag for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.

        Returns:
            dict[str, Any]: Computed result of ``get_flag``.
        """
        async with self._lock:
            return self._build_detail(self._require_active(flag_key))

    async def create_flag(
        self,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create flag for ``InMemoryFlagRepository``.

        Args:
            payload: Input value for payload.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``create_flag``.
        """
        key = str(payload["key"])
        async with self._lock:
            existing = self._flags.get(key)
            if existing is not None and existing.get("deleted_at") is None:
                raise FlagAlreadyExistsError(f"Flag key already exists: {key}")

            now_iso = _iso(datetime.now(UTC))
            flag_id = self._next_flag_id
            self._next_flag_id += 1
            record: dict[str, Any] = {
                "id": flag_id,
                "key": key,
                "name": str(payload["name"]),
                "description": payload.get("description"),
                "enabled": bool(payload.get("enabled", False)),
                "default_value": bool(payload.get("default_value", False)),
                "tags": [str(t) for t in (payload.get("tags") or ())],
                "created_by": changed_by,
                "created_at": now_iso,
                "updated_at": now_iso,
                "deleted_at": None,
            }
            self._flags[key] = record
            pct = int(payload.get("rollout_percentage", 0))
            self._rollouts[flag_id] = {
                "id": self._next_rollout_id,
                "flag_id": flag_id,
                "percentage": pct,
                "start_date": _iso(_parse_dt(payload.get("start_date"))),
                "end_date": _iso(_parse_dt(payload.get("end_date"))),
                "status": "active",
                "created_at": now_iso,
            }
            self._next_rollout_id += 1

            if payload.get("targeting_rules") is not None:
                self._store_rules(flag_id, payload["targeting_rules"])
            elif isinstance(payload.get("targeting"), Mapping):
                self._store_rules(flag_id, _targeting_dict_to_rows(payload["targeting"]))

            if payload.get("variants") is not None:
                self._store_variants(flag_id, payload["variants"])

            detail = self._build_detail(record)
            self._append_audit(flag_id, "created", changed_by, {"old": None, "new": detail}, reason)
            return detail

    async def update_flag(
        self,
        flag_key: str,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Update flag for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            payload: Input value for payload.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``update_flag``.
        """
        async with self._lock:
            record = self._require_active(flag_key)
            fid = int(record["id"])
            before = self._build_detail(record)

            for field_name in ("name", "description", "enabled", "default_value", "tags"):
                if field_name in payload and payload[field_name] is not None:
                    value = payload[field_name]
                    record[field_name] = list(value) if field_name == "tags" else value

            if payload.get("rollout_percentage") is not None:
                self._rollouts[fid]["percentage"] = int(payload["rollout_percentage"])
            if "start_date" in payload and payload["start_date"] is not None:
                self._rollouts[fid]["start_date"] = _iso(_parse_dt(payload["start_date"]))
            if "end_date" in payload and payload["end_date"] is not None:
                self._rollouts[fid]["end_date"] = _iso(_parse_dt(payload["end_date"]))

            if "targeting_rules" in payload and payload["targeting_rules"] is not None:
                self._store_rules(fid, payload["targeting_rules"])
            elif "targeting" in payload and isinstance(payload["targeting"], Mapping):
                self._store_rules(fid, _targeting_dict_to_rows(payload["targeting"]))

            if "variants" in payload and payload["variants"] is not None:
                self._store_variants(fid, payload["variants"])

            record["updated_at"] = _iso(datetime.now(UTC))
            after = self._build_detail(record)
            self._append_audit(
                fid,
                "updated",
                changed_by,
                {"old": before, "new": dict(payload)},
                reason,
            )
            return after

    async def toggle_flag(
        self,
        flag_key: str,
        enabled: bool | None,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Execute toggle flag for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            enabled: Input value for enabled.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``toggle_flag``.
        """
        async with self._lock:
            record = self._require_active(flag_key)
            previous = bool(record["enabled"])
            next_state = (not previous) if enabled is None else bool(enabled)
            record["enabled"] = next_state
            record["updated_at"] = _iso(datetime.now(UTC))
            self._append_audit(
                int(record["id"]),
                "toggled",
                changed_by,
                {"old": {"enabled": previous}, "new": {"enabled": next_state}},
                reason,
            )
            return self._build_detail(record)

    async def delete_flag(
        self,
        flag_key: str,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Delete flag for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``delete_flag``.
        """
        async with self._lock:
            record = self._require_active(flag_key)
            now_iso = _iso(datetime.now(UTC))
            previous = bool(record["enabled"])
            record["enabled"] = False
            record["deleted_at"] = now_iso
            record["updated_at"] = now_iso
            self._append_audit(
                int(record["id"]),
                "deleted",
                changed_by,
                {"old": {"enabled": previous, "deleted_at": None}, "new": {"deleted_at": now_iso}},
                reason,
            )
            return {"key": flag_key, "deleted_at": now_iso, "status": "deleted"}

    async def replace_targeting_rules(
        self,
        flag_key: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Execute replace targeting rules for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            rules: Input value for rules.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            list[dict[str, Any]]: Computed result of ``replace_targeting_rules``.
        """
        async with self._lock:
            record = self._require_active(flag_key)
            fid = int(record["id"])
            old_rules = copy.deepcopy(self._rules[fid])
            stored = self._store_rules(fid, rules)
            record["updated_at"] = _iso(datetime.now(UTC))
            self._append_audit(
                fid,
                "targeting_updated",
                changed_by,
                {"old": old_rules, "new": stored},
                reason,
            )
            return stored

    async def record_evaluation(
        self,
        flag_key: str,
        *,
        user_id: str,
        variant: str | None,
        enabled: bool,
        reason: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Record evaluation for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            user_id: Input value for user id.
            variant: Input value for variant.
            enabled: Input value for enabled.
            reason: Input value for reason.
            timestamp: Input value for timestamp.
        """
        async with self._lock:
            record = self._flags.get(flag_key)
            if record is None or record.get("deleted_at") is not None:
                return
            self._evaluations[int(record["id"])].append(
                {
                    "user_id": user_id,
                    "variant": variant,
                    "enabled": bool(enabled),
                    "reason": reason,
                    "timestamp": _parse_dt(timestamp) or datetime.now(UTC),
                }
            )

    async def get_analytics(
        self,
        flag_key: str,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Retrieve analytics for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            start_date: Input value for start date.
            end_date: Input value for end date.

        Returns:
            dict[str, Any]: Computed result of ``get_analytics``.
        """
        async with self._lock:
            record = self._require_active(flag_key)
            events = list(self._evaluations[int(record["id"])])
        if start_date is not None:
            events = [ev for ev in events if ev["timestamp"] >= start_date]
        if end_date is not None:
            events = [ev for ev in events if ev["timestamp"] <= end_date]
        total = len(events)
        enabled_count = sum(1 for ev in events if ev["enabled"])
        dist: dict[str | None, int] = defaultdict(int)
        for ev in events:
            dist[ev["variant"]] += 1
        return {
            "flag_key": flag_key,
            "total_evaluations": total,
            "enabled_count": enabled_count,
            "enabled_rate": round(enabled_count / total, 6) if total > 0 else 0.0,
            "variant_distribution": [
                {"variant": k, "count": v}
                for k, v in sorted(dist.items(), key=lambda pair: pair[0] or "")
            ],
        }

    async def get_audit_log(self, flag_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Retrieve audit log for ``InMemoryFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            limit: Input value for limit.

        Returns:
            list[dict[str, Any]]: Computed result of ``get_audit_log``.
        """
        async with self._lock:
            record = self._flags.get(flag_key)
            if record is None:
                raise FlagNotFoundError(f"Flag not found: {flag_key}")
            entries = list(reversed(self._audit[int(record["id"])]))
        return copy.deepcopy(entries[: max(1, int(limit))])

    async def ping(self) -> bool:
        """Execute ping for ``InMemoryFlagRepository``.

        Returns:
            bool: Computed result of ``ping``.
        """
        return True

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``InMemoryFlagRepository``."""
        return None


_UPDATABLE_FLAG_COLUMNS: dict[str, str] = {
    "name": "name",
    "description": "description",
    "enabled": "enabled",
    "default_value": "default_value",
    "tags": "tags",
}


class PostgresFlagRepository:
    """Parameterized ``asyncpg`` repository backed by PostgreSQL 14+."""

    def __init__(self, pool: Any) -> None:
        self._pool = pool

    @classmethod
    async def from_dsn(
        cls,
        dsn: str,
        *,
        min_size: int = 5,
        max_size: int = 20,
    ) -> PostgresFlagRepository:
        """Create an ``asyncpg`` pool lazily from ``DATABASE_URL`` / DSN."""
        try:
            import asyncpg
        except ImportError as exc:
            raise ImportError(
                "asyncpg is required for PostgresFlagRepository. "
                "Install via `pip install 'product-value-system[feature-flags]'`."
            ) from exc
        try:
            pool = await asyncpg.create_pool(dsn=dsn, min_size=min_size, max_size=max_size)
        except Exception as exc:
            raise FlagStorageUnavailableError(f"PostgreSQL connection failed: {exc}") from exc
        return cls(pool)

    @staticmethod
    def _wrap_row(row: Mapping[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in dict(row).items():
            if isinstance(value, datetime):
                out[key] = _iso(value)
            elif key in {"rule_data", "metadata", "changes"} and isinstance(value, str):
                out[key] = json.loads(value)
            else:
                out[key] = value
        return out

    async def _fetch_detail_with_conn(
        self, conn: Any, flag_row: Mapping[str, Any]
    ) -> dict[str, Any]:
        flag_dict = self._wrap_row(flag_row)
        flag_id = int(flag_dict["id"])
        rule_rows = await conn.fetch(
            "SELECT id, flag_id, rule_type, rule_data, priority, created_at "
            "FROM flag_targeting_rules WHERE flag_id = $1 ORDER BY priority DESC, id ASC",
            flag_id,
        )
        rollout_row = await conn.fetchrow(
            "SELECT id, flag_id, percentage, start_date, end_date, status, created_at "
            "FROM flag_rollouts WHERE flag_id = $1 AND status = 'active' LIMIT 1",
            flag_id,
        )
        variant_rows = await conn.fetch(
            "SELECT id, flag_id, variant_key, variant_name, weight, metadata, created_at "
            "FROM flag_variants WHERE flag_id = $1 ORDER BY id ASC",
            flag_id,
        )
        rules = [self._wrap_row(r) for r in rule_rows]
        rollout = self._wrap_row(rollout_row) if rollout_row else None
        variants = [{**self._wrap_row(v), "key": v["variant_key"]} for v in variant_rows]
        flag_dict["rollout_percentage"] = int(rollout["percentage"]) if rollout else 0
        flag_dict["rollout"] = rollout
        flag_dict["targeting_rules"] = rules
        flag_dict["targeting"] = normalize_targeting({"targeting_rules": rules})
        flag_dict["variants"] = variants
        return flag_dict

    async def _replace_rules_tx(
        self,
        conn: Any,
        flag_id: int,
        rules: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        await conn.execute("DELETE FROM flag_targeting_rules WHERE flag_id = $1", flag_id)
        inserted: list[dict[str, Any]] = []
        for raw in rules:
            r_type = str(raw.get("rule_type", "")).strip().lower()
            if r_type not in ALLOWED_RULE_TYPES:
                raise ValueError(f"Unsupported targeting rule_type: {r_type!r}")
            r_data = raw.get("rule_data")
            if not isinstance(r_data, Mapping):
                raise ValueError("targeting rule_data must be a JSON object")
            row = await conn.fetchrow(
                "INSERT INTO flag_targeting_rules (flag_id, rule_type, rule_data, priority) "
                "VALUES ($1, $2, $3::jsonb, $4) "
                "RETURNING id, flag_id, rule_type, rule_data, priority, created_at",
                flag_id,
                r_type,
                json.dumps(dict(r_data)),
                int(raw.get("priority", 0)),
            )
            inserted.append(self._wrap_row(row))
        return inserted

    async def _replace_variants_tx(
        self,
        conn: Any,
        flag_id: int,
        variants: Sequence[Mapping[str, Any]],
    ) -> None:
        normalized = _normalize_variants(variants)
        await conn.execute("DELETE FROM flag_variants WHERE flag_id = $1", flag_id)
        for item in normalized:
            await conn.execute(
                "INSERT INTO flag_variants "
                "(flag_id, variant_key, variant_name, weight, metadata) "
                "VALUES ($1, $2, $3, $4, $5::jsonb)",
                flag_id,
                item["variant_key"],
                item["variant_name"],
                item["weight"],
                json.dumps(item["metadata"]),
            )

    async def list_flags(
        self,
        *,
        tag: str | None = None,
        enabled: bool | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """List flags for ``PostgresFlagRepository``.

        Args:
            tag: Input value for tag.
            enabled: Input value for enabled.
            search: Input value for search.

        Returns:
            list[dict[str, Any]]: Computed result of ``list_flags``.
        """
        clauses = ["deleted_at IS NULL"]
        params: list[Any] = []
        if tag is not None:
            params.append(tag)
            clauses.append(f"${len(params)} = ANY(tags)")
        if enabled is not None:
            params.append(enabled)
            clauses.append(f"enabled = ${len(params)}")
        if search:
            params.append(f"%{search}%")
            idx = len(params)
            clauses.append(
                f"(key ILIKE ${idx} OR name ILIKE ${idx} OR COALESCE(description, '') ILIKE ${idx})"
            )
        sql = (
            "SELECT id, key, name, description, enabled, default_value, created_at, "
            "updated_at, created_by, tags, deleted_at "
            f"FROM feature_flags WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, id DESC"
        )
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch(sql, *params)
                return [await self._fetch_detail_with_conn(conn, row) for row in rows]
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to list flags: {exc}") from exc

    async def get_flag(self, flag_key: str) -> dict[str, Any]:
        """Retrieve flag for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.

        Returns:
            dict[str, Any]: Computed result of ``get_flag``.
        """
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id, key, name, description, enabled, default_value, created_at, "
                    "updated_at, created_by, tags, deleted_at "
                    "FROM feature_flags WHERE key = $1 AND deleted_at IS NULL",
                    flag_key,
                )
                if row is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                detail = await self._fetch_detail_with_conn(conn, row)
        except FlagNotFoundError:
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to get flag: {exc}") from exc
        detail["analytics"] = await self.get_analytics(flag_key)
        return detail

    async def create_flag(
        self,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create flag for ``PostgresFlagRepository``.

        Args:
            payload: Input value for payload.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``create_flag``.
        """
        key = str(payload["key"])
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                existing = await conn.fetchrow(
                    "SELECT id FROM feature_flags WHERE key = $1 AND deleted_at IS NULL",
                    key,
                )
                if existing is not None:
                    raise FlagAlreadyExistsError(f"Flag key already exists: {key}")
                row = await conn.fetchrow(
                    "INSERT INTO feature_flags "
                    "(key, name, description, enabled, default_value, tags, created_by) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7) "
                    "RETURNING id, key, name, description, enabled, default_value, created_at, "
                    "updated_at, created_by, tags, deleted_at",
                    key,
                    str(payload["name"]),
                    payload.get("description"),
                    bool(payload.get("enabled", False)),
                    bool(payload.get("default_value", False)),
                    [str(t) for t in (payload.get("tags") or ())],
                    changed_by,
                )
                flag_id = int(row["id"])
                await conn.execute(
                    "INSERT INTO flag_rollouts "
                    "(flag_id, percentage, start_date, end_date, status) "
                    "VALUES ($1, $2, $3, $4, 'active')",
                    flag_id,
                    int(payload.get("rollout_percentage", 0)),
                    _parse_dt(payload.get("start_date")),
                    _parse_dt(payload.get("end_date")),
                )
                if payload.get("targeting_rules") is not None:
                    await self._replace_rules_tx(conn, flag_id, payload["targeting_rules"])
                elif isinstance(payload.get("targeting"), Mapping):
                    await self._replace_rules_tx(
                        conn, flag_id, _targeting_dict_to_rows(payload["targeting"])
                    )
                if payload.get("variants") is not None:
                    await self._replace_variants_tx(conn, flag_id, payload["variants"])
                detail = await self._fetch_detail_with_conn(conn, row)
                await conn.execute(
                    "INSERT INTO flag_audit_log (flag_id, action, changed_by, changes, reason) "
                    "VALUES ($1, 'created', $2, $3::jsonb, $4)",
                    flag_id,
                    changed_by,
                    json.dumps({"old": None, "new": detail}),
                    reason,
                )
                return detail
        except (FlagAlreadyExistsError, ValueError):
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to create flag: {exc}") from exc

    async def update_flag(
        self,
        flag_key: str,
        payload: Mapping[str, Any],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Update flag for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            payload: Input value for payload.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``update_flag``.
        """
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(
                    "SELECT id, key, name, description, enabled, default_value, created_at, "
                    "updated_at, created_by, tags, deleted_at "
                    "FROM feature_flags WHERE key = $1 AND deleted_at IS NULL FOR UPDATE",
                    flag_key,
                )
                if row is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                flag_id = int(row["id"])
                before = self._wrap_row(row)

                assignments: list[str] = []
                params: list[Any] = []
                for field_name, column in _UPDATABLE_FLAG_COLUMNS.items():
                    if field_name in payload and payload[field_name] is not None:
                        params.append(payload[field_name])
                        assignments.append(f"{column} = ${len(params)}")
                if assignments:
                    params.append(flag_id)
                    row = await conn.fetchrow(
                        f"UPDATE feature_flags SET {', '.join(assignments)} "
                        f"WHERE id = ${len(params)} "
                        "RETURNING id, key, name, description, enabled, default_value, "
                        "created_at, updated_at, created_by, tags, deleted_at",
                        *params,
                    )
                if payload.get("rollout_percentage") is not None:
                    await conn.execute(
                        "UPDATE flag_rollouts SET percentage = $1 "
                        "WHERE flag_id = $2 AND status = 'active'",
                        int(payload["rollout_percentage"]),
                        flag_id,
                    )
                if "targeting_rules" in payload and payload["targeting_rules"] is not None:
                    await self._replace_rules_tx(conn, flag_id, payload["targeting_rules"])
                elif "targeting" in payload and isinstance(payload["targeting"], Mapping):
                    await self._replace_rules_tx(
                        conn, flag_id, _targeting_dict_to_rows(payload["targeting"])
                    )
                if "variants" in payload and payload["variants"] is not None:
                    await self._replace_variants_tx(conn, flag_id, payload["variants"])
                await conn.execute(
                    "INSERT INTO flag_audit_log (flag_id, action, changed_by, changes, reason) "
                    "VALUES ($1, 'updated', $2, $3::jsonb, $4)",
                    flag_id,
                    changed_by,
                    json.dumps({"old": before, "new": dict(payload)}),
                    reason,
                )
                return await self._fetch_detail_with_conn(conn, row)
        except (FlagNotFoundError, ValueError):
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to update flag: {exc}") from exc

    async def toggle_flag(
        self,
        flag_key: str,
        enabled: bool | None,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Execute toggle flag for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            enabled: Input value for enabled.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``toggle_flag``.
        """
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(
                    "SELECT id, enabled FROM feature_flags "
                    "WHERE key = $1 AND deleted_at IS NULL FOR UPDATE",
                    flag_key,
                )
                if row is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                previous = bool(row["enabled"])
                next_state = (not previous) if enabled is None else bool(enabled)
                updated = await conn.fetchrow(
                    "UPDATE feature_flags SET enabled = $1 WHERE id = $2 "
                    "RETURNING id, key, name, description, enabled, default_value, created_at, "
                    "updated_at, created_by, tags, deleted_at",
                    next_state,
                    int(row["id"]),
                )
                await conn.execute(
                    "INSERT INTO flag_audit_log (flag_id, action, changed_by, changes, reason) "
                    "VALUES ($1, 'toggled', $2, $3::jsonb, $4)",
                    int(row["id"]),
                    changed_by,
                    json.dumps({"old": {"enabled": previous}, "new": {"enabled": next_state}}),
                    reason,
                )
                return await self._fetch_detail_with_conn(conn, updated)
        except FlagNotFoundError:
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to toggle flag: {exc}") from exc

    async def delete_flag(
        self,
        flag_key: str,
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Delete flag for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            dict[str, Any]: Computed result of ``delete_flag``.
        """
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(
                    "UPDATE feature_flags SET enabled = FALSE, deleted_at = NOW() "
                    "WHERE key = $1 AND deleted_at IS NULL RETURNING id, deleted_at",
                    flag_key,
                )
                if row is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                deleted_iso = _iso(row["deleted_at"])
                await conn.execute(
                    "INSERT INTO flag_audit_log (flag_id, action, changed_by, changes, reason) "
                    "VALUES ($1, 'deleted', $2, $3::jsonb, $4)",
                    int(row["id"]),
                    changed_by,
                    json.dumps({"old": {"deleted_at": None}, "new": {"deleted_at": deleted_iso}}),
                    reason,
                )
                return {"key": flag_key, "deleted_at": deleted_iso, "status": "deleted"}
        except FlagNotFoundError:
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to delete flag: {exc}") from exc

    async def replace_targeting_rules(
        self,
        flag_key: str,
        rules: Sequence[Mapping[str, Any]],
        *,
        changed_by: str,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        """Execute replace targeting rules for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            rules: Input value for rules.
            changed_by: Input value for changed by.
            reason: Input value for reason.

        Returns:
            list[dict[str, Any]]: Computed result of ``replace_targeting_rules``.
        """
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                row = await conn.fetchrow(
                    "SELECT id FROM feature_flags WHERE key = $1 AND deleted_at IS NULL FOR UPDATE",
                    flag_key,
                )
                if row is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                flag_id = int(row["id"])
                inserted = await self._replace_rules_tx(conn, flag_id, rules)
                await conn.execute(
                    "INSERT INTO flag_audit_log (flag_id, action, changed_by, changes, reason) "
                    "VALUES ($1, 'targeting_updated', $2, $3::jsonb, $4)",
                    flag_id,
                    changed_by,
                    json.dumps({"new": inserted}),
                    reason,
                )
                return inserted
        except (FlagNotFoundError, ValueError):
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to replace targeting rules: {exc}") from exc

    async def record_evaluation(
        self,
        flag_key: str,
        *,
        user_id: str,
        variant: str | None,
        enabled: bool,
        reason: str,
        timestamp: datetime | None = None,
    ) -> None:
        """Record evaluation for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            user_id: Input value for user id.
            variant: Input value for variant.
            enabled: Input value for enabled.
            reason: Input value for reason.
            timestamp: Input value for timestamp.
        """
        ts = _parse_dt(timestamp) or datetime.now(UTC)
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO flag_evaluations "
                    "(flag_id, user_id, variant, enabled, reason, timestamp) "
                    "SELECT id, $2, $3, $4, $5, $6 FROM feature_flags "
                    "WHERE key = $1 AND deleted_at IS NULL",
                    flag_key,
                    user_id,
                    variant,
                    bool(enabled),
                    reason,
                    ts,
                )
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to record evaluation: {exc}") from exc

    async def get_analytics(
        self,
        flag_key: str,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Retrieve analytics for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            start_date: Input value for start date.
            end_date: Input value for end date.

        Returns:
            dict[str, Any]: Computed result of ``get_analytics``.
        """
        try:
            async with self._pool.acquire() as conn:
                flag = await conn.fetchrow(
                    "SELECT id FROM feature_flags WHERE key = $1 AND deleted_at IS NULL",
                    flag_key,
                )
                if flag is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                params: list[Any] = [int(flag["id"])]
                clauses = ["flag_id = $1"]
                if start_date is not None:
                    params.append(start_date)
                    clauses.append(f"timestamp >= ${len(params)}")
                if end_date is not None:
                    params.append(end_date)
                    clauses.append(f"timestamp <= ${len(params)}")
                where = " AND ".join(clauses)
                summary = await conn.fetchrow(
                    "SELECT COUNT(*)::bigint AS total, "
                    "COUNT(*) FILTER (WHERE enabled = TRUE)::bigint AS enabled_count, "
                    "CASE WHEN COUNT(*) = 0 THEN 0.0 "
                    "ELSE COUNT(*) FILTER (WHERE enabled = TRUE)::double precision / COUNT(*) "
                    f"END AS enabled_rate FROM flag_evaluations WHERE {where}",
                    *params,
                )
                dist_rows = await conn.fetch(
                    "SELECT variant, COUNT(*)::bigint AS count "
                    f"FROM flag_evaluations WHERE {where} GROUP BY variant ORDER BY variant",
                    *params,
                )
                return {
                    "flag_key": flag_key,
                    "total_evaluations": int(summary["total"]) if summary else 0,
                    "enabled_count": int(summary["enabled_count"]) if summary else 0,
                    "enabled_rate": round(float(summary["enabled_rate"]), 6) if summary else 0.0,
                    "variant_distribution": [
                        {"variant": r["variant"], "count": int(r["count"])} for r in dist_rows
                    ],
                }
        except FlagNotFoundError:
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to read analytics: {exc}") from exc

    async def get_audit_log(self, flag_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Retrieve audit log for ``PostgresFlagRepository``.

        Args:
            flag_key: Input value for flag key.
            limit: Input value for limit.

        Returns:
            list[dict[str, Any]]: Computed result of ``get_audit_log``.
        """
        try:
            async with self._pool.acquire() as conn:
                flag = await conn.fetchrow(
                    "SELECT id FROM feature_flags WHERE key = $1",
                    flag_key,
                )
                if flag is None:
                    raise FlagNotFoundError(f"Flag not found: {flag_key}")
                rows = await conn.fetch(
                    "SELECT id, flag_id, action, changed_by, changes, reason, timestamp "
                    "FROM flag_audit_log WHERE flag_id = $1 ORDER BY timestamp DESC, id DESC "
                    "LIMIT $2",
                    int(flag["id"]),
                    max(1, int(limit)),
                )
                return [self._wrap_row(r) for r in rows]
        except FlagNotFoundError:
            raise
        except Exception as exc:
            raise FlagStorageUnavailableError(f"Failed to read audit log: {exc}") from exc

    async def ping(self) -> bool:
        """Execute ping for ``PostgresFlagRepository``.

        Returns:
            bool: Computed result of ``ping``.
        """
        try:
            async with self._pool.acquire() as conn:
                val = await conn.fetchval("SELECT 1")
                return bool(val == 1)
        except Exception:
            return False

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``PostgresFlagRepository``."""
        await self._pool.close()


__all__ = [
    "ALLOWED_RULE_TYPES",
    "FLAG_KEY_PATTERN",
    "FlagAlreadyExistsError",
    "FlagNotFoundError",
    "FlagRepository",
    "FlagStorageUnavailableError",
    "InMemoryFlagRepository",
    "PostgresFlagRepository",
]
