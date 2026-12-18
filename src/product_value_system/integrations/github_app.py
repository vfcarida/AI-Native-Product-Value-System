"""
GitHub App async integration client for closed-loop software delivery (v3.4.0):
- RS256 App JWT signing -> short-lived Installation Access Token (1h) with least-privilege
  scopes (``contents:write``, ``pull_requests:write``, ``checks:write`` — NEVER merge)
- Safe branch creation (``pvs/<issue>-<run>``), path-traversal-guarded file commits,
  and strictly **Draft Pull Request** creation (``draft=True`` — merge is always human)
- Automated PR triage review comments & GitHub Check Runs
"""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

_BRANCH_SANITIZE_RE = re.compile(r"[^a-z0-9._-]+")


def sanitize_branch_slug(raw: str) -> str:
    """Convert an issue key or problem ID into a safe Git branch component."""
    cleaned = _BRANCH_SANITIZE_RE.sub("-", raw.strip().lower()).strip("-._")
    return cleaned[:48] or "task"


def _validate_repo_relpath(path: str) -> str:
    """Reject absolute paths or path traversal segments before committing to GitHub."""
    norm = path.strip().replace("\\", "/")
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        raise ValueError(f"Unsafe repository file path rejected: {path!r}")
    return norm


@dataclass(frozen=True)
class GitHubAppConfig:
    """GitHub App credentials and endpoint configuration."""

    app_id: str
    installation_id: str
    private_key_pem: str
    api_base_url: str = "https://api.github.com"


@dataclass(frozen=True)
class DraftPRResult:
    """Metadata of a newly created Draft Pull Request opened by the platform."""

    repo: str
    pr_number: int
    html_url: str
    branch_name: str
    base_branch: str
    head_sha: str
    draft: bool = True
    files_committed: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``DraftPRResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "repo": self.repo,
            "pr_number": self.pr_number,
            "html_url": self.html_url,
            "branch_name": self.branch_name,
            "base_branch": self.base_branch,
            "head_sha": self.head_sha,
            "draft": self.draft,
            "files_committed": list(self.files_committed),
        }


class GitHubAppClient:
    """
    Async GitHub App REST client enforcing least-privilege tokens and human-only merges.
    """

    LEAST_PRIVILEGE_PERMISSIONS: dict[str, str] = {
        "contents": "write",
        "pull_requests": "write",
        "checks": "write",
    }

    def __init__(
        self,
        config: GitHubAppConfig,
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ) -> None:
        if not config.app_id.strip() or not config.installation_id.strip():
            raise ValueError("GitHubAppConfig requires non-empty app_id and installation_id")
        if not config.private_key_pem.strip():
            raise ValueError("GitHubAppConfig requires private_key_pem")
        self.config = config
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0
        client_kwargs: dict[str, Any] = {
            "base_url": config.api_base_url.rstrip("/"),
            "headers": {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    def mint_app_jwt(self, *, now_ts: int | None = None) -> str:
        """Mint a 9-minute RS256 GitHub App JWT."""
        try:
            import jwt as pyjwt
        except ImportError as exc:
            raise ImportError(
                "PyJWT[crypto] is required for GitHub App RS256 authentication."
            ) from exc

        now = int(time.time()) if now_ts is None else int(now_ts)
        payload = {
            "iat": now - 60,
            "exp": now + 540,
            "iss": self.config.app_id,
        }
        return str(pyjwt.encode(payload, self.config.private_key_pem, algorithm="RS256"))

    async def get_installation_token(
        self,
        *,
        repositories: list[str] | None = None,
        force_refresh: bool = False,
    ) -> str:
        """Obtain (or reuse cached) least-privilege 1h Installation Access Token."""
        now = time.time()
        if not force_refresh and self._cached_token and now < (self._token_expires_at - 60.0):
            return self._cached_token

        app_jwt = self.mint_app_jwt(now_ts=int(now))
        body: dict[str, Any] = {"permissions": dict(self.LEAST_PRIVILEGE_PERMISSIONS)}
        if repositories:
            body["repositories"] = list(repositories)

        resp = await self._client.post(
            f"/app/installations/{self.config.installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {app_jwt}"},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()
        token = str(data.get("token") or "").strip()
        if not token:
            raise RuntimeError("GitHub installation access token response missing 'token'")

        expires_raw = data.get("expires_at")
        if isinstance(expires_raw, str) and expires_raw:
            exp_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            self._token_expires_at = exp_dt.timestamp()
        else:
            self._token_expires_at = now + 3500.0
        self._cached_token = token
        return token

    async def _auth_headers(self) -> dict[str, str]:
        token = await self.get_installation_token()
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _validate_repo(repo: str) -> str:
        clean = repo.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", clean) or ".." in clean:
            raise ValueError(f"Invalid GitHub repository identifier: {repo!r}")
        return clean

    async def post_pr_comment(
        self,
        *,
        repo: str,
        pr_number: int,
        body: str,
    ) -> dict[str, Any]:
        """Post a Pre-Human PR Triage or governance review comment on a Pull Request."""
        safe_repo = self._validate_repo(repo)
        headers = await self._auth_headers()
        resp = await self._client.post(
            f"/repos/{safe_repo}/issues/{pr_number}/comments",
            headers=headers,
            json={"body": body},
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def create_check_run(
        self,
        *,
        repo: str,
        head_sha: str,
        name: str,
        conclusion: str,
        title: str,
        summary: str,
    ) -> dict[str, Any]:
        """Publish a GitHub Check Run result on a commit SHA."""
        safe_repo = self._validate_repo(repo)
        headers = await self._auth_headers()
        resp = await self._client.post(
            f"/repos/{safe_repo}/check-runs",
            headers=headers,
            json={
                "name": name,
                "head_sha": head_sha,
                "status": "completed",
                "conclusion": conclusion,
                "completed_at": datetime.now(UTC).isoformat(),
                "output": {"title": title, "summary": summary},
            },
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def _lookup_existing_file_sha(
        self,
        safe_repo: str,
        rel_path: str,
        branch_name: str,
        headers: dict[str, str],
    ) -> str | None:
        """Return existing blob SHA for ``rel_path`` on ``branch_name`` if present.

        Returns ``None`` on HTTP 404, non-200 responses, or transport errors so
        creating new files works seamlessly alongside updating existing files.
        """
        try:
            resp = await self._client.get(
                f"/repos/{safe_repo}/contents/{rel_path}",
                headers=headers,
                params={"ref": branch_name},
            )
        except Exception:
            return None
        if resp.status_code != 200:
            return None
        try:
            payload = resp.json()
        except Exception:
            return None
        if isinstance(payload, dict) and payload.get("sha"):
            return str(payload["sha"])
        return None

    async def create_branch_commit_and_open_draft_pr(
        self,
        *,
        repo: str,
        base_branch: str,
        issue_key: str,
        run_id: str,
        title: str,
        body: str,
        files: dict[str, str],
    ) -> DraftPRResult:
        """
        Create ``pvs/<issue>-<run>`` branch, commit validated files, and open a
        **Draft Pull Request** (``draft=True`` enforced; merge is always human).
        """
        if not files:
            raise ValueError("Cannot open Draft PR with an empty file set")
        safe_repo = self._validate_repo(repo)
        validated_files = {_validate_repo_relpath(k): v for k, v in files.items()}
        headers = await self._auth_headers()

        # 1. Resolve base branch HEAD SHA
        ref_resp = await self._client.get(
            f"/repos/{safe_repo}/git/ref/heads/{base_branch}",
            headers=headers,
        )
        ref_resp.raise_for_status()
        base_sha = str((ref_resp.json().get("object") or {}).get("sha") or "")
        if not base_sha:
            raise RuntimeError(f"Could not resolve base SHA for {safe_repo}@{base_branch}")

        # 2. Create isolated feature branch
        branch_name = f"pvs/{sanitize_branch_slug(issue_key)}-{sanitize_branch_slug(run_id[:8])}"
        create_ref_resp = await self._client.post(
            f"/repos/{safe_repo}/git/refs",
            headers=headers,
            json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
        )
        create_ref_resp.raise_for_status()

        # 3. Commit each file onto the feature branch (preserving existing blob SHA if present)
        head_sha = base_sha
        committed_paths: list[str] = []
        for rel_path, content in validated_files.items():
            encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
            put_body: dict[str, Any] = {
                "message": f"feat({issue_key}): apply governed PVS patch to {rel_path}",
                "content": encoded,
                "branch": branch_name,
            }
            existing_sha = await self._lookup_existing_file_sha(
                safe_repo, rel_path, branch_name, headers
            )
            if existing_sha:
                put_body["sha"] = existing_sha
            put_resp = await self._client.put(
                f"/repos/{safe_repo}/contents/{rel_path}",
                headers=headers,
                json=put_body,
            )
            put_resp.raise_for_status()
            commit_obj = put_resp.json().get("commit") or {}
            if commit_obj.get("sha"):
                head_sha = str(commit_obj["sha"])
            committed_paths.append(rel_path)

        # 4. Open Draft PR (draft=True is invariant — auto-merge is prohibited)
        pr_resp = await self._client.post(
            f"/repos/{safe_repo}/pulls",
            headers=headers,
            json={
                "title": title,
                "body": body,
                "head": branch_name,
                "base": base_branch,
                "draft": True,
                "maintainer_can_modify": True,
            },
        )
        pr_resp.raise_for_status()
        pr_data = pr_resp.json()
        return DraftPRResult(
            repo=repo,
            pr_number=int(pr_data.get("number", 0)),
            html_url=str(pr_data.get("html_url", "")),
            branch_name=branch_name,
            base_branch=base_branch,
            head_sha=head_sha,
            draft=bool(pr_data.get("draft", True)),
            files_committed=tuple(committed_paths),
        )

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``GitHubAppClient``."""
        await self._client.aclose()
