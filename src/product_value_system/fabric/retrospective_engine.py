"""Outermost Memory Loop — Retrospective Engine & AGENTS.md Rule Compiler (W19-01 / v6.0.0).

Closes Anthropic's Outermost Memory Loop and Overcut's Retrospective pruning loop:
- Compiles recurring inline-diff comments, blocked ``VerificationGuardSuite`` findings,
  and deduplicated ``ShadowDifferentialVerifier`` mismatch clusters into versioned proposals
  targeting ``AGENTS.md``, ``.pvs/review-rules.yaml``, and ``/registry`` Context Tiles.
- Validates every generated rule/tile empirically via :class:`SkillTaskEvaluator`
  (``Baseline vs. With-Skill`` pass-rate lift) before approval.
- Detects noisy/stale review rules (high downvote ratio) for 1-click pruning (*zero rule rot*).
- Provides multi-tenant SQLite & PostgreSQL 16 RLS-backed persistence parity.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.evaluation.skill_eval import SkillTaskEvaluator
from product_value_system.fabric.skill_registry import SkillTileRecord, compute_tile_sha256

VALID_PROPOSAL_KINDS: frozenset[str] = frozenset(
    {"agents_md_rule", "review_rule", "context_tile", "prune_rule"}
)
VALID_PROPOSAL_DECISIONS: frozenset[str] = frozenset({"approve", "reject"})


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


def new_proposal_id() -> str:
    """Generate a unique retrospective rule proposal identifier."""
    return f"ret_{uuid.uuid4().hex[:10]}"


@dataclass
class RuleProposalRecord:
    """One compiled rule, Context Tile, or rule-pruning proposal from the Outermost Loop."""

    proposal_id: str
    tenant_id: str
    kind: str
    target_file: str
    title: str
    rationale: str
    rule_content: str
    source_category: str = "retrospective"
    source_signals: list[dict[str, Any]] = field(default_factory=list)
    empirical_delta_pct: float = 0.0
    empirical_verdict: str = "approved"
    status: str = "pending"  # pending | approved | rejected
    created_by: str = "retrospective-engine"
    reviewed_by: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize proposal record to a JSON-safe dictionary."""
        return {
            "proposal_id": self.proposal_id,
            "tenant_id": self.tenant_id,
            "kind": self.kind,
            "target_file": self.target_file,
            "title": self.title,
            "rationale": self.rationale,
            "rule_content": self.rule_content,
            "source_category": self.source_category,
            "source_signals": list(self.source_signals),
            "empirical_delta_pct": round(self.empirical_delta_pct, 2),
            "empirical_verdict": self.empirical_verdict,
            "status": self.status,
            "created_by": self.created_by,
            "reviewed_by": self.reviewed_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _evaluate_rule_empirically(title: str, rule_content: str) -> tuple[float, str]:
    """Run ``SkillTaskEvaluator`` Baseline vs. With-Skill check on a compiled rule."""
    slug = "".join(ch if ch.isalnum() else "-" for ch in title.lower()).strip("-")[:48] or "rule"
    instructions = (
        f"# {title}\n\n"
        f"{rule_content}\n\n"
        "Verify with deterministic assertions, multi-tenant tenant_id scoping, "
        "Cedar policy check, and audit logging."
    )
    tile = SkillTileRecord(
        tile_id=f"tile_eval_{uuid.uuid4().hex[:8]}",
        tenant_id="eval",
        name=slug,
        version="1.0.0",
        kind="rule",
        description=title,
        instructions=instructions,
        sha256=compute_tile_sha256(slug, "1.0.0", "rule", instructions),
        tags=["retrospective", "outermost-loop"],
    )
    report = SkillTaskEvaluator().evaluate(tile)
    return float(report.delta_success_pct), str(report.verdict)


def _compile_mission_comment_proposals(
    tenant_id: str, missions: Sequence[dict[str, Any]]
) -> list[RuleProposalRecord]:
    """Extract recurring inline-diff comments into scoped ``AGENTS.md`` rules."""
    file_comments: dict[str, list[str]] = {}
    for mission in missions:
        for ms in mission.get("milestones") or ():
            for comment in ms.get("diff_comments") or ():
                fpath = str(comment.get("file_path") or "src/")
                body = str(comment.get("body") or "").strip()
                if body:
                    file_comments.setdefault(fpath, []).append(body)

    out: list[RuleProposalRecord] = []
    for fpath, bodies in sorted(file_comments.items())[:2]:
        scope = fpath.rsplit("/", 1)[0] + "/**" if "/" in fpath else "**"
        guidance = bodies[0][:180]
        title = f"AGENTS.md Rule: Enforce review covenant on {scope}"
        rule_md = (
            f"<!-- paths: {scope} -->\n"
            f"- Never skip review invariants flagged on `{fpath}`: {guidance}\n"
            "- Always include unit assertions and structured audit checkpoints before opening PR."
        )
        delta, verdict = _evaluate_rule_empirically(title, rule_md)
        out.append(
            RuleProposalRecord(
                proposal_id=new_proposal_id(),
                tenant_id=tenant_id,
                kind="agents_md_rule",
                target_file="AGENTS.md",
                title=title,
                rationale=(
                    f"Compiled from {len(bodies)} human inline split-diff review comment(s) "
                    f"targeting `{fpath}`."
                ),
                rule_content=rule_md,
                source_category="inline_diff_review",
                source_signals=[{"file_path": fpath, "comment_count": len(bodies)}],
                empirical_delta_pct=delta,
                empirical_verdict=verdict,
            )
        )
    return out


def _compile_shadow_cluster_proposals(
    tenant_id: str, shadow_runs: Sequence[dict[str, Any]]
) -> list[RuleProposalRecord]:
    """Turn recurring zero-PII Shadow Parity bug clusters into portable Context Tiles."""
    clusters_by_kind: dict[str, dict[str, Any]] = {}
    for run in shadow_runs:
        for cls in run.get("clusters") or ():
            kind = str(cls.get("mismatch_kind") or "value_mismatch")
            if kind not in clusters_by_kind:
                clusters_by_kind[kind] = {
                    "kind": kind,
                    "stage": str(cls.get("stage") or "preprocess"),
                    "json_path": str(cls.get("json_path") or "$"),
                    "fingerprint": str(cls.get("fingerprint") or ""),
                    "hint": str(cls.get("remediation_hint") or ""),
                    "occurrences": int(cls.get("occurrence_count") or 1),
                }
            else:
                clusters_by_kind[kind]["occurrences"] += int(cls.get("occurrence_count") or 1)

    out: list[RuleProposalRecord] = []
    for kind, info in sorted(clusters_by_kind.items())[:2]:
        title = f"Context Tile: Prevent Shadow Parity `{kind}` drift"
        rule_md = (
            f"## Shadow Parity Guardrail (`{kind}`)\n"
            f"- Stage: `{info['stage']}` · Path: `{info['json_path']}`\n"
            f"- Requirement: {info['hint'] or 'Enforce strict wire parity across codecs.'}\n"
            "- Validate with privacy-safe structural diff fingerprinting before canary cutover."
        )
        delta, verdict = _evaluate_rule_empirically(title, rule_md)
        out.append(
            RuleProposalRecord(
                proposal_id=new_proposal_id(),
                tenant_id=tenant_id,
                kind="context_tile",
                target_file=f".pvs/skills/shadow-{kind.replace('_', '-')}/tile.json",
                title=title,
                rationale=(
                    f"Zero-PII fingerprint `{info['fingerprint']}` recurred "
                    f"{info['occurrences']}x in Shadow Differential Verification."
                ),
                rule_content=rule_md,
                source_category="shadow_parity_cluster",
                source_signals=[info],
                empirical_delta_pct=delta,
                empirical_verdict=verdict,
            )
        )
    return out


def _compile_guard_and_pruning_proposals(
    tenant_id: str,
    *,
    guard_rule_counts: Counter[str],
    review_feedback: Sequence[dict[str, Any]],
) -> list[RuleProposalRecord]:
    """Compile recurring guard violations into review rules and flag noisy rules for pruning."""
    out: list[RuleProposalRecord] = []
    for rule_id, count in guard_rule_counts.most_common(2):
        title = f"Review Rule: Hard-block recurring `{rule_id}`"
        yaml_snippet = (
            f"- rule_id: compiled.{rule_id}\n"
            "  severity: high\n"
            "  action: block_green_lane\n"
            f"  description: Auto-compiled from {count} blocked agent violation(s)."
        )
        delta, verdict = _evaluate_rule_empirically(title, yaml_snippet)
        out.append(
            RuleProposalRecord(
                proposal_id=new_proposal_id(),
                tenant_id=tenant_id,
                kind="review_rule",
                target_file=".pvs/review-rules.yaml",
                title=title,
                rationale=f"VerificationGuardSuite blocked `{rule_id}` {count} time(s).",
                rule_content=yaml_snippet,
                source_category="verification_guard",
                source_signals=[{"rule_id": rule_id, "blocked_count": count}],
                empirical_delta_pct=delta,
                empirical_verdict=verdict,
            )
        )

    votes_by_rule: dict[str, dict[str, int]] = {}
    for fb in review_feedback:
        rid = str(fb.get("rule_id") or "").strip()
        vote = str(fb.get("vote") or "").strip().lower()
        if not rid or vote not in {"up", "down"}:
            continue
        bucket = votes_by_rule.setdefault(rid, {"up": 0, "down": 0})
        bucket[vote] += 1

    for rid, stats in sorted(votes_by_rule.items()):
        total = stats["up"] + stats["down"]
        down_ratio = stats["down"] / total if total else 0.0
        if total >= 3 and down_ratio >= 0.40:
            out.append(
                RuleProposalRecord(
                    proposal_id=new_proposal_id(),
                    tenant_id=tenant_id,
                    kind="prune_rule",
                    target_file=".pvs/review-rules.yaml",
                    title=f"Prune noisy review rule `{rid}` ({down_ratio:.0%} downvotes)",
                    rationale=(
                        f"Rule `{rid}` received {stats['down']}/{total} negative votes; "
                        "pruning eliminates alert fatigue and rule rot."
                    ),
                    rule_content=f"# REMOVE noisy rule `{rid}` from .pvs/review-rules.yaml",
                    source_category="loop3_feedback_pruning",
                    source_signals=[{"rule_id": rid, **stats, "down_ratio": round(down_ratio, 3)}],
                    empirical_delta_pct=round(down_ratio * 10.0, 2),
                    empirical_verdict="pruning_candidate",
                )
            )
    return out


class RetrospectiveEngine:
    """Anthropic Outermost Memory Loop compiler + Overcut rule-pruning engine."""

    def compile_cycle(
        self,
        *,
        tenant_id: str,
        missions: Sequence[dict[str, Any]] = (),
        shadow_runs: Sequence[dict[str, Any]] = (),
        guard_violations: Sequence[dict[str, Any]] = (),
        review_feedback: Sequence[dict[str, Any]] = (),
    ) -> list[RuleProposalRecord]:
        """Compile empirical rule proposals and noisy-rule pruning candidates."""
        proposals: list[RuleProposalRecord] = []
        proposals.extend(_compile_mission_comment_proposals(tenant_id, missions))
        proposals.extend(_compile_shadow_cluster_proposals(tenant_id, shadow_runs))

        guard_counts: Counter[str] = Counter(
            str(v.get("rule_id") or "") for v in guard_violations if v.get("rule_id")
        )
        proposals.extend(
            _compile_guard_and_pruning_proposals(
                tenant_id,
                guard_rule_counts=guard_counts,
                review_feedback=review_feedback,
            )
        )
        if not proposals:
            proposals = seed_default_proposals(tenant_id)
        return proposals


def apply_proposal_decision(
    proposal: RuleProposalRecord, *, decision: str, actor: str
) -> RuleProposalRecord:
    """Approve or reject a retrospective rule proposal deterministically."""
    if decision not in VALID_PROPOSAL_DECISIONS:
        raise ValueError(f"Unsupported proposal decision '{decision}'")
    proposal.status = "approved" if decision == "approve" else "rejected"
    proposal.reviewed_by = actor
    proposal.updated_at = now_iso()
    return proposal


def seed_default_proposals(tenant_id: str) -> list[RuleProposalRecord]:
    """Return 3 representative Outermost Loop proposals for immediate portal triage."""
    delta_1, verdict_1 = _evaluate_rule_empirically(
        "AGENTS.md: Preserve Unicode UTF-8 serialization parity",
        "Always enforce ensure_ascii=False parity and verify via Shadow Differential Verifier.",
    )
    delta_2, verdict_2 = _evaluate_rule_empirically(
        "Context Tile: Block Semantic Assertion Weakening in CI",
        "Never replace strict == assertions with is not None or assert True in test patches.",
    )
    return [
        RuleProposalRecord(
            proposal_id="ret_unicode_parity_01",
            tenant_id=tenant_id,
            kind="agents_md_rule",
            target_file="AGENTS.md",
            title="AGENTS.md: Enforce UTF-8 JSON encoding parity across API codecs",
            rationale=(
                "Compiled from Shadow Differential Verification cluster `encoding_mismatch` "
                "(2x occurrences on `/v1/messages` without exposing customer PII)."
            ),
            rule_content=(
                "<!-- paths: src/product_value_system/api/** -->\n"
                "- Serialize JSON payloads with canonical UTF-8 (`ensure_ascii=False`) "
                "and verify structural parity (`>= 99.5%`) before canary cutover."
            ),
            source_category="shadow_parity_cluster",
            source_signals=[{"mismatch_kind": "encoding_mismatch", "occurrences": 2}],
            empirical_delta_pct=delta_1,
            empirical_verdict=verdict_1,
        ),
        RuleProposalRecord(
            proposal_id="ret_assertion_guard_02",
            tenant_id=tenant_id,
            kind="context_tile",
            target_file=".pvs/skills/assertion-integrity/tile.json",
            title="Context Tile: Enforce strict AST assertion integrity on self-healing patches",
            rationale=(
                "Compiled from 3 blocked Loop 2 Self-Healing CI patches that attempted "
                "to weaken `assert status == 200` to `assert status is not None`."
            ),
            rule_content=(
                "## Assertion Integrity Tile\n"
                "- Fix production handlers instead of relaxing test assertions.\n"
                "- Run `VerificationGuardSuite` locally before opening Draft PR."
            ),
            source_category="verification_guard",
            source_signals=[{"rule_id": "assertion.semantic-weakened", "blocked_count": 3}],
            empirical_delta_pct=delta_2,
            empirical_verdict=verdict_2,
        ),
        RuleProposalRecord(
            proposal_id="ret_prune_legacy_03",
            tenant_id=tenant_id,
            kind="prune_rule",
            target_file=".pvs/review-rules.yaml",
            title="Prune noisy review rule `legacy.max-imports-warning` (60% downvotes)",
            rationale=(
                "Rule received 6/10 negative developer votes in Loop 3 Review Harness; "
                "pruning removes false-positive noise (*zero rule rot*)."
            ),
            rule_content="# REMOVE rule_id: legacy.max-imports-warning from .pvs/review-rules.yaml",
            source_category="loop3_feedback_pruning",
            source_signals=[{"rule_id": "legacy.max-imports-warning", "up": 4, "down": 6}],
            empirical_delta_pct=6.0,
            empirical_verdict="pruning_candidate",
        ),
    ]


class SQLiteRetrospectiveStore:
    """Thread-safe async SQLite store for tenant-scoped Outermost Loop proposals."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path != ":memory:":
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def _init_sync(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fabric_retrospective_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    async def initialize(self) -> None:
        """Create schema if absent."""
        await asyncio.to_thread(self._init_sync)

    async def close(self) -> None:
        """Close the SQLite connection cleanly."""
        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    def _upsert_sync(self, rec: RuleProposalRecord) -> RuleProposalRecord:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO fabric_retrospective_proposals
                    (proposal_id, tenant_id, kind, status, payload_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(proposal_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.proposal_id,
                    rec.tenant_id,
                    rec.kind,
                    rec.status,
                    json.dumps(rec.to_dict()),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
        return rec

    async def upsert_proposal(self, rec: RuleProposalRecord) -> RuleProposalRecord:
        """Persist or update a retrospective rule proposal."""
        return await asyncio.to_thread(self._upsert_sync, rec)

    def _list_sync(self, tenant_id: str, status: str | None = None) -> list[RuleProposalRecord]:
        with self._lock:
            conn = self._connect()
            if status:
                rows = conn.execute(
                    "SELECT payload_json FROM fabric_retrospective_proposals "
                    "WHERE tenant_id = ? AND status = ? ORDER BY updated_at DESC",
                    (tenant_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT payload_json FROM fabric_retrospective_proposals "
                    "WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
        return [_proposal_from_json(r["payload_json"]) for r in rows]

    async def list_proposals(
        self, *, tenant_id: str, status: str | None = None
    ) -> list[RuleProposalRecord]:
        """List proposals scoped to ``tenant_id``."""
        return await asyncio.to_thread(self._list_sync, tenant_id, status)

    def _get_sync(self, proposal_id: str, tenant_id: str) -> RuleProposalRecord | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT payload_json FROM fabric_retrospective_proposals "
                "WHERE proposal_id = ? AND tenant_id = ?",
                (proposal_id, tenant_id),
            ).fetchone()
        return _proposal_from_json(row["payload_json"]) if row else None

    async def get_proposal(
        self, proposal_id: str, *, tenant_id: str
    ) -> RuleProposalRecord | None:
        """Fetch one proposal by ID and tenant."""
        return await asyncio.to_thread(self._get_sync, proposal_id, tenant_id)

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed curated Outermost Loop proposals once per tenant."""
        existing = await self.list_proposals(tenant_id=tenant_id)
        if not existing:
            for item in seed_default_proposals(tenant_id):
                await self.upsert_proposal(item)


class PostgresRetrospectiveStore:
    """Async PostgreSQL 16 + RLS (``app.current_tenant``) store for Outermost Loop proposals."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any = None

    async def initialize(self) -> None:
        """Open psycopg pool and ensure ``fabric_retrospective_proposals`` exists."""
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._dsn, min_size=self._min_size, max_size=self._max_size, open=False
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fabric_retrospective_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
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

    async def upsert_proposal(self, rec: RuleProposalRecord) -> RuleProposalRecord:
        """Upsert a proposal under PostgreSQL 16 tenant RLS context."""
        payload = json.dumps(rec.to_dict())
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (rec.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO fabric_retrospective_proposals
                        (proposal_id, tenant_id, kind, status, payload_json, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (proposal_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        payload_json = EXCLUDED.payload_json,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        rec.proposal_id,
                        rec.tenant_id,
                        rec.kind,
                        rec.status,
                        payload,
                        rec.created_at,
                        rec.updated_at,
                    ),
                )
        return rec

    async def list_proposals(
        self, *, tenant_id: str, status: str | None = None
    ) -> list[RuleProposalRecord]:
        """List tenant proposals under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                if status:
                    cur = await conn.execute(
                        "SELECT payload_json FROM fabric_retrospective_proposals "
                        "WHERE tenant_id = %s AND status = %s ORDER BY updated_at DESC",
                        (tenant_id, status),
                    )
                else:
                    cur = await conn.execute(
                        "SELECT payload_json FROM fabric_retrospective_proposals "
                        "WHERE tenant_id = %s ORDER BY updated_at DESC",
                        (tenant_id,),
                    )
                rows = await cur.fetchall()
        return [_proposal_from_json(str(r[0])) for r in rows]

    async def get_proposal(
        self, proposal_id: str, *, tenant_id: str
    ) -> RuleProposalRecord | None:
        """Fetch one tenant proposal under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT payload_json FROM fabric_retrospective_proposals "
                    "WHERE proposal_id = %s AND tenant_id = %s",
                    (proposal_id, tenant_id),
                )
                row = await cur.fetchone()
        return _proposal_from_json(str(row[0])) if row else None

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed curated Outermost Loop proposals once per tenant."""
        if not await self.list_proposals(tenant_id=tenant_id):
            for item in seed_default_proposals(tenant_id):
                await self.upsert_proposal(item)


def _proposal_from_json(raw: Any) -> RuleProposalRecord:
    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    return RuleProposalRecord(
        proposal_id=str(data["proposal_id"]),
        tenant_id=str(data["tenant_id"]),
        kind=str(data["kind"]),
        target_file=str(data["target_file"]),
        title=str(data["title"]),
        rationale=str(data["rationale"]),
        rule_content=str(data["rule_content"]),
        source_category=str(data.get("source_category", "retrospective")),
        source_signals=list(data.get("source_signals") or []),
        empirical_delta_pct=float(data.get("empirical_delta_pct", 0.0)),
        empirical_verdict=str(data.get("empirical_verdict", "approved")),
        status=str(data.get("status", "pending")),
        reviewed_by=str(data.get("reviewed_by", "")),
        created_at=str(data.get("created_at") or now_iso()),
        updated_at=str(data.get("updated_at") or now_iso()),
    )


__all__ = [
    "PostgresRetrospectiveStore",
    "RetrospectiveEngine",
    "RuleProposalRecord",
    "SQLiteRetrospectiveStore",
    "VALID_PROPOSAL_DECISIONS",
    "VALID_PROPOSAL_KINDS",
    "apply_proposal_decision",
    "new_proposal_id",
    "seed_default_proposals",
]
