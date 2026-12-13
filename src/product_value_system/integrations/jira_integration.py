"""
Jira Outcome Data Connector (W7-03 / CAP-003).

Extracts post-launch engineering and delivery outcome metrics from Jira REST API v3:
- Sprint implementation velocity (story points completed per sprint)
- Product launch readiness (epic completion percentage)
- Production defect density (bugs per 1,000 LOC)
- Deployment change failure rate (rollback/hotfix ratio)

Supports live HTTP execution via ``httpx.AsyncClient`` (with secret resolution via
``resolve_secret``) and injectable ``httpx.AsyncBaseTransport`` for zero-cost testing.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from product_value_system.secrets.vault_client import resolve_secret

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@dataclass(frozen=True)
class JiraOutcomeSnapshot:
    """Normalized post-launch metric snapshot retrieved from Jira."""

    project_key: str
    metric_name: str
    value: float
    sample_size: int
    window_days: int
    measured_at: datetime
    metadata: dict[str, Any]


class JiraOutcomeClient:
    """Async Jira REST API v3 client for post-launch outcome data collection."""

    def __init__(
        self,
        base_url: str = "https://jira.example.invalid",
        *,
        email: str | None = None,
        api_token: str | None = None,
        story_points_field: str = "customfield_10016",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_token = resolve_secret(
            vault_path="product-value-system/jira",
            key="api_token",
            env_vars=("JIRA_API_TOKEN",),
            explicit=api_token,
        )
        resolved_email = email or "pvs-outcomes@local.invalid"
        headers: dict[str, str] = {"Accept": "application/json", "Content-Type": "application/json"}
        if resolved_token:
            raw_auth = f"{resolved_email}:{resolved_token}".encode()
            headers["Authorization"] = f"Basic {base64.b64encode(raw_auth).decode('ascii')}"

        client_kwargs: dict[str, Any] = {
            "base_url": base_url.rstrip("/"),
            "headers": headers,
            "timeout": httpx.Timeout(timeout),
        }
        if transport is not None:
            client_kwargs["transport"] = transport

        self.base_url = base_url.rstrip("/")
        self.story_points_field = story_points_field
        self._client = httpx.AsyncClient(**client_kwargs)

    @staticmethod
    def _validate_project_key(project_key: str) -> str:
        cleaned = project_key.strip()
        if not _SAFE_KEY_RE.match(cleaned):
            raise ValueError(f"Unsafe Jira project key: {project_key!r}")
        return cleaned

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self._client.aclose()

    async def fetch_implementation_velocity(
        self,
        project_key: str,
        *,
        window_days: int = 60,
        sprints: int = 4,
    ) -> JiraOutcomeSnapshot:
        """Query completed story points over ``window_days`` and return points per sprint."""
        key = self._validate_project_key(project_key)
        since = (datetime.now(UTC) - timedelta(days=window_days)).strftime("%Y-%m-%d")
        jql = f'project = "{key}" AND statusCategory = Done AND resolved >= "{since}"'
        resp = await self._client.get(
            "/rest/api/3/search",
            params={"jql": jql, "fields": f"summary,status,{self.story_points_field}"},
        )
        resp.raise_for_status()
        issues = resp.json().get("issues", [])
        total_points = sum(
            float((issue.get("fields") or {}).get(self.story_points_field) or 0.0)
            for issue in issues
        )
        sprint_divisor = max(1, int(sprints))
        velocity = total_points / sprint_divisor
        return JiraOutcomeSnapshot(
            project_key=key,
            metric_name="implementation_velocity",
            value=round(velocity, 4),
            sample_size=len(issues),
            window_days=window_days,
            measured_at=datetime.now(UTC),
            metadata={
                "source": "jira_api",
                "total_story_points": total_points,
                "sprints": sprint_divisor,
            },
        )

    async def fetch_launch_readiness(
        self,
        project_key: str,
        *,
        epic_key: str | None = None,
        window_days: int = 90,
    ) -> JiraOutcomeSnapshot:
        """Compute feature completeness ratio (0.0–1.0) for launch epics."""
        key = self._validate_project_key(project_key)
        jql = f'project = "{key}"'
        if epic_key:
            safe_epic = self._validate_project_key(epic_key)
            jql += f' AND "Epic Link" = "{safe_epic}"'
        resp = await self._client.get(
            "/rest/api/3/search",
            params={"jql": jql, "fields": "status"},
        )
        resp.raise_for_status()
        issues = resp.json().get("issues", [])
        if not issues:
            completeness = 0.0
        else:
            done_count = sum(
                1
                for issue in issues
                if str(
                    ((issue.get("fields") or {}).get("status") or {})
                    .get("statusCategory", {})
                    .get("key", "")
                ).lower()
                == "done"
            )
            completeness = done_count / len(issues)
        return JiraOutcomeSnapshot(
            project_key=key,
            metric_name="product_launch_success_rate",
            value=round(completeness, 4),
            sample_size=len(issues),
            window_days=window_days,
            measured_at=datetime.now(UTC),
            metadata={"source": "jira_api", "epic_key": epic_key or "all"},
        )

    async def fetch_defect_rate(
        self,
        project_key: str,
        *,
        kloc_delivered: float = 10.0,
        window_days: int = 90,
    ) -> JiraOutcomeSnapshot:
        """Compute production defects per 1,000 LOC from Jira Bug issues."""
        key = self._validate_project_key(project_key)
        since = (datetime.now(UTC) - timedelta(days=window_days)).strftime("%Y-%m-%d")
        jql = (
            f'project = "{key}" AND issuetype = Bug '
            f'AND labels = "production" AND created >= "{since}"'
        )
        resp = await self._client.get(
            "/rest/api/3/search",
            params={"jql": jql, "fields": "priority,created"},
        )
        resp.raise_for_status()
        bugs = resp.json().get("issues", [])
        denom = max(0.1, float(kloc_delivered))
        rate = len(bugs) / denom
        return JiraOutcomeSnapshot(
            project_key=key,
            metric_name="production_defect_rate",
            value=round(rate, 4),
            sample_size=len(bugs),
            window_days=window_days,
            measured_at=datetime.now(UTC),
            metadata={"source": "jira_api", "bug_count": len(bugs), "kloc": denom},
        )


__all__ = [
    "JiraOutcomeClient",
    "JiraOutcomeSnapshot",
]
