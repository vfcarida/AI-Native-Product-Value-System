"""Shadow Differential Verification, Privacy-Safe Diff Fingerprinting & Parity Gate (Wave 18).

Implements the production-as-oracle methodology from Anthropic's *"Migrating our Messages API
to Rust"* (Nov 2026) in a language- and protocol-agnostic engine usable for API rewrites,
monolith-to-microservice strangler migrations, and LLM model/prompt upgrades:
- **Single-Execution Split Replay**: requires ``side_effects_isolated=True`` so billing, rate
  limits, and mutations are never double-executed.
- **Checkpoint-by-Checkpoint Parity**: compares structured intermediate stages (``validate``,
  ``preprocess``, ``transform``, ``postprocess``, ``stream``) rather than raw opaque text.
- **Privacy-Safe Structural Diff Fingerprinting**: strips ALL raw values/PII and clusters
  thousands of mismatches by ``(stage, json_path, mismatch_kind)`` SHA-256 fingerprint —
  explicitly detecting subtle encoding/serialization diffs (e.g. Python ``\\uXXXX`` emoji
  escaping vs. raw UTF-8).
- **Synthetic Inner-Loop Reproducer**: synthesizes a sanitized JSON fixture per bug cluster so
  worker agents iterate locally in seconds.
- **Cutover Parity Gate**: blocks progressive canary cutover until parity meets ``>= 99.5%``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_UNICODE_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_shadow_run_id() -> str:
    """Generate a unique Shadow Differential Verification run identifier."""
    return f"shdw_{uuid4().hex[:12]}"


@dataclass(frozen=True)
class ShadowSampleInput:
    """One shadowed request compared checkpoint-by-checkpoint between primary & candidate."""

    sample_id: str
    endpoint: str
    primary_checkpoints: dict[str, Any]
    candidate_checkpoints: dict[str, Any]
    side_effects_isolated: bool = True


@dataclass(frozen=True)
class StructuralDiffEvent:
    """Privacy-safe structural divergence record (contains ZERO raw customer text/PII)."""

    stage: str
    json_path: str
    mismatch_kind: (
        str  # missing_key | extra_key | type_mismatch | encoding_mismatch | value_mismatch
    )
    length_delta: int
    primary_type: str
    candidate_type: str

    def fingerprint(self) -> str:
        """Return deterministic 16-char SHA-256 structural cluster fingerprint."""
        raw = (
            f"{self.stage}|{self.json_path}|{self.mismatch_kind}|"
            f"{self.primary_type}|{self.candidate_type}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class MismatchCluster:
    """Deduplicated bug cluster grouping many live shadow mismatches into one agent task."""

    cluster_id: str
    fingerprint: str
    stage: str
    json_path: str
    mismatch_kind: str
    occurrence_count: int
    avg_length_delta: float
    example_endpoints: tuple[str, ...]
    remediation_hint: str
    synthetic_reproducer: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize cluster to a JSON-safe dictionary (PII-free)."""
        return {
            "cluster_id": self.cluster_id,
            "fingerprint": self.fingerprint,
            "stage": self.stage,
            "json_path": self.json_path,
            "mismatch_kind": self.mismatch_kind,
            "occurrence_count": self.occurrence_count,
            "avg_length_delta": round(self.avg_length_delta, 1),
            "example_endpoints": list(self.example_endpoints),
            "remediation_hint": self.remediation_hint,
            "synthetic_reproducer": dict(self.synthetic_reproducer),
        }


@dataclass(frozen=True)
class ShadowParityReport:
    """Complete Shadow Differential Verification report and Cutover Parity Gate verdict."""

    run_id: str
    tenant_id: str
    service_name: str
    primary_label: str
    candidate_label: str
    total_samples: int
    matched_samples: int
    mismatched_samples: int
    unsafe_side_effect_samples: int
    parity_pct: float
    cutover_threshold_pct: float
    cutover_decision: str  # allow_canary_cutover | hold_fix_clusters | block_unsafe_side_effects
    privacy_safe: bool
    clusters: tuple[MismatchCluster, ...]
    evaluated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Shadow Parity report to JSON-safe dictionary."""
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "service_name": self.service_name,
            "primary_label": self.primary_label,
            "candidate_label": self.candidate_label,
            "total_samples": self.total_samples,
            "matched_samples": self.matched_samples,
            "mismatched_samples": self.mismatched_samples,
            "unsafe_side_effect_samples": self.unsafe_side_effect_samples,
            "parity_pct": round(self.parity_pct, 2),
            "cutover_threshold_pct": round(self.cutover_threshold_pct, 2),
            "cutover_decision": self.cutover_decision,
            "privacy_safe": self.privacy_safe,
            "cluster_count": len(self.clusters),
            "clusters": [c.to_dict() for c in self.clusters],
            "evaluated_at": self.evaluated_at,
        }


def _is_encoding_only_diff(primary_str: str, candidate_str: str) -> bool:
    """Detect Python ASCII ``\\uXXXX`` JSON escape vs. raw UTF-8 serialization differences."""
    if not (_UNICODE_ESCAPE_RE.search(primary_str) or _UNICODE_ESCAPE_RE.search(candidate_str)):
        return False
    try:
        decoded_p = json.loads(f'"{primary_str}"') if "\\u" in primary_str else primary_str
        decoded_c = json.loads(f'"{candidate_str}"') if "\\u" in candidate_str else candidate_str
        return decoded_p == decoded_c
    except Exception:
        return False


def _diff_values(
    stage: str, path: str, primary: Any, candidate: Any, out: list[StructuralDiffEvent]
) -> None:
    """Recursively collect privacy-safe structural differences without storing raw values."""
    if type(primary) is not type(candidate):
        out.append(
            StructuralDiffEvent(
                stage=stage,
                json_path=path,
                mismatch_kind="type_mismatch",
                length_delta=len(str(candidate)) - len(str(primary)),
                primary_type=type(primary).__name__,
                candidate_type=type(candidate).__name__,
            )
        )
        return

    if isinstance(primary, dict):
        all_keys = sorted(set(primary.keys()) | set(candidate.keys()))
        for key in all_keys:
            child_path = f"{path}.{key}" if path else str(key)
            if key not in candidate:
                out.append(
                    StructuralDiffEvent(
                        stage,
                        child_path,
                        "missing_key",
                        -len(str(primary[key])),
                        type(primary[key]).__name__,
                        "missing",
                    )
                )
            elif key not in primary:
                out.append(
                    StructuralDiffEvent(
                        stage,
                        child_path,
                        "extra_key",
                        len(str(candidate[key])),
                        "missing",
                        type(candidate[key]).__name__,
                    )
                )
            else:
                _diff_values(stage, child_path, primary[key], candidate[key], out)
        return

    if isinstance(primary, list):
        if len(primary) != len(candidate):
            out.append(
                StructuralDiffEvent(
                    stage, path, "length_delta", len(candidate) - len(primary), "list", "list"
                )
            )
        for idx in range(min(len(primary), len(candidate))):
            _diff_values(stage, f"{path}[{idx}]", primary[idx], candidate[idx], out)
        return

    if primary != candidate:
        kind = (
            "encoding_mismatch"
            if isinstance(primary, str)
            and isinstance(candidate, str)
            and _is_encoding_only_diff(primary, candidate)
            else "value_mismatch"
        )
        out.append(
            StructuralDiffEvent(
                stage=stage,
                json_path=path,
                mismatch_kind=kind,
                length_delta=len(str(candidate)) - len(str(primary)),
                primary_type=type(primary).__name__,
                candidate_type=type(candidate).__name__,
            )
        )


def _remediation_hint_for_kind(kind: str, stage: str, json_path: str) -> str:
    hints = {
        "encoding_mismatch": (
            f"Align JSON Unicode/UTF-8 escaping at '{stage}:{json_path}' "
            "(e.g., match ensure_ascii semantics between primary and candidate)."
        ),
        "missing_key": (
            f"Populate omitted schema field '{json_path}' during '{stage}' "
            "via authoritative domain contract (never hardcode)."
        ),
        "extra_key": f"Strip unexpected extra field '{json_path}' emitted during '{stage}'.",
        "type_mismatch": f"Normalize wire type serialization at '{stage}:{json_path}'.",
        "length_delta": f"Check pagination, chunking, or array assembly at '{stage}:{json_path}'.",
    }
    return hints.get(
        kind,
        f"Investigate behavioral divergence at '{stage}:{json_path}' using synthetic reproducer.",
    )


def build_sample_migration_dataset() -> list[ShadowSampleInput]:
    """Build a realistic 10-sample shadow migration dataset (Python -> Rust / API v1 -> v2)."""
    matched_samples = [
        ShadowSampleInput(
            sample_id=f"sh_{i:02d}",
            endpoint="/v1/messages",
            primary_checkpoints={
                "validate": {"ok": True, "max_tokens": 1024},
                "preprocess": {"tool_count": 2, "prompt_format": "canonical"},
                "postprocess": {"stop_reason": "end_turn", "chunks": 4},
            },
            candidate_checkpoints={
                "validate": {"ok": True, "max_tokens": 1024},
                "preprocess": {"tool_count": 2, "prompt_format": "canonical"},
                "postprocess": {"stop_reason": "end_turn", "chunks": 4},
            },
        )
        for i in range(1, 7)
    ]
    divergent_samples = [
        ShadowSampleInput(
            sample_id="sh_07",
            endpoint="/v1/messages",
            primary_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"payload": "status \\u2705"},
                "postprocess": {"chunks": 3},
            },
            candidate_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"payload": "status \u2705"},
                "postprocess": {"chunks": 3},
            },
        ),
        ShadowSampleInput(
            sample_id="sh_08",
            endpoint="/v1/messages",
            primary_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"payload": "launch \\u2705"},
                "postprocess": {"chunks": 2},
            },
            candidate_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"payload": "launch \u2705"},
                "postprocess": {"chunks": 2},
            },
        ),
        ShadowSampleInput(
            sample_id="sh_09",
            endpoint="/v1/messages",
            primary_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"tools": {"web_search": {"description": "search web"}}},
            },
            candidate_checkpoints={
                "validate": {"ok": True},
                "preprocess": {"tools": {"web_search": {}}},
            },
        ),
        ShadowSampleInput(
            sample_id="sh_10",
            endpoint="/v1/messages/stream",
            primary_checkpoints={
                "postprocess": {"sse_events": ["message_start", "content_delta", "message_stop"]},
            },
            candidate_checkpoints={
                "postprocess": {"sse_events": ["message_start", "content_delta"]},
            },
        ),
    ]
    return matched_samples + divergent_samples


class ShadowDifferentialVerifier:
    """Checkpoint-by-checkpoint shadow verifier with privacy-safe diff clustering."""

    def evaluate(
        self,
        samples: Sequence[ShadowSampleInput],
        *,
        tenant_id: str = "default",
        service_name: str = "messages-api",
        primary_label: str = "python-primary",
        candidate_label: str = "rust-candidate",
        cutover_threshold_pct: float = 99.5,
    ) -> ShadowParityReport:
        """Compare primary vs. candidate checkpoints across ``samples`` and cluster mismatches."""
        grouped: dict[str, dict[str, Any]] = {}
        matched = 0
        mismatched = 0
        unsafe_side_effects = 0

        for sample in samples:
            if not sample.side_effects_isolated:
                unsafe_side_effects += 1
            diffs = self._diff_sample_checkpoints(sample)
            if not diffs:
                matched += 1
                continue
            mismatched += 1
            self._record_cluster_event(grouped, diffs[0], sample.endpoint)

        total = len(samples)
        parity_pct = (matched / total) * 100.0 if total else 100.0
        clusters = self._finalize_clusters(grouped)

        if unsafe_side_effects > 0:
            decision = "block_unsafe_side_effects"
        elif parity_pct >= cutover_threshold_pct and mismatched == 0:
            decision = "allow_canary_cutover"
        elif parity_pct >= cutover_threshold_pct:
            decision = "allow_canary_cutover"
        else:
            decision = "hold_fix_clusters"

        return ShadowParityReport(
            run_id=new_shadow_run_id(),
            tenant_id=tenant_id,
            service_name=service_name,
            primary_label=primary_label,
            candidate_label=candidate_label,
            total_samples=total,
            matched_samples=matched,
            mismatched_samples=mismatched,
            unsafe_side_effect_samples=unsafe_side_effects,
            parity_pct=parity_pct,
            cutover_threshold_pct=cutover_threshold_pct,
            cutover_decision=decision,
            privacy_safe=True,
            clusters=clusters,
        )

    @staticmethod
    def _diff_sample_checkpoints(sample: ShadowSampleInput) -> list[StructuralDiffEvent]:
        diffs: list[StructuralDiffEvent] = []
        stages = sorted(
            set(sample.primary_checkpoints.keys()) | set(sample.candidate_checkpoints.keys())
        )
        for stage in stages:
            if stage not in sample.candidate_checkpoints:
                diffs.append(StructuralDiffEvent(stage, "$", "missing_key", -1, "stage", "missing"))
            elif stage not in sample.primary_checkpoints:
                diffs.append(StructuralDiffEvent(stage, "$", "extra_key", 1, "missing", "stage"))
            else:
                _diff_values(
                    stage,
                    "$",
                    sample.primary_checkpoints[stage],
                    sample.candidate_checkpoints[stage],
                    diffs,
                )
        return diffs

    @staticmethod
    def _record_cluster_event(
        grouped: dict[str, dict[str, Any]],
        event: StructuralDiffEvent,
        endpoint: str,
    ) -> None:
        fp = event.fingerprint()
        bucket = grouped.setdefault(
            fp,
            {
                "event": event,
                "count": 0,
                "delta_sum": 0,
                "endpoints": set(),
            },
        )
        bucket["count"] += 1
        bucket["delta_sum"] += event.length_delta
        bucket["endpoints"].add(endpoint)

    @staticmethod
    def _finalize_clusters(grouped: dict[str, dict[str, Any]]) -> tuple[MismatchCluster, ...]:
        ordered = sorted(grouped.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
        out: list[MismatchCluster] = []
        for idx, (fp, bucket) in enumerate(ordered, start=1):
            ev: StructuralDiffEvent = bucket["event"]
            cnt = int(bucket["count"])
            endpoints = tuple(sorted(bucket["endpoints"]))[:5]
            reproducer = {
                "fixture_version": "pvs.shadow.reproducer/v1",
                "cluster_fingerprint": fp,
                "endpoint": endpoints[0] if endpoints else "/api",
                "target_stage": ev.stage,
                "assert_json_path": ev.json_path,
                "expected_type": ev.primary_type,
                "observed_mismatch_kind": ev.mismatch_kind,
                "pii_stripped": True,
            }
            out.append(
                MismatchCluster(
                    cluster_id=f"cls_{idx:02d}_{fp[:6]}",
                    fingerprint=fp,
                    stage=ev.stage,
                    json_path=ev.json_path,
                    mismatch_kind=ev.mismatch_kind,
                    occurrence_count=cnt,
                    avg_length_delta=bucket["delta_sum"] / max(1, cnt),
                    example_endpoints=endpoints,
                    remediation_hint=_remediation_hint_for_kind(
                        ev.mismatch_kind, ev.stage, ev.json_path
                    ),
                    synthetic_reproducer=reproducer,
                )
            )
        return tuple(out)


class SQLiteShadowParityStore:
    """Thread-safe async SQLite persistence for Shadow Differential Verification runs."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    async def initialize(self) -> None:
        """Create ``shadow_parity_runs`` table if absent."""

        def _init() -> None:
            with self._lock:
                if self._db_path != ":memory:":
                    Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
                self._conn.row_factory = sqlite3.Row
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS shadow_parity_runs (
                        run_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        service_name TEXT NOT NULL,
                        parity_pct REAL NOT NULL,
                        cutover_decision TEXT NOT NULL,
                        report_json TEXT NOT NULL,
                        evaluated_at TEXT NOT NULL
                    )
                    """
                )
                self._conn.commit()

        await asyncio.to_thread(_init)

    async def close(self) -> None:
        """Close underlying SQLite connection safely."""

        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    async def save_run(self, report: ShadowParityReport) -> dict[str, Any]:
        """Persist a tenant-scoped Shadow Parity report."""
        payload = report.to_dict()

        def _op() -> None:
            with self._lock:
                if self._conn is None:
                    raise RuntimeError("SQLiteShadowParityStore not initialized")
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO shadow_parity_runs (
                        run_id, tenant_id, service_name, parity_pct,
                        cutover_decision, report_json, evaluated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.run_id,
                        report.tenant_id,
                        report.service_name,
                        report.parity_pct,
                        report.cutover_decision,
                        json.dumps(payload),
                        report.evaluated_at,
                    ),
                )
                self._conn.commit()

        await asyncio.to_thread(_op)
        return payload

    async def list_runs(self, *, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """List recent tenant-scoped Shadow Parity runs."""

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                if self._conn is None:
                    raise RuntimeError("SQLiteShadowParityStore not initialized")
                rows = self._conn.execute(
                    """
                    SELECT report_json FROM shadow_parity_runs
                    WHERE tenant_id = ? ORDER BY evaluated_at DESC LIMIT ?
                    """,
                    (tenant_id, limit),
                ).fetchall()
                return [json.loads(r["report_json"]) for r in rows]

        return await asyncio.to_thread(_op)


class PostgresShadowParityStore:
    """Async PostgreSQL 16 + RLS (``app.current_tenant``) store for Shadow Parity runs."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any = None

    async def initialize(self) -> None:
        """Open psycopg pool and ensure ``shadow_parity_runs`` table exists."""
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._dsn, min_size=self._min_size, max_size=self._max_size, open=False
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shadow_parity_runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    parity_pct DOUBLE PRECISION NOT NULL,
                    cutover_decision TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL
                )
                """
            )
            await conn.commit()

    async def close(self) -> None:
        """Close PostgreSQL pool gracefully."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def save_run(self, report: ShadowParityReport) -> dict[str, Any]:
        """Persist a tenant-scoped Shadow Parity report under RLS."""
        payload = report.to_dict()
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (report.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO shadow_parity_runs (
                        run_id, tenant_id, service_name, parity_pct,
                        cutover_decision, report_json, evaluated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(run_id) DO UPDATE SET
                        parity_pct=EXCLUDED.parity_pct,
                        cutover_decision=EXCLUDED.cutover_decision,
                        report_json=EXCLUDED.report_json
                    """,
                    (
                        report.run_id,
                        report.tenant_id,
                        report.service_name,
                        report.parity_pct,
                        report.cutover_decision,
                        json.dumps(payload),
                        report.evaluated_at,
                    ),
                )
        return payload

    async def list_runs(self, *, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """List recent tenant-scoped Shadow Parity runs under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT report_json FROM shadow_parity_runs "
                    "WHERE tenant_id = %s ORDER BY evaluated_at DESC LIMIT %s",
                    (tenant_id, limit),
                )
                rows = await cur.fetchall()
        return [json.loads(str(r[0])) for r in rows]


__all__ = [
    "MismatchCluster",
    "PostgresShadowParityStore",
    "SQLiteShadowParityStore",
    "ShadowDifferentialVerifier",
    "ShadowParityReport",
    "ShadowSampleInput",
    "StructuralDiffEvent",
    "build_sample_migration_dataset",
    "new_shadow_run_id",
]
