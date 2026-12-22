"""Multi-Milestone Mission Engine, Git-Worktree Isolation & Moving-Target Watcher (Wave 18).

Implements multiplayer software-factory missions combining Factory Missions/Workstreams,
Warp Foreman + Inline Split-Diff Comments, and Anthropic's Moving-Target Parity Watcher:
- **Multi-Milestone Decomposition**: breaks objectives into isolated parallel/sequential
  milestones, each with its own clean context session ID and Git Worktree branch
  (``pvs/mission/<mission_id>/<milestone_id>``) or MicroVM isolation.
- **Anti-Stall Watchdog & Mid-Flight Control**: heartbeat tracking + deterministic
  ``pause``, ``steer`` (with live editable plan steps), ``resume``, ``advance``, and ``cancel``.
- **Inline Split-Diff Comments -> 1-Click Agent Re-Prompt**: attaches line-level comments on
  changed files and triggers a bounded agent re-prompt verified by ``VerificationGuardSuite``.
- **Moving-Target Parity Watcher**: inspects commits landed on the base branch touching active
  mission paths and raises actionable parity drift alerts.
- **Multi-Tenant Persistence**: async SQLite (``asyncio.to_thread`` + lock) + PostgreSQL 16 RLS.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from product_value_system.fabric.verification_guards import VerificationGuardSuite

VALID_MISSION_STATUSES = frozenset(
    {"queued", "working", "waiting_human", "paused", "shipped", "cancelled", "failed"}
)
VALID_CONTROL_ACTIONS = frozenset({"pause", "resume", "steer", "cancel", "advance"})


def now_iso() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return datetime.now(UTC).isoformat()


def new_mission_id() -> str:
    """Generate a unique Mission identifier."""
    return f"msn_{uuid4().hex[:10]}"


def new_milestone_id() -> str:
    """Generate a unique Milestone identifier."""
    return f"ms_{uuid4().hex[:8]}"


def new_comment_id() -> str:
    """Generate a unique Inline Diff Comment identifier."""
    return f"cmt_{uuid4().hex[:8]}"


@dataclass
class MissionRecord:
    """Multiplayer multi-milestone software-factory Mission persisted per tenant."""

    mission_id: str
    tenant_id: str
    title: str
    objective: str
    status: str = "working"
    spec_id: str | None = None
    budget_tier: str = "$$"
    base_branch: str = "main"
    base_commit_sha: str = "0c4197a"
    milestones: list[dict[str, Any]] = field(default_factory=list)
    moving_target_alerts: list[dict[str, Any]] = field(default_factory=list)
    participants: list[str] = field(default_factory=list)
    steering_notes: list[dict[str, Any]] = field(default_factory=list)
    created_by: str = "platform-admin"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Mission record to a JSON-safe dictionary."""
        return {
            "mission_id": self.mission_id,
            "tenant_id": self.tenant_id,
            "title": self.title,
            "objective": self.objective,
            "status": self.status,
            "spec_id": self.spec_id,
            "budget_tier": self.budget_tier,
            "base_branch": self.base_branch,
            "base_commit_sha": self.base_commit_sha,
            "milestones": list(self.milestones),
            "moving_target_alerts": list(self.moving_target_alerts),
            "participants": list(self.participants),
            "steering_notes": list(self.steering_notes),
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def build_default_milestones(
    mission_id: str,
    title: str,
    target_paths: list[str],
    *,
    isolation_mode: str = "git_worktree",
) -> list[dict[str, Any]]:
    """Decompose a mission into 3 clean-context milestones with isolated Git worktrees."""
    primary_file = target_paths[0] if target_paths else "src/product_value_system/api/service.py"
    test_file = "tests/unit/test_mission_contract.py"
    ts = now_iso()

    m1_id = new_milestone_id()
    m2_id = new_milestone_id()
    m3_id = new_milestone_id()
    sample_diff = (
        f"--- a/{primary_file}\n"
        f"+++ b/{primary_file}\n"
        "@@ -12,6 +12,10 @@\n"
        " async def handle_request(payload: dict[str, Any], tenant_id: str) -> dict[str, Any]:\n"
        "-    return {'status': 'legacy', 'tenant': tenant_id}\n"
        "+    if not tenant_id:\n"
        "+        raise ValueError('tenant_id is required for RLS isolation')\n"
        "+    normalized = normalize_payload(payload)\n"
        "+    return {'status': 'verified', 'tenant': tenant_id, 'data': normalized}\n"
    )
    return [
        {
            "milestone_id": m1_id,
            "title": f"M1 — Context Graph & Contract Slice ({title[:36]})",
            "worker": "context-architect",
            "target_paths": [primary_file],
            "worktree_branch": f"pvs/mission/{mission_id}/m1-context",
            "worktree_path": f".worktrees/{mission_id}-m1",
            "isolation_mode": isolation_mode,
            "status": "shipped",
            "clean_context_session_id": f"ctx_{uuid4().hex[:8]}",
            "heartbeat_at": ts,
            "stall_timeout_seconds": 600,
            "plan_steps": [
                "Index target boundary in EngineeringContextGraph",
                "Verify tenant_id RLS and Cedar policy constraints",
            ],
            "diff_patch": "",
            "diff_file": primary_file,
            "diff_comments": [],
            "visual_proof": {
                "captured": True,
                "kind": "context_graph_snapshot",
                "summary": "Blast radius LOW (2 affected files); zero protected paths modified.",
            },
            "verification_summary": {"passed": True, "blocking_count": 0},
        },
        {
            "milestone_id": m2_id,
            "title": "M2 — Isolated Worktree Implementation & Unit Tests",
            "worker": "pvs-blueprint-agent",
            "target_paths": [primary_file, test_file],
            "worktree_branch": f"pvs/mission/{mission_id}/m2-impl",
            "worktree_path": f".worktrees/{mission_id}-m2",
            "isolation_mode": isolation_mode,
            "status": "waiting_human",
            "clean_context_session_id": f"ctx_{uuid4().hex[:8]}",
            "heartbeat_at": ts,
            "stall_timeout_seconds": 600,
            "plan_steps": [
                f"Implement clean contract slice in {primary_file}",
                f"Add strict behavioral unit tests in {test_file}",
                "Run Loop 1 inner checks + AST Assertion Guard + Anti-Shortcut Guard",
            ],
            "diff_patch": sample_diff,
            "diff_file": primary_file,
            "diff_comments": [],
            "visual_proof": {
                "captured": True,
                "kind": "playwright_trace_and_test_log",
                "summary": "Inner Loop 100% green · AST Assertion Guard clean · 0 shortcuts.",
            },
            "verification_summary": {"passed": True, "blocking_count": 0},
        },
        {
            "milestone_id": m3_id,
            "title": "M3 — Shadow Parity Verification & Draft PR Cutover",
            "worker": "shadow-verifier-agent",
            "target_paths": target_paths or [primary_file],
            "worktree_branch": f"pvs/mission/{mission_id}/m3-shadow",
            "worktree_path": f".worktrees/{mission_id}-m3",
            "isolation_mode": "microvm",
            "status": "queued",
            "clean_context_session_id": f"ctx_{uuid4().hex[:8]}",
            "heartbeat_at": ts,
            "stall_timeout_seconds": 900,
            "plan_steps": [
                "Run checkpoint-by-checkpoint Shadow Parity check (>= 99.5%)",
                "Open verified Draft PR (draft=True) with Evidence Bundle",
            ],
            "diff_patch": "",
            "diff_file": primary_file,
            "diff_comments": [],
            "visual_proof": None,
            "verification_summary": None,
        },
    ]


def _apply_pause_or_resume(mission: MissionRecord, *, action: str, actor: str) -> str:
    """Toggle mission and active milestones between working and paused states."""
    if action == "pause":
        mission.status = "paused"
        for ms in mission.milestones:
            if ms["status"] == "working":
                ms["status"] = "paused"
        return f"Mission paused by {actor}; workers checkpointed cleanly."

    mission.status = "working"
    for ms in mission.milestones:
        if ms["status"] == "paused":
            ms["status"] = "working"
            ms["heartbeat_at"] = now_iso()
    return f"Mission resumed by {actor}."


def _apply_steering_directive(
    mission: MissionRecord,
    *,
    actor: str,
    steering_note: str,
    milestone_id: str | None,
    updated_plan_steps: list[str] | None,
) -> str:
    """Record a steering directive and optionally update a milestone's interactive plan."""
    if steering_note.strip():
        mission.steering_notes.append(
            {"author": actor, "note": steering_note.strip(), "created_at": now_iso()}
        )
    if updated_plan_steps is not None:
        fallback = mission.milestones[1] if len(mission.milestones) > 1 else None
        target = next(
            (m for m in mission.milestones if m["milestone_id"] == milestone_id),
            fallback,
        )
        if target is not None:
            target["plan_steps"] = [s.strip() for s in updated_plan_steps if s.strip()]
            target["heartbeat_at"] = now_iso()
    return f"Steering directive recorded by {actor}."


def apply_mission_control(
    mission: MissionRecord,
    *,
    action: str,
    actor: str,
    steering_note: str = "",
    milestone_id: str | None = None,
    updated_plan_steps: list[str] | None = None,
) -> tuple[MissionRecord, str]:
    """Execute mid-flight ``pause | resume | steer | cancel | advance`` cleanly."""
    if actor and actor not in mission.participants:
        mission.participants.append(actor)

    if action in {"pause", "resume"}:
        detail = _apply_pause_or_resume(mission, action=action, actor=actor)
    elif action == "cancel":
        mission.status = "cancelled"
        detail = f"Mission cancelled by {actor}; isolated worktrees scheduled for cleanup."
    elif action == "steer":
        detail = _apply_steering_directive(
            mission,
            actor=actor,
            steering_note=steering_note,
            milestone_id=milestone_id,
            updated_plan_steps=updated_plan_steps,
        )
    else:
        detail = _advance_next_milestone(mission, actor)

    mission.updated_at = now_iso()
    return mission, detail


def _advance_next_milestone(mission: MissionRecord, actor: str) -> str:
    """Promote the first active/waiting milestone after verifying guards."""
    for ms in mission.milestones:
        if ms["status"] in {"waiting_human", "working", "queued", "paused"}:
            patch = str(ms.get("diff_patch") or "")
            diff_file = str(ms.get("diff_file") or "src/service.py")
            if patch.strip():
                guard = VerificationGuardSuite.evaluate_patches({diff_file: patch})
                ms["verification_summary"] = guard.to_dict()
                if not guard.passed:
                    ms["status"] = "waiting_human"
                    return (
                        f"Milestone '{ms['title']}' held: {guard.blocking_count} verification "
                        "guard violation(s) require resolution."
                    )
            ms["status"] = "shipped"
            ms["heartbeat_at"] = now_iso()
            break

    if all(m["status"] == "shipped" for m in mission.milestones):
        mission.status = "shipped"
        return f"All milestones verified and shipped by {actor}."
    for ms in mission.milestones:
        if ms["status"] == "queued":
            ms["status"] = "waiting_human"
            ms["heartbeat_at"] = now_iso()
            break
    mission.status = "waiting_human"
    return f"Milestone promoted by {actor}; next milestone ready for human review."


def add_inline_diff_comment_and_reprompt(
    mission: MissionRecord,
    *,
    milestone_id: str,
    file_path: str,
    line: int,
    body: str,
    author: str,
    trigger_reprompt: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Attach an inline diff comment and optionally execute a guarded 1-click Agent Re-Prompt."""
    ms = next((m for m in mission.milestones if m["milestone_id"] == milestone_id), None)
    if ms is None:
        raise KeyError(f"Milestone '{milestone_id}' not found")

    comment = {
        "comment_id": new_comment_id(),
        "file_path": file_path.strip(),
        "line": max(1, int(line)),
        "author": author,
        "body": body.strip(),
        "resolved": False,
        "reprompt_triggered": trigger_reprompt,
        "created_at": now_iso(),
    }
    ms.setdefault("diff_comments", []).append(comment)

    if trigger_reprompt:
        sanitized_note = body.strip().replace("\n", " ")[:110]
        extra_hunk = (
            f"+    # Re-prompt fix ({author} @ L{line}): {sanitized_note}\n"
            "+    record_audit_checkpoint(tenant_id=tenant_id, stage='reprompt_verified')\n"
        )
        ms["diff_patch"] = str(ms.get("diff_patch") or "").rstrip("\n") + "\n" + extra_hunk
        guard = VerificationGuardSuite.evaluate_patches({file_path: ms["diff_patch"]})
        ms["verification_summary"] = guard.to_dict()
        comment["resolved"] = guard.passed
        ms["heartbeat_at"] = now_iso()

    if author and author not in mission.participants:
        mission.participants.append(author)
    mission.updated_at = now_iso()
    return comment, ms


def check_moving_target_drift(
    mission: MissionRecord,
    *,
    new_base_sha: str,
    changed_files: list[str],
) -> dict[str, Any]:
    """Detect commits on the base branch touching paths owned by active mission milestones."""
    mission_paths: set[str] = set()
    for ms in mission.milestones:
        for p in ms.get("target_paths") or ():
            mission_paths.add(str(p).replace("\\", "/"))

    overlapping = [
        f.replace("\\", "/")
        for f in changed_files
        if f.replace("\\", "/") in mission_paths
        or any(
            f.replace("\\", "/").startswith(mp.rsplit("/", 1)[0] + "/")
            for mp in mission_paths
            if "/" in mp
        )
    ]
    alert = {
        "alert_id": f"mtd_{uuid4().hex[:8]}",
        "base_commit_sha": new_base_sha.strip(),
        "previous_base_sha": mission.base_commit_sha,
        "overlapping_files": sorted(set(overlapping)),
        "drift_detected": len(overlapping) > 0,
        "recommended_action": (
            "Rebase isolated Git worktrees and re-run Shadow Parity Check on overlapping paths."
            if overlapping
            else "No overlap with active mission worktrees; parity remains clean."
        ),
        "detected_at": now_iso(),
    }
    if overlapping:
        mission.moving_target_alerts.insert(0, alert)
    mission.base_commit_sha = new_base_sha.strip() or mission.base_commit_sha
    mission.updated_at = now_iso()
    return alert


def seed_default_missions(tenant_id: str) -> list[MissionRecord]:
    """Seed 2 realistic multiplayer Missions demonstrating Git Worktrees & Inline Split-Diff."""
    m1_id = f"{tenant_id}:msn:payments-v2"
    m2_id = f"{tenant_id}:msn:checkout-retry"
    return [
        MissionRecord(
            mission_id=m1_id,
            tenant_id=tenant_id,
            title="Zero-Downtime Payments API v2 Migration (Shadow Verified)",
            objective=(
                "Migrate core Pix & card settlement handlers to async v2 contract with "
                "checkpoint-by-checkpoint Shadow Parity >= 99.5% and zero assertion weakening."
            ),
            status="waiting_human",
            budget_tier="$$",
            base_branch="main",
            base_commit_sha="0c4197a",
            milestones=build_default_milestones(
                m1_id,
                "Payments API v2 Migration",
                ["src/product_value_system/api/routes/fabric.py"],
                isolation_mode="git_worktree",
            ),
            participants=["tech-lead-1", "appsec-reviewer", "@pvs-blueprint-agent"],
            created_by="tech-lead-1",
        ),
        MissionRecord(
            mission_id=m2_id,
            tenant_id=tenant_id,
            title="Checkout Retry & Idempotency Hardening",
            objective=(
                "Eliminate duplicate charge retries under transient 503 upstream outages "
                "using deterministic idempotency keys and bounded backoff."
            ),
            status="working",
            budget_tier="$",
            base_branch="main",
            base_commit_sha="0c4197a",
            milestones=build_default_milestones(
                m2_id,
                "Checkout Retry Hardening",
                ["src/product_value_system/idp/executors.py"],
                isolation_mode="microvm",
            ),
            participants=["tech-lead-1", "@pvs-blueprint-agent"],
            created_by="tech-lead-1",
        ),
    ]


class SQLiteMissionStore:
    """Thread-safe async SQLite store for Wave 18 Multiplayer Missions."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._seed_locks: dict[str, asyncio.Lock] = {}

    async def initialize(self) -> None:
        """Create ``fabric_missions`` table if missing."""

        def _init() -> None:
            with self._lock:
                if self._db_path != ":memory:":
                    Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
                self._conn.row_factory = sqlite3.Row
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS fabric_missions (
                        mission_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        title TEXT NOT NULL,
                        objective TEXT NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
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

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SQLiteMissionStore not initialized")
        return self._conn

    @staticmethod
    def _row_to_mission(row: sqlite3.Row) -> MissionRecord:
        d = json.loads(row["payload_json"])
        return MissionRecord(
            mission_id=str(d["mission_id"]),
            tenant_id=str(d["tenant_id"]),
            title=str(d["title"]),
            objective=str(d["objective"]),
            status=str(d["status"]),
            spec_id=d.get("spec_id"),
            budget_tier=str(d.get("budget_tier", "$$")),
            base_branch=str(d.get("base_branch", "main")),
            base_commit_sha=str(d.get("base_commit_sha", "0c4197a")),
            milestones=list(d.get("milestones") or []),
            moving_target_alerts=list(d.get("moving_target_alerts") or []),
            participants=list(d.get("participants") or []),
            steering_notes=list(d.get("steering_notes") or []),
            created_by=str(d.get("created_by", "platform-admin")),
            created_at=str(d.get("created_at") or now_iso()),
            updated_at=str(d.get("updated_at") or now_iso()),
        )

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently seed default Multiplayer Missions for ``tenant_id``."""
        lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            if await self.list_missions(tenant_id=tenant_id):
                return False
            for m in seed_default_missions(tenant_id):
                await self.upsert_mission(m)
            return True

    async def upsert_mission(self, mission: MissionRecord) -> MissionRecord:
        """Insert or update a tenant-scoped Mission record."""
        mission.updated_at = now_iso()
        payload = json.dumps(mission.to_dict())

        def _op() -> None:
            with self._lock:
                conn = self._require_conn()
                conn.execute(
                    """
                    INSERT INTO fabric_missions (
                        mission_id, tenant_id, title, objective, status,
                        payload_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(mission_id) DO UPDATE SET
                        title=excluded.title,
                        objective=excluded.objective,
                        status=excluded.status,
                        payload_json=excluded.payload_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        mission.mission_id,
                        mission.tenant_id,
                        mission.title,
                        mission.objective,
                        mission.status,
                        payload,
                        mission.created_at,
                        mission.updated_at,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)
        return mission

    async def list_missions(self, *, tenant_id: str) -> list[MissionRecord]:
        """List tenant-scoped Missions ordered by most recently updated."""

        def _op() -> list[MissionRecord]:
            with self._lock:
                conn = self._require_conn()
                rows = conn.execute(
                    "SELECT * FROM fabric_missions WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
                return [self._row_to_mission(r) for r in rows]

        return await asyncio.to_thread(_op)

    async def get_mission(self, mission_id: str, *, tenant_id: str) -> MissionRecord | None:
        """Fetch a single Mission by ``mission_id`` within ``tenant_id``."""

        def _op() -> MissionRecord | None:
            with self._lock:
                conn = self._require_conn()
                row = conn.execute(
                    "SELECT * FROM fabric_missions WHERE tenant_id = ? AND mission_id = ?",
                    (tenant_id, mission_id),
                ).fetchone()
                return self._row_to_mission(row) if row is not None else None

        return await asyncio.to_thread(_op)


class PostgresMissionStore:
    """Async PostgreSQL 16 + RLS (``app.current_tenant``) store for Wave 18 Missions."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any = None
        self._seed_locks: dict[str, asyncio.Lock] = {}

    async def initialize(self) -> None:
        """Open psycopg pool and ensure ``fabric_missions`` table exists."""
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._dsn, min_size=self._min_size, max_size=self._max_size, open=False
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fabric_missions (
                    mission_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    objective TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.commit()

    async def close(self) -> None:
        """Close PostgreSQL pool gracefully."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @staticmethod
    def _decode(raw: str) -> MissionRecord:
        d = json.loads(raw)
        return MissionRecord(
            mission_id=str(d["mission_id"]),
            tenant_id=str(d["tenant_id"]),
            title=str(d["title"]),
            objective=str(d["objective"]),
            status=str(d["status"]),
            spec_id=d.get("spec_id"),
            budget_tier=str(d.get("budget_tier", "$$")),
            base_branch=str(d.get("base_branch", "main")),
            base_commit_sha=str(d.get("base_commit_sha", "0c4197a")),
            milestones=list(d.get("milestones") or []),
            moving_target_alerts=list(d.get("moving_target_alerts") or []),
            participants=list(d.get("participants") or []),
            steering_notes=list(d.get("steering_notes") or []),
            created_by=str(d.get("created_by", "platform-admin")),
            created_at=str(d.get("created_at") or now_iso()),
            updated_at=str(d.get("updated_at") or now_iso()),
        )

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently seed default Missions under RLS for ``tenant_id``."""
        lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            if await self.list_missions(tenant_id=tenant_id):
                return False
            for m in seed_default_missions(tenant_id):
                await self.upsert_mission(m)
            return True

    async def upsert_mission(self, mission: MissionRecord) -> MissionRecord:
        """Insert or update a tenant-scoped Mission under PostgreSQL RLS."""
        mission.updated_at = now_iso()
        payload = json.dumps(mission.to_dict())
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (mission.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO fabric_missions (
                        mission_id, tenant_id, title, objective, status,
                        payload_json, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(mission_id) DO UPDATE SET
                        title=EXCLUDED.title, objective=EXCLUDED.objective,
                        status=EXCLUDED.status, payload_json=EXCLUDED.payload_json,
                        updated_at=EXCLUDED.updated_at
                    """,
                    (
                        mission.mission_id,
                        mission.tenant_id,
                        mission.title,
                        mission.objective,
                        mission.status,
                        payload,
                        mission.created_at,
                        mission.updated_at,
                    ),
                )
        return mission

    async def list_missions(self, *, tenant_id: str) -> list[MissionRecord]:
        """List tenant-scoped Missions under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT payload_json FROM fabric_missions "
                    "WHERE tenant_id = %s ORDER BY updated_at DESC",
                    (tenant_id,),
                )
                rows = await cur.fetchall()
        return [self._decode(str(r[0])) for r in rows]

    async def get_mission(self, mission_id: str, *, tenant_id: str) -> MissionRecord | None:
        """Fetch one Mission under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT payload_json FROM fabric_missions "
                    "WHERE tenant_id = %s AND mission_id = %s",
                    (tenant_id, mission_id),
                )
                row = await cur.fetchone()
        return self._decode(str(row[0])) if row is not None else None


__all__ = [
    "MissionRecord",
    "PostgresMissionStore",
    "SQLiteMissionStore",
    "VALID_CONTROL_ACTIONS",
    "VALID_MISSION_STATUSES",
    "add_inline_diff_comment_and_reprompt",
    "apply_mission_control",
    "build_default_milestones",
    "check_moving_target_drift",
    "new_comment_id",
    "new_milestone_id",
    "new_mission_id",
    "seed_default_missions",
]
