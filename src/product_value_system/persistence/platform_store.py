"""
Internal Engineering Platform catalog & Tier-1 multi-approver quorum store (v3.1.0).

Manages:
- Engineering ``SquadRecord`` metadata (OIDC group DN, Slack channel, Jira project,
  daily/monthly/per-run FinOps budgets, soft alert threshold)
- Corporate ``RepositoryRecord`` registry with criticality tiers (``tier-1``,
  ``tier-2``, ``tier-3``), required approval quorum, required distinct roles
  (e.g., Tech Lead ``approver`` + ``appsec`` for Tier-1), sandbox image, and
  allowed egress domains
- Durable ``ApprovalVoteRecord`` & ``ApprovalQuorumStatus`` enforcing distinct
  approvers, role satisfaction, and Tier-1 self-approval prevention
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

VALID_REPO_TIERS: frozenset[str] = frozenset({"tier-1", "tier-2", "tier-3"})

DEFAULT_TIER_POLICIES: dict[str, tuple[int, tuple[str, ...]]] = {
    "tier-1": (2, ("approver", "appsec")),
    "tier-2": (1, ("approver",)),
    "tier-3": (1, ("approver",)),
}


def _dt(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(val))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _as_str_tuple(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(str(x).strip() for x in raw if str(x).strip())
    if isinstance(raw, str) and raw.strip():
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return tuple(str(x).strip() for x in parsed if str(x).strip())
    return ()


def new_decision_id() -> str:
    """Build a new decision id.

    Returns:
        str: Computed result of ``new_decision_id``.
    """
    return f"dec-{uuid4().hex[:12]}"


@dataclass
class SquadRecord:
    """Internal engineering squad configuration and budget guardrails."""

    squad_id: str
    name: str
    tribe: str = ""
    oidc_group_dn: str = ""
    slack_channel_id: str = ""
    jira_project_key: str = ""
    monthly_budget_usd: float = 500.0
    daily_budget_usd: float = 50.0
    per_run_budget_usd: float = 5.0
    soft_alert_pct: float = 0.80
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``SquadRecord`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "squad_id": self.squad_id,
            "name": self.name,
            "tribe": self.tribe,
            "oidc_group_dn": self.oidc_group_dn,
            "slack_channel_id": self.slack_channel_id,
            "jira_project_key": self.jira_project_key,
            "monthly_budget_usd": round(self.monthly_budget_usd, 4),
            "daily_budget_usd": round(self.daily_budget_usd, 4),
            "per_run_budget_usd": round(self.per_run_budget_usd, 4),
            "soft_alert_pct": round(self.soft_alert_pct, 4),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass
class RepositoryRecord:
    """Registered corporate repository bound to a squad with Tier-based HITL policy."""

    repo_id: str
    squad_id: str
    github_full_name: str
    default_branch: str = "main"
    tier: str = "tier-2"
    required_approvals: int | None = None
    required_roles: tuple[str, ...] | None = None
    sandbox_image: str = "python:3.12-slim"
    allowed_egress_domains: tuple[str, ...] = ("api.github.com",)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        normalized_tier = self.tier.strip().lower()
        if normalized_tier not in VALID_REPO_TIERS:
            raise ValueError(
                f"Invalid repository tier {self.tier!r}; expected one of {sorted(VALID_REPO_TIERS)}"
            )
        self.tier = normalized_tier
        default_count, default_roles = DEFAULT_TIER_POLICIES[self.tier]
        if self.required_approvals is None:
            self.required_approvals = default_count
        else:
            self.required_approvals = max(1, int(self.required_approvals))
        if self.required_roles is None:
            self.required_roles = default_roles
        else:
            self.required_roles = tuple(str(r).strip().lower() for r in self.required_roles if r)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``RepositoryRecord`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "repo_id": self.repo_id,
            "squad_id": self.squad_id,
            "github_full_name": self.github_full_name,
            "default_branch": self.default_branch,
            "tier": self.tier,
            "required_approvals": int(self.required_approvals or 1),
            "required_roles": list(self.required_roles or ("approver",)),
            "sandbox_image": self.sandbox_image,
            "allowed_egress_domains": list(self.allowed_egress_domains),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True)
class ApprovalVoteRecord:
    """Single individual actor vote toward an approval gate quorum."""

    decision_id: str
    approval_id: str
    run_id: str
    tenant_id: str
    actor_user_id: str
    actor_role: str
    decision: str  # "approved" | "rejected"
    comment: str = ""
    decided_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ApprovalVoteRecord`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "decision_id": self.decision_id,
            "approval_id": self.approval_id,
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "actor_user_id": self.actor_user_id,
            "actor_role": self.actor_role,
            "decision": self.decision,
            "comment": self.comment,
            "decided_at": self.decided_at.isoformat(),
        }


@dataclass(frozen=True)
class ApprovalQuorumStatus:
    """Computed quorum state after evaluating all recorded votes for an approval gate."""

    approval_id: str
    required_approvals: int
    required_roles: tuple[str, ...]
    approvals_received: int
    satisfied_roles: tuple[str, ...]
    missing_roles: tuple[str, ...]
    is_satisfied: bool
    is_rejected: bool
    votes: tuple[ApprovalVoteRecord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ApprovalQuorumStatus`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "approval_id": self.approval_id,
            "required_approvals": self.required_approvals,
            "required_roles": list(self.required_roles),
            "approvals_received": self.approvals_received,
            "satisfied_roles": list(self.satisfied_roles),
            "missing_roles": list(self.missing_roles),
            "is_satisfied": self.is_satisfied,
            "is_rejected": self.is_rejected,
            "votes": [v.to_dict() for v in self.votes],
        }


def role_satisfies_requirement(actor_role: str, required_role: str) -> bool:
    """Check whether ``actor_role`` satisfies a required HITL approval role."""
    actor = actor_role.strip().lower()
    req = required_role.strip().lower()
    if actor == req:
        return True
    if req == "approver" and actor in {"approver", "admin", "platform_admin"}:
        return True
    if req == "appsec" and actor in {"appsec", "platform_admin"}:
        return True
    return False


def evaluate_approval_quorum(
    *,
    approval_id: str,
    votes: list[ApprovalVoteRecord],
    required_approvals: int = 1,
    required_roles: tuple[str, ...] = ("approver",),
) -> ApprovalQuorumStatus:
    """Deterministically evaluate whether recorded votes satisfy role + count quorum."""
    rejected = any(v.decision == "rejected" for v in votes)
    approved_votes = [v for v in votes if v.decision == "approved"]

    satisfied: list[str] = []
    missing: list[str] = []
    # Assign distinct approved votes greedily to required roles (specific roles first)
    remaining_votes = list(approved_votes)
    ordered_roles = sorted(required_roles, key=lambda r: 0 if r == "appsec" else 1)
    for req_role in ordered_roles:
        matched_idx: int | None = None
        for idx, vote in enumerate(remaining_votes):
            if role_satisfies_requirement(vote.actor_role, req_role):
                matched_idx = idx
                break
        if matched_idx is not None:
            satisfied.append(req_role)
            remaining_votes.pop(matched_idx)
        else:
            missing.append(req_role)

    is_satisfied = (
        not rejected
        and len(approved_votes) >= max(1, int(required_approvals))
        and len(missing) == 0
    )
    return ApprovalQuorumStatus(
        approval_id=approval_id,
        required_approvals=max(1, int(required_approvals)),
        required_roles=tuple(required_roles),
        approvals_received=len(approved_votes),
        satisfied_roles=tuple(satisfied),
        missing_roles=tuple(missing),
        is_satisfied=is_satisfied,
        is_rejected=rejected,
        votes=tuple(votes),
    )


@runtime_checkable
class PlatformCatalogStore(Protocol):
    """Protocol for squads, repositories, and multi-approver quorum vote persistence."""

    async def initialize(self) -> None:
        """Initialize backing schema and runtime connections for ``PlatformCatalogStore``."""
        ...

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``PlatformCatalogStore``."""
        ...

    async def upsert_squad(self, squad: SquadRecord) -> SquadRecord:
        """Execute upsert squad for ``PlatformCatalogStore``.

        Args:
            squad: Input value for squad.

        Returns:
            SquadRecord: Computed result of ``upsert_squad``.
        """
        ...

    async def get_squad(self, squad_id: str) -> SquadRecord | None:
        """Retrieve squad for ``PlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            SquadRecord | None: Computed result of ``get_squad``.
        """
        ...

    async def list_squads(self, *, squad_id: str | None = None) -> list[SquadRecord]:
        """List squads for ``PlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[SquadRecord]: Computed result of ``list_squads``.
        """
        ...

    async def upsert_repository(self, repo: RepositoryRecord) -> RepositoryRecord:
        """Execute upsert repository for ``PlatformCatalogStore``.

        Args:
            repo: Input value for repo.

        Returns:
            RepositoryRecord: Computed result of ``upsert_repository``.
        """
        ...

    async def get_repository(
        self, repo_id: str, *, squad_id: str | None = None
    ) -> RepositoryRecord | None:
        """Retrieve repository for ``PlatformCatalogStore``.

        Args:
            repo_id: Input value for repo id.
            squad_id: Input value for squad id.

        Returns:
            RepositoryRecord | None: Computed result of ``get_repository``.
        """
        ...

    async def list_repositories(self, *, squad_id: str) -> list[RepositoryRecord]:
        """List repositories for ``PlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[RepositoryRecord]: Computed result of ``list_repositories``.
        """
        ...

    async def record_approval_vote(
        self,
        *,
        approval_id: str,
        run_id: str,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        decision: str,
        comment: str = "",
        required_approvals: int = 1,
        required_roles: tuple[str, ...] = ("approver",),
        run_created_by: str | None = None,
        block_self_approval: bool = False,
    ) -> ApprovalQuorumStatus:
        """Record approval vote for ``PlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            decision: Input value for decision.
            comment: Input value for comment.
            required_approvals: Input value for required approvals.
            required_roles: Input value for required roles.
            run_created_by: Input value for run created by.
            block_self_approval: Input value for block self approval.

        Returns:
            ApprovalQuorumStatus: Computed result of ``record_approval_vote``.
        """
        ...

    async def list_approval_votes(
        self, approval_id: str, *, tenant_id: str
    ) -> list[ApprovalVoteRecord]:
        """List approval votes for ``PlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            tenant_id: Input value for tenant id.

        Returns:
            list[ApprovalVoteRecord]: Computed result of ``list_approval_votes``.
        """
        ...


_SQLITE_PLATFORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS squads (
    squad_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tribe TEXT NOT NULL DEFAULT '',
    oidc_group_dn TEXT NOT NULL DEFAULT '',
    slack_channel_id TEXT NOT NULL DEFAULT '',
    jira_project_key TEXT NOT NULL DEFAULT '',
    monthly_budget_usd REAL NOT NULL DEFAULT 500.0,
    daily_budget_usd REAL NOT NULL DEFAULT 50.0,
    per_run_budget_usd REAL NOT NULL DEFAULT 5.0,
    soft_alert_pct REAL NOT NULL DEFAULT 0.80,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS repositories (
    repo_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL,
    github_full_name TEXT NOT NULL UNIQUE,
    default_branch TEXT NOT NULL DEFAULT 'main',
    tier TEXT NOT NULL CHECK (tier IN ('tier-1', 'tier-2', 'tier-3')),
    required_approvals INTEGER NOT NULL DEFAULT 1,
    required_roles_json TEXT NOT NULL DEFAULT '["approver"]',
    sandbox_image TEXT NOT NULL DEFAULT 'python:3.12-slim',
    allowed_egress_domains_json TEXT NOT NULL DEFAULT '["api.github.com"]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (squad_id) REFERENCES squads(squad_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS approval_decisions (
    decision_id TEXT PRIMARY KEY,
    approval_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    actor_user_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    comment TEXT NOT NULL DEFAULT '',
    decided_at TEXT NOT NULL,
    UNIQUE (approval_id, actor_user_id)
);

CREATE INDEX IF NOT EXISTS idx_approval_decisions_approval_tenant
    ON approval_decisions(approval_id, tenant_id, decided_at);
"""


class SQLitePlatformCatalogStore:
    """Thread-safe SQLite WAL catalog & Tier-1 quorum approval store."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    async def initialize(self) -> None:
        """
        Initialize backing schema and runtime connections for ``SQLitePlatformCatalogStore``.
        """
        with self._lock:
            if self._conn is not None:
                return
            is_mem = self.db_path == ":memory:"
            if not is_mem:
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if not is_mem:
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.executescript(_SQLITE_PLATFORM_SCHEMA)
            self._conn.commit()

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SQLitePlatformCatalogStore not initialized")
        return self._conn

    async def close(self) -> None:
        """
        Release underlying network or storage resources held by ``SQLitePlatformCatalogStore``.
        """
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @staticmethod
    def _row_to_squad(row: Any) -> SquadRecord:
        return SquadRecord(
            squad_id=str(row["squad_id"]),
            name=str(row["name"]),
            tribe=str(row["tribe"] or ""),
            oidc_group_dn=str(row["oidc_group_dn"] or ""),
            slack_channel_id=str(row["slack_channel_id"] or ""),
            jira_project_key=str(row["jira_project_key"] or ""),
            monthly_budget_usd=float(row["monthly_budget_usd"]),
            daily_budget_usd=float(row["daily_budget_usd"]),
            per_run_budget_usd=float(row["per_run_budget_usd"]),
            soft_alert_pct=float(row["soft_alert_pct"]),
            created_at=_dt(row["created_at"]),
            updated_at=_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_repo(row: Any) -> RepositoryRecord:
        return RepositoryRecord(
            repo_id=str(row["repo_id"]),
            squad_id=str(row["squad_id"]),
            github_full_name=str(row["github_full_name"]),
            default_branch=str(row["default_branch"]),
            tier=str(row["tier"]),
            required_approvals=int(row["required_approvals"]),
            required_roles=_as_str_tuple(row["required_roles_json"]),
            sandbox_image=str(row["sandbox_image"]),
            allowed_egress_domains=_as_str_tuple(row["allowed_egress_domains_json"]),
            created_at=_dt(row["created_at"]),
            updated_at=_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_vote(row: Any) -> ApprovalVoteRecord:
        return ApprovalVoteRecord(
            decision_id=str(row["decision_id"]),
            approval_id=str(row["approval_id"]),
            run_id=str(row["run_id"]),
            tenant_id=str(row["tenant_id"]),
            actor_user_id=str(row["actor_user_id"]),
            actor_role=str(row["actor_role"]),
            decision=str(row["decision"]),
            comment=str(row["comment"] or ""),
            decided_at=_dt(row["decided_at"]),
        )

    async def upsert_squad(self, squad: SquadRecord) -> SquadRecord:
        """Execute upsert squad for ``SQLitePlatformCatalogStore``.

        Args:
            squad: Input value for squad.

        Returns:
            SquadRecord: Computed result of ``upsert_squad``.
        """
        with self._lock:
            conn = self._require_conn()
            now = datetime.now(UTC)
            squad.updated_at = now
            conn.execute(
                """
                INSERT INTO squads (
                    squad_id, name, tribe, oidc_group_dn, slack_channel_id,
                    jira_project_key, monthly_budget_usd, daily_budget_usd,
                    per_run_budget_usd, soft_alert_pct, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(squad_id) DO UPDATE SET
                    name = excluded.name,
                    tribe = excluded.tribe,
                    oidc_group_dn = excluded.oidc_group_dn,
                    slack_channel_id = excluded.slack_channel_id,
                    jira_project_key = excluded.jira_project_key,
                    monthly_budget_usd = excluded.monthly_budget_usd,
                    daily_budget_usd = excluded.daily_budget_usd,
                    per_run_budget_usd = excluded.per_run_budget_usd,
                    soft_alert_pct = excluded.soft_alert_pct,
                    updated_at = excluded.updated_at
                """,
                (
                    squad.squad_id,
                    squad.name,
                    squad.tribe,
                    squad.oidc_group_dn,
                    squad.slack_channel_id,
                    squad.jira_project_key,
                    float(squad.monthly_budget_usd),
                    float(squad.daily_budget_usd),
                    float(squad.per_run_budget_usd),
                    float(squad.soft_alert_pct),
                    squad.created_at.isoformat(),
                    squad.updated_at.isoformat(),
                ),
            )
            conn.commit()
            return squad

    async def get_squad(self, squad_id: str) -> SquadRecord | None:
        """Retrieve squad for ``SQLitePlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            SquadRecord | None: Computed result of ``get_squad``.
        """
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT * FROM squads WHERE squad_id = ?",
                (squad_id,),
            ).fetchone()
            return None if row is None else self._row_to_squad(row)

    async def list_squads(self, *, squad_id: str | None = None) -> list[SquadRecord]:
        """List squads for ``SQLitePlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[SquadRecord]: Computed result of ``list_squads``.
        """
        with self._lock:
            conn = self._require_conn()
            if squad_id:
                rows = conn.execute(
                    "SELECT * FROM squads WHERE squad_id = ? ORDER BY squad_id ASC",
                    (squad_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM squads ORDER BY squad_id ASC").fetchall()
            return [self._row_to_squad(r) for r in rows]

    async def upsert_repository(self, repo: RepositoryRecord) -> RepositoryRecord:
        """Execute upsert repository for ``SQLitePlatformCatalogStore``.

        Args:
            repo: Input value for repo.

        Returns:
            RepositoryRecord: Computed result of ``upsert_repository``.
        """
        with self._lock:
            conn = self._require_conn()
            now = datetime.now(UTC)
            repo.updated_at = now
            try:
                # Auto-provision minimal squad row if foreign key parent doesn't exist yet
                conn.execute(
                    """
                    INSERT OR IGNORE INTO squads (squad_id, name, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (repo.squad_id, repo.squad_id, now.isoformat(), now.isoformat()),
                )
                conn.execute(
                    """
                    INSERT INTO repositories (
                        repo_id, squad_id, github_full_name, default_branch, tier,
                        required_approvals, required_roles_json, sandbox_image,
                        allowed_egress_domains_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(repo_id) DO UPDATE SET
                        github_full_name = excluded.github_full_name,
                        default_branch = excluded.default_branch,
                        tier = excluded.tier,
                        required_approvals = excluded.required_approvals,
                        required_roles_json = excluded.required_roles_json,
                        sandbox_image = excluded.sandbox_image,
                        allowed_egress_domains_json = excluded.allowed_egress_domains_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        repo.repo_id,
                        repo.squad_id,
                        repo.github_full_name,
                        repo.default_branch,
                        repo.tier,
                        int(repo.required_approvals or 1),
                        json.dumps(list(repo.required_roles or ("approver",))),
                        repo.sandbox_image,
                        json.dumps(list(repo.allowed_egress_domains)),
                        repo.created_at.isoformat(),
                        repo.updated_at.isoformat(),
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            return repo

    async def get_repository(
        self, repo_id: str, *, squad_id: str | None = None
    ) -> RepositoryRecord | None:
        """Retrieve repository for ``SQLitePlatformCatalogStore``.

        Args:
            repo_id: Input value for repo id.
            squad_id: Input value for squad id.

        Returns:
            RepositoryRecord | None: Computed result of ``get_repository``.
        """
        with self._lock:
            conn = self._require_conn()
            if squad_id is None:
                row = conn.execute(
                    "SELECT * FROM repositories WHERE repo_id = ?",
                    (repo_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM repositories WHERE repo_id = ? AND squad_id = ?",
                    (repo_id, squad_id),
                ).fetchone()
            return None if row is None else self._row_to_repo(row)

    async def list_repositories(self, *, squad_id: str) -> list[RepositoryRecord]:
        """List repositories for ``SQLitePlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[RepositoryRecord]: Computed result of ``list_repositories``.
        """
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM repositories WHERE squad_id = ? ORDER BY repo_id ASC",
                (squad_id,),
            ).fetchall()
            return [self._row_to_repo(r) for r in rows]

    async def record_approval_vote(
        self,
        *,
        approval_id: str,
        run_id: str,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        decision: str,
        comment: str = "",
        required_approvals: int = 1,
        required_roles: tuple[str, ...] = ("approver",),
        run_created_by: str | None = None,
        block_self_approval: bool = False,
    ) -> ApprovalQuorumStatus:
        """Record approval vote for ``SQLitePlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            decision: Input value for decision.
            comment: Input value for comment.
            required_approvals: Input value for required approvals.
            required_roles: Input value for required roles.
            run_created_by: Input value for run created by.
            block_self_approval: Input value for block self approval.

        Returns:
            ApprovalQuorumStatus: Computed result of ``record_approval_vote``.
        """
        if decision not in {"approved", "rejected"}:
            raise ValueError(f"Invalid approval decision: {decision!r}")
        if (
            block_self_approval
            and decision == "approved"
            and run_created_by
            and actor_user_id == run_created_by
        ):
            raise PermissionError(
                "Self-approval is prohibited for Tier-1 repositories; "
                "a distinct reviewer must approve this run."
            )

        with self._lock:
            conn = self._require_conn()
            now = datetime.now(UTC)
            try:
                conn.execute(
                    """
                    INSERT INTO approval_decisions (
                        decision_id, approval_id, run_id, tenant_id,
                        actor_user_id, actor_role, decision, comment, decided_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_decision_id(),
                        approval_id,
                        run_id,
                        tenant_id,
                        actor_user_id,
                        actor_role.strip().lower(),
                        decision,
                        comment,
                        now.isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"Actor '{actor_user_id}' has already submitted a decision "
                    f"for approval '{approval_id}'"
                ) from exc

            votes = [
                self._row_to_vote(r)
                for r in conn.execute(
                    "SELECT * FROM approval_decisions WHERE approval_id = ? AND tenant_id = ? "
                    "ORDER BY decided_at ASC",
                    (approval_id, tenant_id),
                ).fetchall()
            ]
            return evaluate_approval_quorum(
                approval_id=approval_id,
                votes=votes,
                required_approvals=required_approvals,
                required_roles=required_roles,
            )

    async def list_approval_votes(
        self, approval_id: str, *, tenant_id: str
    ) -> list[ApprovalVoteRecord]:
        """List approval votes for ``SQLitePlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            tenant_id: Input value for tenant id.

        Returns:
            list[ApprovalVoteRecord]: Computed result of ``list_approval_votes``.
        """
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM approval_decisions WHERE approval_id = ? AND tenant_id = ? "
                "ORDER BY decided_at ASC",
                (approval_id, tenant_id),
            ).fetchall()
            return [self._row_to_vote(r) for r in rows]


class PostgresPlatformCatalogStore:
    """Async PostgreSQL catalog & quorum approval store with RLS session binding."""

    def __init__(self, database: Any) -> None:
        self._db = database

    async def initialize(self) -> None:
        """
        Initialize backing schema and runtime connections for ``PostgresPlatformCatalogStore``.
        """
        return None

    async def close(self) -> None:
        """
        Release underlying network or storage resources held by ``PostgresPlatformCatalogStore``.
        """
        return None

    async def _exec_tenant(self, tenant_id: str, sql: str, *args: Any) -> str:
        fn = getattr(self._db, "execute_for_tenant", None)
        if callable(fn):
            return str(await fn(tenant_id, sql, *args))
        return str(await self._db.execute(sql, *args))

    async def _fetch_tenant(self, tenant_id: str, sql: str, *args: Any) -> list[dict[str, Any]]:
        fn = getattr(self._db, "fetch_for_tenant", None)
        if callable(fn):
            rows: list[dict[str, Any]] = await fn(tenant_id, sql, *args)
            return rows
        rows_fallback: list[dict[str, Any]] = await self._db.fetch(sql, *args)
        return rows_fallback

    async def _fetchrow_tenant(
        self, tenant_id: str, sql: str, *args: Any
    ) -> dict[str, Any] | None:
        fn = getattr(self._db, "fetchrow_for_tenant", None)
        if callable(fn):
            row: dict[str, Any] | None = await fn(tenant_id, sql, *args)
            return row
        row_fallback: dict[str, Any] | None = await self._db.fetchrow(sql, *args)
        return row_fallback

    async def upsert_squad(self, squad: SquadRecord) -> SquadRecord:
        """Execute upsert squad for ``PostgresPlatformCatalogStore``.

        Args:
            squad: Input value for squad.

        Returns:
            SquadRecord: Computed result of ``upsert_squad``.
        """
        squad.updated_at = datetime.now(UTC)
        await self._db.execute(
            """
            INSERT INTO squads (
                squad_id, name, tribe, oidc_group_dn, slack_channel_id,
                jira_project_key, monthly_budget_usd, daily_budget_usd,
                per_run_budget_usd, soft_alert_pct, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
            ON CONFLICT (squad_id) DO UPDATE SET
                name = EXCLUDED.name,
                tribe = EXCLUDED.tribe,
                oidc_group_dn = EXCLUDED.oidc_group_dn,
                slack_channel_id = EXCLUDED.slack_channel_id,
                jira_project_key = EXCLUDED.jira_project_key,
                monthly_budget_usd = EXCLUDED.monthly_budget_usd,
                daily_budget_usd = EXCLUDED.daily_budget_usd,
                per_run_budget_usd = EXCLUDED.per_run_budget_usd,
                soft_alert_pct = EXCLUDED.soft_alert_pct,
                updated_at = EXCLUDED.updated_at
            """,
            squad.squad_id,
            squad.name,
            squad.tribe,
            squad.oidc_group_dn,
            squad.slack_channel_id,
            squad.jira_project_key,
            float(squad.monthly_budget_usd),
            float(squad.daily_budget_usd),
            float(squad.per_run_budget_usd),
            float(squad.soft_alert_pct),
            squad.created_at,
            squad.updated_at,
        )
        return squad

    async def get_squad(self, squad_id: str) -> SquadRecord | None:
        """Retrieve squad for ``PostgresPlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            SquadRecord | None: Computed result of ``get_squad``.
        """
        row = await self._db.fetchrow("SELECT * FROM squads WHERE squad_id = $1", squad_id)
        return None if row is None else SQLitePlatformCatalogStore._row_to_squad(row)

    async def list_squads(self, *, squad_id: str | None = None) -> list[SquadRecord]:
        """List squads for ``PostgresPlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[SquadRecord]: Computed result of ``list_squads``.
        """
        if squad_id:
            rows = await self._db.fetch(
                "SELECT * FROM squads WHERE squad_id = $1 ORDER BY squad_id ASC", squad_id
            )
        else:
            rows = await self._db.fetch("SELECT * FROM squads ORDER BY squad_id ASC")
        return [SQLitePlatformCatalogStore._row_to_squad(r) for r in rows]

    async def upsert_repository(self, repo: RepositoryRecord) -> RepositoryRecord:
        """Execute upsert repository for ``PostgresPlatformCatalogStore``.

        Args:
            repo: Input value for repo.

        Returns:
            RepositoryRecord: Computed result of ``upsert_repository``.
        """
        now = datetime.now(UTC)
        repo.updated_at = now
        await self._db.execute(
            """
            INSERT INTO squads (squad_id, name, created_at, updated_at)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (squad_id) DO NOTHING
            """,
            repo.squad_id,
            repo.squad_id,
            now,
            now,
        )
        await self._exec_tenant(
            repo.squad_id,
            """
            INSERT INTO repositories (
                repo_id, squad_id, github_full_name, default_branch, tier,
                required_approvals, required_roles_json, sandbox_image,
                allowed_egress_domains_json, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9::jsonb,$10,$11)
            ON CONFLICT (repo_id) DO UPDATE SET
                github_full_name = EXCLUDED.github_full_name,
                default_branch = EXCLUDED.default_branch,
                tier = EXCLUDED.tier,
                required_approvals = EXCLUDED.required_approvals,
                required_roles_json = EXCLUDED.required_roles_json,
                sandbox_image = EXCLUDED.sandbox_image,
                allowed_egress_domains_json = EXCLUDED.allowed_egress_domains_json,
                updated_at = EXCLUDED.updated_at
            """,
            repo.repo_id,
            repo.squad_id,
            repo.github_full_name,
            repo.default_branch,
            repo.tier,
            int(repo.required_approvals or 1),
            json.dumps(list(repo.required_roles or ("approver",))),
            repo.sandbox_image,
            json.dumps(list(repo.allowed_egress_domains)),
            repo.created_at,
            repo.updated_at,
        )
        return repo

    async def get_repository(
        self, repo_id: str, *, squad_id: str | None = None
    ) -> RepositoryRecord | None:
        """Retrieve repository for ``PostgresPlatformCatalogStore``.

        Args:
            repo_id: Input value for repo id.
            squad_id: Input value for squad id.

        Returns:
            RepositoryRecord | None: Computed result of ``get_repository``.
        """
        if squad_id is None:
            row = await self._db.fetchrow(
                "SELECT * FROM repositories WHERE repo_id = $1",
                repo_id,
            )
        else:
            row = await self._fetchrow_tenant(
                squad_id,
                "SELECT * FROM repositories WHERE repo_id = $1 AND squad_id = $2",
                repo_id,
                squad_id,
            )
        return None if row is None else SQLitePlatformCatalogStore._row_to_repo(row)

    async def list_repositories(self, *, squad_id: str) -> list[RepositoryRecord]:
        """List repositories for ``PostgresPlatformCatalogStore``.

        Args:
            squad_id: Input value for squad id.

        Returns:
            list[RepositoryRecord]: Computed result of ``list_repositories``.
        """
        rows = await self._fetch_tenant(
            squad_id,
            "SELECT * FROM repositories WHERE squad_id = $1 ORDER BY repo_id ASC",
            squad_id,
        )
        return [SQLitePlatformCatalogStore._row_to_repo(r) for r in rows]

    async def record_approval_vote(
        self,
        *,
        approval_id: str,
        run_id: str,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        decision: str,
        comment: str = "",
        required_approvals: int = 1,
        required_roles: tuple[str, ...] = ("approver",),
        run_created_by: str | None = None,
        block_self_approval: bool = False,
    ) -> ApprovalQuorumStatus:
        """Record approval vote for ``PostgresPlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            decision: Input value for decision.
            comment: Input value for comment.
            required_approvals: Input value for required approvals.
            required_roles: Input value for required roles.
            run_created_by: Input value for run created by.
            block_self_approval: Input value for block self approval.

        Returns:
            ApprovalQuorumStatus: Computed result of ``record_approval_vote``.
        """
        if decision not in {"approved", "rejected"}:
            raise ValueError(f"Invalid approval decision: {decision!r}")
        if (
            block_self_approval
            and decision == "approved"
            and run_created_by
            and actor_user_id == run_created_by
        ):
            raise PermissionError(
                "Self-approval is prohibited for Tier-1 repositories; "
                "a distinct reviewer must approve this run."
            )

        now = datetime.now(UTC)
        try:
            await self._exec_tenant(
                tenant_id,
                """
                INSERT INTO approval_decisions (
                    decision_id, approval_id, run_id, tenant_id,
                    actor_user_id, actor_role, decision, comment, decided_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                """,
                new_decision_id(),
                approval_id,
                run_id,
                tenant_id,
                actor_user_id,
                actor_role.strip().lower(),
                decision,
                comment,
                now,
            )
        except Exception as exc:
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise ValueError(
                    f"Actor '{actor_user_id}' has already submitted a decision "
                    f"for approval '{approval_id}'"
                ) from exc
            raise

        votes = await self.list_approval_votes(approval_id, tenant_id=tenant_id)
        return evaluate_approval_quorum(
            approval_id=approval_id,
            votes=votes,
            required_approvals=required_approvals,
            required_roles=required_roles,
        )

    async def list_approval_votes(
        self, approval_id: str, *, tenant_id: str
    ) -> list[ApprovalVoteRecord]:
        """List approval votes for ``PostgresPlatformCatalogStore``.

        Args:
            approval_id: Input value for approval id.
            tenant_id: Input value for tenant id.

        Returns:
            list[ApprovalVoteRecord]: Computed result of ``list_approval_votes``.
        """
        rows = await self._fetch_tenant(
            tenant_id,
            "SELECT * FROM approval_decisions WHERE approval_id = $1 AND tenant_id = $2 "
            "ORDER BY decided_at ASC",
            approval_id,
            tenant_id,
        )
        return [SQLitePlatformCatalogStore._row_to_vote(r) for r in rows]
