"""
Bidirectional Work Tracking Integration (Jira, Linear, GitHub Issues) for
synchronizing Kaizen backlog and blameless postmortem action items (EVO-P3-17).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

import httpx

from product_value_system.secrets.vault_client import resolve_secret


def sign_jira_webhook(body: bytes, secret: str) -> str:
    """Compute ``sha256=<hex>`` HMAC-SHA256 signature for Jira webhook payloads."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_jira_signature(
    body: bytes, signature_header: str | None, secret: str
) -> bool:
    """Verify Jira webhook HMAC-SHA256 signature in constant time."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        return False
    expected = sign_jira_webhook(body, secret)
    return hmac.compare_digest(provided, expected)


@dataclass(frozen=True)
class JiraRunTrigger:
    """Normalized run trigger extracted from an incoming Jira webhook payload."""

    issue_key: str
    project_key: str
    summary: str
    description: str
    reporter: str
    labels: tuple[str, ...] = ()
    squad_id: str | None = None
    repo_id: str | None = None


def _extract_jira_reporter(fields: dict[str, Any]) -> str:
    reporter_obj = fields.get("reporter") or {}
    for key in ("emailAddress", "displayName", "accountId"):
        val = reporter_obj.get(key)
        if val:
            return str(val).strip()
    return "jira-user"


def _extract_jira_scope_labels(labels: tuple[str, ...]) -> tuple[str | None, str | None]:
    squad_id: str | None = None
    repo_id: str | None = None
    for lbl in labels:
        low = lbl.lower()
        if low.startswith("squad:"):
            squad_id = lbl.split(":", 1)[1].strip() or None
        elif low.startswith("repo:"):
            repo_id = lbl.split(":", 1)[1].strip() or None
    return squad_id, repo_id


def parse_jira_trigger_event(
    payload: dict[str, Any],
    *,
    trigger_label: str = "pvs-ready",
) -> JiraRunTrigger | None:
    """
    Extract a ``JiraRunTrigger`` when the Jira webhook issue carries ``trigger_label``.
    Returns ``None`` if the issue is not opted in for automated Value Stream delivery.
    """
    issue = payload.get("issue")
    if not isinstance(issue, dict):
        return None
    fields = issue.get("fields") or {}
    if not isinstance(fields, dict):
        return None

    labels = tuple(str(lbl).strip() for lbl in (fields.get("labels") or []) if str(lbl).strip())
    if trigger_label and trigger_label.lower() not in {lbl.lower() for lbl in labels}:
        return None

    issue_key = str(issue.get("key") or "").strip()
    if not issue_key:
        return None
    project_obj = fields.get("project") or {}
    project_key = str(project_obj.get("key") or issue_key.split("-")[0]).strip()
    summary = str(fields.get("summary") or issue_key).strip()
    desc_raw = fields.get("description")
    description = desc_raw if isinstance(desc_raw, str) else str(desc_raw or "")
    reporter = _extract_jira_reporter(fields)
    squad_id, repo_id = _extract_jira_scope_labels(labels)

    return JiraRunTrigger(
        issue_key=issue_key,
        project_key=project_key,
        summary=summary,
        description=description,
        reporter=reporter,
        labels=labels,
        squad_id=squad_id,
        repo_id=repo_id,
    )


@dataclass
class WorkItem:
    """Canonical Kaizen or postmortem follow-up item synchronized with external trackers."""

    local_id: str
    title: str
    description: str
    status: str = "open"  # open, in_progress, done
    priority: str = "P2"
    source_type: str = "kaizen"  # kaizen, postmortem-action
    labels: list[str] = field(default_factory=list)
    external_id: str | None = None
    external_url: str | None = None
    provider: str = ""
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``WorkItem`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "local_id": self.local_id,
            "external_id": self.external_id,
            "external_url": self.external_url,
            "provider": self.provider,
            "title": self.title,
            "description": self.description,
            "status": self.status,
            "priority": self.priority,
            "source_type": self.source_type,
            "labels": list(self.labels),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True)
class SyncSummary:
    """Outcome summary for a bidirectional work-tracking sync pass."""

    provider: str
    created: int
    updated_remote: int
    updated_local: int
    errors: list[str] = field(default_factory=list)


@runtime_checkable
class WorkTrackerClient(Protocol):
    """Protocol for Jira, Linear, and GitHub Issues connectors."""

    @property
    def provider_name(self) -> str:
        """Return the provider name attribute for ``WorkTrackerClient``.

        Returns:
            str: Computed result of ``provider_name``.
        """
        ...

    async def create_issue(self, item: WorkItem) -> tuple[str, str]:
        """Create issue for ``WorkTrackerClient``.

        Args:
            item: Input value for item.

        Returns:
            tuple[str, str]: Computed result of ``create_issue``.
        """
        ...

    async def update_issue(self, item: WorkItem) -> None:
        """Update issue for ``WorkTrackerClient``.

        Args:
            item: Input value for item.
        """
        ...

    async def get_issue_status(self, external_id: str) -> str | None:
        """Retrieve issue status for ``WorkTrackerClient``.

        Args:
            external_id: Input value for external id.

        Returns:
            str | None: Computed result of ``get_issue_status``.
        """
        ...

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``WorkTrackerClient``."""
        ...


class JiraWorkTracker:
    """Jira Cloud REST API v3 client (supports Vault secret resolution & custom transport)."""

    _STATUS_MAP = {
        "to do": "open",
        "open": "open",
        "in progress": "in_progress",
        "done": "done",
        "closed": "done",
    }

    def __init__(
        self,
        *,
        base_url: str,
        project_key: str,
        email: str,
        api_token: str | None = None,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ) -> None:
        resolved = resolve_secret(
            vault_path="product-value-system/jira",
            key="api_token",
            env_vars=("JIRA_API_TOKEN",),
            explicit=api_token,
        )
        if not resolved:
            raise ValueError("Jira API token required")
        self.base_url = base_url.rstrip("/")
        self.project_key = project_key
        basic = base64.b64encode(f"{email}:{resolved}".encode()).decode("ascii")
        client_kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "headers": {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/json",
            },
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def provider_name(self) -> str:
        """Return the provider name attribute for ``JiraWorkTracker``.

        Returns:
            str: Computed result of ``provider_name``.
        """
        return "jira"

    async def create_issue(self, item: WorkItem) -> tuple[str, str]:
        """Create issue for ``JiraWorkTracker``.

        Args:
            item: Input value for item.

        Returns:
            tuple[str, str]: Computed result of ``create_issue``.
        """
        payload = {
            "fields": {
                "project": {"key": self.project_key},
                "summary": item.title,
                "description": item.description,
                "issuetype": {"name": "Task"},
                "labels": list({item.source_type, *item.labels}),
            }
        }
        resp = await self._client.post("/rest/api/3/issue", json=payload)
        resp.raise_for_status()
        data = resp.json()
        key = str(data.get("key") or data.get("id"))
        return key, f"{self.base_url}/browse/{key}"

    async def update_issue(self, item: WorkItem) -> None:
        """Update issue for ``JiraWorkTracker``.

        Args:
            item: Input value for item.
        """
        if not item.external_id:
            raise ValueError("Cannot update Jira issue without external_id")
        payload = {
            "fields": {
                "summary": item.title,
                "description": item.description,
                "labels": list({item.source_type, *item.labels}),
            }
        }
        resp = await self._client.put(f"/rest/api/3/issue/{item.external_id}", json=payload)
        resp.raise_for_status()

    async def get_issue_status(self, external_id: str) -> str | None:
        """Retrieve issue status for ``JiraWorkTracker``.

        Args:
            external_id: Input value for external id.

        Returns:
            str | None: Computed result of ``get_issue_status``.
        """
        resp = await self._client.get(
            f"/rest/api/3/issue/{external_id}",
            params={"fields": "status"},
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        raw_status = str(
            ((resp.json().get("fields") or {}).get("status") or {}).get("name", "")
        ).lower()
        return self._STATUS_MAP.get(raw_status, "open")

    async def add_comment(self, issue_key: str, comment_body: str) -> dict[str, Any]:
        """Post a comment (e.g. Draft PR link & governance summary) on a Jira issue."""
        resp = await self._client.post(
            f"/rest/api/3/issue/{issue_key}/comment",
            json={"body": comment_body},
        )
        resp.raise_for_status()
        return dict(resp.json()) if resp.content else {"issue_key": issue_key, "posted": True}

    async def transition_issue(self, issue_key: str, transition_id: str) -> None:
        """Transition a Jira issue workflow status (e.g. move to 'In Review')."""
        resp = await self._client.post(
            f"/rest/api/3/issue/{issue_key}/transitions",
            json={"transition": {"id": transition_id}},
        )
        resp.raise_for_status()

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``JiraWorkTracker``."""
        await self._client.aclose()


class LinearWorkTracker:
    """Linear GraphQL API work tracker client."""

    _STATE_TYPE_MAP = {
        "backlog": "open",
        "unstarted": "open",
        "started": "in_progress",
        "completed": "done",
        "canceled": "done",
    }

    def __init__(
        self,
        *,
        team_id: str,
        api_key: str | None = None,
        endpoint: str = "https://api.linear.app/graphql",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ) -> None:
        resolved = resolve_secret(
            vault_path="product-value-system/linear",
            key="api_key",
            env_vars=("LINEAR_API_KEY",),
            explicit=api_key,
        )
        if not resolved:
            raise ValueError("Linear API key required")
        self.team_id = team_id
        self.endpoint = endpoint
        client_kwargs: dict[str, Any] = {
            "headers": {
                "Authorization": resolved,
                "Content-Type": "application/json",
            },
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def provider_name(self) -> str:
        """Return the provider name attribute for ``LinearWorkTracker``.

        Returns:
            str: Computed result of ``provider_name``.
        """
        return "linear"

    async def create_issue(self, item: WorkItem) -> tuple[str, str]:
        """Create issue for ``LinearWorkTracker``.

        Args:
            item: Input value for item.

        Returns:
            tuple[str, str]: Computed result of ``create_issue``.
        """
        mutation = (
            "mutation($teamId: String!, $title: String!, $description: String) { "
            "issueCreate(input: { teamId: $teamId, title: $title, description: $description }) "
            "{ success issue { id identifier url } } }"
        )
        resp = await self._client.post(
            self.endpoint,
            json={
                "query": mutation,
                "variables": {
                    "teamId": self.team_id,
                    "title": item.title,
                    "description": item.description,
                },
            },
        )
        resp.raise_for_status()
        issue = ((resp.json().get("data") or {}).get("issueCreate") or {}).get("issue") or {}
        return str(issue.get("identifier") or issue.get("id")), str(issue.get("url", ""))

    async def update_issue(self, item: WorkItem) -> None:
        """Update issue for ``LinearWorkTracker``.

        Args:
            item: Input value for item.
        """
        if not item.external_id:
            raise ValueError("Cannot update Linear issue without external_id")
        mutation = (
            "mutation($id: String!, $title: String!, $description: String) { "
            "issueUpdate(id: $id, input: { title: $title, description: $description }) "
            "{ success } }"
        )
        resp = await self._client.post(
            self.endpoint,
            json={
                "query": mutation,
                "variables": {
                    "id": item.external_id,
                    "title": item.title,
                    "description": item.description,
                },
            },
        )
        resp.raise_for_status()

    async def get_issue_status(self, external_id: str) -> str | None:
        """Retrieve issue status for ``LinearWorkTracker``.

        Args:
            external_id: Input value for external id.

        Returns:
            str | None: Computed result of ``get_issue_status``.
        """
        query = "query($id: String!) { issue(id: $id) { state { type } } }"
        resp = await self._client.post(
            self.endpoint,
            json={"query": query, "variables": {"id": external_id}},
        )
        resp.raise_for_status()
        issue = (resp.json().get("data") or {}).get("issue")
        if not issue:
            return None
        state_type = str((issue.get("state") or {}).get("type", "")).lower()
        return self._STATE_TYPE_MAP.get(state_type, "open")

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``LinearWorkTracker``."""
        await self._client.aclose()


class GitHubIssuesWorkTracker:
    """GitHub Issues REST API client for Kaizen & postmortem follow-up sync."""

    def __init__(
        self,
        *,
        repo: str,
        token: str | None = None,
        base_url: str = "https://api.github.com",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ) -> None:
        resolved = resolve_secret(
            vault_path="product-value-system/github",
            key="token",
            env_vars=("GITHUB_TOKEN",),
            explicit=token,
        )
        if not resolved:
            raise ValueError("GitHub token required")
        self.repo = repo
        client_kwargs: dict[str, Any] = {
            "base_url": base_url.rstrip("/"),
            "headers": {
                "Authorization": f"Bearer {resolved}",
                "Accept": "application/vnd.github+json",
            },
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def provider_name(self) -> str:
        """Return the provider name attribute for ``GitHubIssuesWorkTracker``.

        Returns:
            str: Computed result of ``provider_name``.
        """
        return "github"

    async def create_issue(self, item: WorkItem) -> tuple[str, str]:
        """Create issue for ``GitHubIssuesWorkTracker``.

        Args:
            item: Input value for item.

        Returns:
            tuple[str, str]: Computed result of ``create_issue``.
        """
        resp = await self._client.post(
            f"/repos/{self.repo}/issues",
            json={
                "title": item.title,
                "body": item.description,
                "labels": list({item.source_type, *item.labels}),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["number"]), str(data.get("html_url", ""))

    async def update_issue(self, item: WorkItem) -> None:
        """Update issue for ``GitHubIssuesWorkTracker``.

        Args:
            item: Input value for item.
        """
        if not item.external_id:
            raise ValueError("Cannot update GitHub issue without external_id")
        gh_state = "closed" if item.status == "done" else "open"
        resp = await self._client.patch(
            f"/repos/{self.repo}/issues/{item.external_id}",
            json={"title": item.title, "body": item.description, "state": gh_state},
        )
        resp.raise_for_status()

    async def get_issue_status(self, external_id: str) -> str | None:
        """Retrieve issue status for ``GitHubIssuesWorkTracker``.

        Args:
            external_id: Input value for external id.

        Returns:
            str | None: Computed result of ``get_issue_status``.
        """
        resp = await self._client.get(f"/repos/{self.repo}/issues/{external_id}")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        state = str(resp.json().get("state", "open")).lower()
        return "done" if state == "closed" else "open"

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``GitHubIssuesWorkTracker``."""
        await self._client.aclose()


class BidirectionalWorkSync:
    """Synchronizes local Kaizen/postmortem work items bidirectionally with Jira/Linear/GitHub."""

    def __init__(self, tracker: WorkTrackerClient) -> None:
        self.tracker = tracker

    async def sync(self, items: list[WorkItem]) -> SyncSummary:
        """Execute sync for ``BidirectionalWorkSync``.

        Args:
            items: Input value for items.

        Returns:
            SyncSummary: Computed result of ``sync``.
        """
        created = 0
        updated_remote = 0
        updated_local = 0
        errors: list[str] = []

        for item in items:
            try:
                if not item.external_id:
                    ext_id, ext_url = await self.tracker.create_issue(item)
                    item.external_id = ext_id
                    item.external_url = ext_url
                    item.provider = self.tracker.provider_name
                    item.updated_at = datetime.now(UTC)
                    created += 1
                else:
                    remote_status = await self.tracker.get_issue_status(item.external_id)
                    if remote_status and remote_status != item.status:
                        item.status = remote_status
                        item.updated_at = datetime.now(UTC)
                        updated_local += 1
                    else:
                        await self.tracker.update_issue(item)
                        updated_remote += 1
            except Exception as exc:
                errors.append(f"{item.local_id}: {exc}")

        return SyncSummary(
            provider=self.tracker.provider_name,
            created=created,
            updated_remote=updated_remote,
            updated_local=updated_local,
            errors=errors,
        )
