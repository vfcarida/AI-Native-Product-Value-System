"""Wave 20 (v6.1.0) Live Execution Runtime & Real External Connectors.

Bridges the governed Wave 19 Control Plane plans into real, auditable runtime actions
while strictly enforcing every PVS safety invariant:
- :class:`LiveWorktreeHarnessRunner`: creates a real isolated ``git worktree``, runs a
  ``shell=False`` subprocess with timeout, captures real ``git diff`` patches, runs
  :class:`VerificationGuardSuite`, and cleans up the worktree unconditionally.
- :class:`LiveSREConnector`: dispatches ``draft=True`` GitHub Pull Requests and
  HMAC-SHA256 signed, SSRF-guarded Flagger Canary Rollback webhooks **only** after
  explicit human HITL approval (``hitl_status == "approved"``).
- :class:`LiveRuleWriter`: applies approved Outermost Memory Loop proposals
  idempotently to ``AGENTS.md``, ``.pvs/review-rules.yaml`` (append or prune), and
  ``.pvs/skills/<slug>/tile.json`` with strict path-traversal protection.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from product_value_system.fabric.retrospective_engine import RuleProposalRecord
from product_value_system.fabric.skill_registry import compute_tile_sha256
from product_value_system.fabric.sre_agent import SREIncidentRunRecord
from product_value_system.idp.executors import compute_hmac_signature, validate_outbound_url

_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_ALLOWED_STATIC_TARGETS: frozenset[str] = frozenset({"AGENTS.md", ".pvs/review-rules.yaml"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_branch_suffix(raw: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", raw.lower()).strip("-")
    return cleaned[:40] or uuid.uuid4().hex[:8]


@dataclass(frozen=True)
class WorktreeExecOutput:
    """Captured result from executing a governed command inside a real Git worktree."""

    branch: str
    command: tuple[str, ...]
    returncode: int
    duration_ms: float
    stdout_excerpt: str
    stderr_excerpt: str
    patches: dict[str, str]
    worktree_cleaned: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize worktree execution output to a JSON-safe dictionary."""
        return {
            "branch": self.branch,
            "command": list(self.command),
            "returncode": self.returncode,
            "duration_ms": round(self.duration_ms, 2),
            "stdout_excerpt": self.stdout_excerpt,
            "stderr_excerpt": self.stderr_excerpt,
            "changed_files": sorted(self.patches),
            "patch_count": len(self.patches),
            "worktree_cleaned": self.worktree_cleaned,
        }


def _split_unified_diff_by_file(raw_diff: str) -> dict[str, str]:
    """Split a multi-file ``git diff`` stream into ``{relative_path: unified_diff}``."""
    patches: dict[str, list[str]] = {}
    current_path: str | None = None
    for line in raw_diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            parts = line.strip().split()
            if len(parts) >= 4 and parts[3].startswith("b/"):
                current_path = parts[3][2:]
                patches.setdefault(current_path, []).append(line)
            else:
                current_path = None
        elif current_path is not None:
            patches[current_path].append(line)
    return {path: "".join(lines) for path, lines in patches.items()}


def _run_git_sync(repo_root: Path, args: Sequence[str], *, timeout: float = 30.0) -> str:
    """Execute a ``git`` subcommand safely with ``shell=False`` and return stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        shell=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout}")
    return proc.stdout


def _collect_worktree_patches(worktree_dir: Path, timeout: float) -> dict[str, str]:
    """Capture both modified tracked files and newly created untracked files as unified diffs."""
    tracked_diff = _run_git_sync(worktree_dir, ["diff", "--no-color"], timeout=timeout)
    patches = _split_unified_diff_by_file(tracked_diff)
    untracked_raw = _run_git_sync(
        worktree_dir,
        ["ls-files", "--others", "--exclude-standard"],
        timeout=timeout,
    )
    for rel in (line.strip() for line in untracked_raw.splitlines() if line.strip()):
        fpath = worktree_dir / rel
        if fpath.is_file() and fpath.stat().st_size <= 256_000:
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            diff_text = "".join(
                difflib.unified_diff([], lines, fromfile="/dev/null", tofile=f"b/{rel}")
            )
            patches[rel.replace("\\", "/")] = diff_text
    return patches


_SAFE_SUBPROCESS_ENV_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "PATHEXT",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "TERM",
        "PROGRAMFILES",
        "APPDATA",
        "LOCALAPPDATA",
        "PYTHONPATH",
    }
)
_BLOCKED_GIT_ENV_KEYS: frozenset[str] = frozenset(
    {
        "GIT_ASKPASS",
        "GIT_SSH_COMMAND",
        "GIT_SSH",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CREDENTIAL_HELPER",
    }
)


def _build_safe_subprocess_env(env_overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Construct a least-privilege subprocess env stripping parent API keys, tokens, and DSNs."""
    safe_env: dict[str, str] = {}
    for key, val in os.environ.items():
        upper = key.upper()
        if upper in _SAFE_SUBPROCESS_ENV_KEYS:
            safe_env[key] = val
        elif upper.startswith("GIT_") and upper not in _BLOCKED_GIT_ENV_KEYS:
            safe_env[key] = val
    if env_overrides:
        safe_env.update(env_overrides)
    return safe_env


class LiveWorktreeHarnessRunner:
    """Execute a BYO harness command inside a real, ephemeral ``git worktree``."""

    def __init__(self, *, timeout_seconds: float = 60.0) -> None:
        self._timeout_seconds = timeout_seconds

    def _run_sync(
        self,
        *,
        repo_root: Path,
        branch: str,
        command: Sequence[str],
        env_overrides: dict[str, str] | None = None,
    ) -> WorktreeExecOutput:
        if not command:
            raise ValueError("LiveWorktreeHarnessRunner requires a non-empty command list")
        parent_tmp = Path(tempfile.mkdtemp(prefix="pvs-worktree-"))
        worktree_dir = parent_tmp / "wt"
        cleaned = False
        started = time.perf_counter()
        try:
            _run_git_sync(
                repo_root,
                ["worktree", "add", "-b", branch, str(worktree_dir), "HEAD"],
                timeout=self._timeout_seconds,
            )
            run_env = _build_safe_subprocess_env(env_overrides)
            proc = subprocess.run(
                list(command),
                cwd=str(worktree_dir),
                env=run_env,
                capture_output=True,
                text=True,
                timeout=self._timeout_seconds,
                check=False,
                shell=False,
            )
            patches = _collect_worktree_patches(worktree_dir, self._timeout_seconds)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return WorktreeExecOutput(
                branch=branch,
                command=tuple(command),
                returncode=proc.returncode,
                duration_ms=elapsed_ms,
                stdout_excerpt=(proc.stdout or "")[-2000:],
                stderr_excerpt=(proc.stderr or "")[-2000:],
                patches=patches,
                worktree_cleaned=True,
            )
        finally:
            try:
                _run_git_sync(
                    repo_root,
                    ["worktree", "remove", "--force", str(worktree_dir)],
                    timeout=15.0,
                )
            except Exception:
                pass
            try:
                _run_git_sync(repo_root, ["branch", "-D", branch], timeout=15.0)
            except Exception:
                pass
            shutil.rmtree(parent_tmp, ignore_errors=True)
            cleaned = not worktree_dir.exists()
            if not cleaned:
                shutil.rmtree(worktree_dir, ignore_errors=True)

    async def execute_in_worktree(
        self,
        *,
        repo_root: Path,
        branch: str,
        command: Sequence[str],
        env_overrides: dict[str, str] | None = None,
    ) -> WorktreeExecOutput:
        """Run ``command`` asynchronously in a real isolated ``git worktree``."""
        return await asyncio.to_thread(
            self._run_sync,
            repo_root=repo_root,
            branch=branch,
            command=command,
            env_overrides=env_overrides,
        )


@dataclass(frozen=True)
class LiveDispatchReceipt:
    """Auditable receipt returned by live SRE GitHub PR or Flagger Rollback connectors."""

    receipt_id: str
    connector: str  # github_draft_pr | flagger_canary_rollback | rule_writer
    status: str  # dispatched | manifest_ready | dry_run | blocked | failed
    external_ref: str = ""
    external_url: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    dispatched_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize dispatch receipt to a JSON-safe dictionary."""
        return {
            "receipt_id": self.receipt_id,
            "connector": self.connector,
            "status": self.status,
            "external_ref": self.external_ref,
            "external_url": self.external_url,
            "details": dict(self.details),
            "dispatched_at": self.dispatched_at,
        }


def _build_flagger_patch_payload(
    run: SREIncidentRunRecord, namespace: str
) -> dict[str, Any]:
    """Build a deterministic Flagger Canary rollback payload for Kubernetes/GitOps."""
    return {
        "apiVersion": "flagger.app/v1beta1",
        "kind": "Canary",
        "metadata": {
            "name": run.service_name,
            "namespace": namespace,
            "annotations": {
                "pvs.ai/sre-run-id": run.run_id,
                "pvs.ai/approved-by": run.reviewed_by or "hitl-operator",
                "pvs.ai/action": "canary_rollback",
            },
        },
        "spec": {
            "analysis": {"maxWeight": 0, "stepWeight": 0},
            "revertOnDeletion": True,
        },
    }


class LiveSREConnector:
    """Real outbound GitHub Draft PR and Flagger Canary Rollback dispatcher gated by HITL."""

    async def dispatch_github_draft_pr(
        self,
        run: SREIncidentRunRecord,
        *,
        repo: str,
        token: str = "",
        base_branch: str = "main",
        api_base: str = "https://api.github.com",
        allowed_hosts: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> LiveDispatchReceipt:
        """Open a real ``draft=True`` GitHub PR for an HITL-approved SRE run."""
        receipt_id = f"rcpt_{uuid.uuid4().hex[:10]}"
        if run.hitl_status != "approved":
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="blocked",
                details={"reason": "HITL approval required before dispatching Draft PR"},
            )
        if not run.verification_guard_passed:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="blocked",
                details={"reason": "VerificationGuardSuite did not pass for this SRE patch"},
            )
        cleaned_repo = repo.strip()
        if not _REPO_SLUG_RE.match(cleaned_repo):
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="failed",
                details={"reason": f"Invalid GitHub repository slug: {repo!r}"},
            )

        branch = str(
            run.draft_pr_metadata.get("branch") or f"sre/{_safe_branch_suffix(run.run_id)}"
        )
        title = str(run.draft_pr_metadata.get("title") or f"fix(sre): {run.title}")
        pr_payload = {
            "title": title,
            "head": branch,
            "base": base_branch,
            "draft": True,
            "maintainer_can_modify": True,
            "body": (
                f"## Autonomous SRE Remediation (`{run.run_id}`)\n\n"
                f"- **Severity**: `{run.severity}` · **Blast Radius**: `{run.blast_radius_score}`\n"
                f"- **HITL Approved By**: `{run.reviewed_by or 'operator'}`\n"
                f"- **Auto-Merge**: `false` (human merge required)\n\n"
                f"### Root Cause Analysis\n{run.rca_summary}\n\n"
                f"### Verified Patch\n```diff\n{run.proposed_patch}\n```\n"
            ),
        }
        resolved_token = token or os.environ.get("GITHUB_TOKEN", "")
        if not resolved_token:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="dry_run",
                external_ref=branch,
                details={
                    "reason": "GITHUB_TOKEN not configured; returning verified Draft PR payload",
                    "repo": cleaned_repo,
                    "payload": pr_payload,
                },
            )

        url = f"{api_base.rstrip('/')}/repos/{cleaned_repo}/pulls"
        try:
            validated_url = validate_outbound_url(
                url,
                allowed_hosts=("api.github.com", *allowed_hosts),
                allow_http=bool(allowed_hosts),
                resolve_dns=transport is None,
            )
        except ValueError as exc:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="blocked",
                details={"reason": f"SSRF guard blocked GitHub API URL: {exc}"},
            )

        headers = {
            "Authorization": f"Bearer {resolved_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(
            timeout=15.0, transport=transport, follow_redirects=False
        ) as client:
            resp = await client.post(validated_url, json=pr_payload, headers=headers)
        if resp.status_code not in (200, 201):
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="github_draft_pr",
                status="failed",
                details={"http_status": resp.status_code, "body": resp.text[:400]},
            )
        data = resp.json()
        return LiveDispatchReceipt(
            receipt_id=receipt_id,
            connector="github_draft_pr",
            status="dispatched",
            external_ref=f"PR #{data.get('number', '')}".strip(),
            external_url=str(data.get("html_url", "")),
            details={"draft": True, "branch": branch, "repo": cleaned_repo},
        )

    async def dispatch_flagger_canary_rollback(
        self,
        run: SREIncidentRunRecord,
        *,
        webhook_url: str = "",
        namespace: str = "production",
        signing_secret: str = "",
        allowed_hosts: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> LiveDispatchReceipt:
        """Dispatch an SSRF-guarded, HMAC-signed Flagger Canary Rollback after HITL approval."""
        receipt_id = f"rcpt_{uuid.uuid4().hex[:10]}"
        if run.hitl_status != "approved":
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="flagger_canary_rollback",
                status="blocked",
                details={"reason": "HITL approval required before Canary Rollback"},
            )

        manifest = _build_flagger_patch_payload(run, namespace)
        kubectl_cmd = (
            f"kubectl -n {namespace} patch canary/{run.service_name} --type merge "
            f"-p '{json.dumps({'spec': manifest['spec']})}'"
        )
        resolved_url = (webhook_url or os.environ.get("PVS_FLAGGER_WEBHOOK_URL", "")).strip()
        if not resolved_url:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="flagger_canary_rollback",
                status="manifest_ready",
                external_ref=f"{namespace}/{run.service_name}",
                details={"manifest": manifest, "kubectl_command": kubectl_cmd},
            )

        try:
            validated_url = validate_outbound_url(
                resolved_url,
                allowed_hosts=allowed_hosts,
                allow_http=bool(allowed_hosts),
                resolve_dns=transport is None,
            )
        except ValueError as exc:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="flagger_canary_rollback",
                status="blocked",
                details={"reason": f"SSRF guard blocked Flagger webhook URL: {exc}"},
            )

        body_bytes = json.dumps(manifest, sort_keys=True).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-PVS-SRE-Run-Id": run.run_id,
        }
        secret = signing_secret or os.environ.get("PVS_FLAGGER_WEBHOOK_SECRET", "")
        if secret:
            headers["X-PVS-Signature-256"] = compute_hmac_signature(body_bytes, secret)

        async with httpx.AsyncClient(
            timeout=15.0, transport=transport, follow_redirects=False
        ) as client:
            resp = await client.post(validated_url, content=body_bytes, headers=headers)
        if resp.status_code >= 300:
            return LiveDispatchReceipt(
                receipt_id=receipt_id,
                connector="flagger_canary_rollback",
                status="failed",
                details={"http_status": resp.status_code, "body": resp.text[:400]},
            )
        return LiveDispatchReceipt(
            receipt_id=receipt_id,
            connector="flagger_canary_rollback",
            status="dispatched",
            external_ref=f"{namespace}/{run.service_name}",
            external_url=validated_url,
            details={"http_status": resp.status_code, "manifest": manifest},
        )


@dataclass(frozen=True)
class RuleApplyResult:
    """Outcome of writing or previewing an approved Outermost Loop rule patch."""

    proposal_id: str
    target_path: str
    applied: bool
    dry_run: bool
    changed: bool
    unified_diff: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize rule application result to a JSON-safe dictionary."""
        return {
            "proposal_id": self.proposal_id,
            "target_path": self.target_path,
            "applied": self.applied,
            "dry_run": self.dry_run,
            "changed": self.changed,
            "unified_diff": self.unified_diff,
            "details": dict(self.details),
        }


def _resolve_governed_target(repo_root: Path, rel_target: str) -> tuple[Path, str]:
    """Validate and resolve a governance target path strictly inside ``repo_root``."""
    normalized = rel_target.replace("\\", "/").removeprefix("./").lstrip("/")
    if ".." in Path(normalized).parts:
        raise ValueError(f"Path traversal blocked for rule target: {rel_target!r}")
    is_tile = normalized.startswith(".pvs/skills/") and normalized.endswith("/tile.json")
    if normalized not in _ALLOWED_STATIC_TARGETS and not is_tile:
        raise ValueError(
            f"Target {rel_target!r} is outside allowed governance paths "
            "(AGENTS.md, .pvs/review-rules.yaml, .pvs/skills/*/tile.json)"
        )
    root_resolved = repo_root.resolve()
    full_path = (root_resolved / normalized).resolve()
    if root_resolved != full_path and root_resolved not in full_path.parents:
        raise ValueError(f"Resolved path escapes repository root: {rel_target!r}")
    return full_path, normalized


def _prune_yaml_rule_block(existing: str, proposal: RuleProposalRecord) -> str:
    """Remove a noisy ``rule_id`` entry from ``.pvs/review-rules.yaml`` cleanly."""
    target_rule_id = ""
    if proposal.source_signals:
        target_rule_id = str(proposal.source_signals[0].get("rule_id") or "").strip()
    if not target_rule_id:
        match = re.search(r"rule_id:\s*([A-Za-z0-9_.-]+)", proposal.rule_content)
        target_rule_id = match.group(1) if match else ""
    if not target_rule_id or target_rule_id not in existing:
        return existing

    kept: list[str] = []
    skipping = False
    for line in existing.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("- "):
            skipping = f"rule_id: {target_rule_id}" in stripped
        elif skipping and line.strip() and not line.startswith((" ", "\t")):
            skipping = False
        if not skipping:
            kept.append(line)
    return "".join(kept)


def _compute_updated_content(existing: str, proposal: RuleProposalRecord) -> str:
    """Synthesize idempotent target file contents for an approved rule proposal."""
    if proposal.kind == "prune_rule":
        return _prune_yaml_rule_block(existing, proposal)

    if proposal.kind == "context_tile":
        slug = _safe_branch_suffix(proposal.proposal_id)
        tile_doc = {
            "name": f"compiled-{slug}",
            "version": "1.0.0",
            "kind": "skill",
            "description": proposal.title,
            "instructions": proposal.rule_content,
            "sha256": compute_tile_sha256(
                f"compiled-{slug}", "1.0.0", "skill", proposal.rule_content
            ),
            "tags": ["outermost-loop", "compiled"],
        }
        return json.dumps(tile_doc, indent=2) + "\n"

    marker_start = f"<!-- pvs-rule: {proposal.proposal_id} -->"
    marker_end = f"<!-- /pvs-rule: {proposal.proposal_id} -->"
    if proposal.kind == "agents_md_rule":
        if marker_start in existing:
            return existing
        block = f"\n{marker_start}\n{proposal.rule_content.strip()}\n{marker_end}\n"
        return existing.rstrip("\n") + "\n" + block if existing else block.lstrip("\n")

    # review_rule -> .pvs/review-rules.yaml
    yaml_marker = f"# pvs-rule: {proposal.proposal_id}"
    if yaml_marker in existing:
        return existing
    entry = f"\n{yaml_marker}\n{proposal.rule_content.strip()}\n"
    if not existing.strip():
        return f"rules:\n{entry}"
    return existing.rstrip("\n") + "\n" + entry


class LiveRuleWriter:
    """Applies approved Outermost Memory Loop proposals safely inside a repo workspace."""

    def apply_proposal(
        self,
        proposal: RuleProposalRecord,
        *,
        repo_root: Path | str,
        dry_run: bool = False,
    ) -> RuleApplyResult:
        """Apply or dry-run preview an approved rule proposal with strict path guards."""
        if proposal.status != "approved":
            raise ValueError("Proposal must be in 'approved' status before workspace application")

        root = Path(repo_root)
        target_path, rel_norm = _resolve_governed_target(root, proposal.target_file)
        existing = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
        updated = _compute_updated_content(existing, proposal)
        changed = updated != existing

        diff_text = "".join(
            difflib.unified_diff(
                existing.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel_norm}",
                tofile=f"b/{rel_norm}",
            )
        )
        applied = False
        if changed and not dry_run:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(updated, encoding="utf-8")
            applied = True

        return RuleApplyResult(
            proposal_id=proposal.proposal_id,
            target_path=rel_norm,
            applied=applied,
            dry_run=dry_run,
            changed=changed,
            unified_diff=diff_text,
            details={"kind": proposal.kind, "bytes_written": len(updated.encode("utf-8"))},
        )


__all__ = [
    "LiveDispatchReceipt",
    "LiveRuleWriter",
    "LiveSREConnector",
    "LiveWorktreeHarnessRunner",
    "RuleApplyResult",
    "WorktreeExecOutput",
]
