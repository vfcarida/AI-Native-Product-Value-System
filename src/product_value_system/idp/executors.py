"""Production Self-Service Action external execution backends (Wave 15 / v5.6.0).

Provides SSRF-hardened outbound execution engines for Agentic IDP Self-Service Actions:
- ``webhook``: HMAC-SHA256 signed outbound HTTP webhook with SSRF protection, retry on
  transient 5xx errors, and signed async callback URL injection.
- ``github_workflow``: Real GitHub Actions ``workflow_dispatch`` trigger via
  ``GitHubAppClient`` installation token or ``GITHUB_TOKEN``.
- ``gitops_pr``: Real GitOps Draft Pull Request scaffolder via ``GitHubAppClient``
  (path-traversal guarded, human-only merge, linked back to the Software Catalog).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_WORKFLOW_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_METADATA_HOSTS = frozenset({"169.254.169.254", "metadata.google.internal", "metadata"})
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
DNSResolver = Callable[..., list[Any]]


@dataclass(frozen=True)
class ExternalExecutionResult:
    """Outcome returned by an external Self-Service Action backend."""

    status: str  # "in_progress" | "succeeded" | "failed"
    outputs: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)


def compute_hmac_signature(raw_body: bytes, secret: str) -> str:
    """Compute a ``sha256=<hex>`` HMAC-SHA256 signature over ``raw_body``."""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_hmac_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify a ``sha256=<hex>`` webhook or callback signature in constant time."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        return False
    expected = compute_hmac_signature(raw_body, secret)
    return hmac.compare_digest(provided, expected)


def _allowed_hosts_from_env(extra: tuple[str, ...] = ()) -> set[str]:
    """Build normalized hostname allowlist from ``PVS_WEBHOOK_ALLOWED_HOSTS``."""
    raw = os.environ.get("PVS_WEBHOOK_ALLOWED_HOSTS", "")
    hosts = {h.strip().lower() for h in raw.split(",") if h.strip()}
    hosts.update(h.strip().lower() for h in extra if h.strip())
    return hosts


def _is_blocked_ip_obj(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    """Return True when a parsed IPv4/IPv6 address is non-public or maps to a non-public IPv4."""
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        if _is_blocked_ip_obj(addr.ipv4_mapped):
            return True
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK:
        return True
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def _parse_ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse a literal IPv4/IPv6 host string, stripping IPv6 brackets and zone suffixes."""
    cleaned = host.strip("[]").split("%", 1)[0]
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return None


def _is_blocked_ip(host: str) -> bool:
    """Return True when ``host`` is a literal private, loopback, link-local, or reserved IP."""
    addr = _parse_ip_literal(host)
    return _is_blocked_ip_obj(addr) if addr is not None else False


def _validate_resolved_ips(host: str, resolver: DNSResolver | None) -> None:
    """Resolve ``host`` via DNS and reject any private, loopback, IMDS, or unresolvable target."""
    resolve_fn = resolver or socket.getaddrinfo
    try:
        records = resolve_fn(host, None)
    except OSError as exc:
        raise ValueError(f"DNS resolution failed for outbound host: {host!r}") from exc
    if not records:
        raise ValueError(f"DNS resolution returned no addresses for outbound host: {host!r}")
    for entry in records:
        sockaddr = entry[4] if len(entry) >= 5 else ()
        ip_str = str(sockaddr[0]).strip() if sockaddr else ""
        if not ip_str:
            continue
        if ip_str in _METADATA_HOSTS or _is_blocked_ip(ip_str):
            raise ValueError(f"DNS resolved {host!r} to blocked non-public IP address: {ip_str!r}")


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...] = (),
    allow_http: bool = False,
    resolve_dns: bool = True,
    resolver: DNSResolver | None = None,
) -> str:
    """Validate an outbound webhook/API URL against SSRF, DNS-rebinding, and IMDS attacks.

    Blocks loopback, link-local, cloud metadata endpoints, IPv4-mapped IPv6 IMDS, CGNAT,
    and RFC1918 private ranges — both as literal IPs and after DNS resolution — unless the
    exact non-metadata host is explicitly allowlisted via ``allowed_hosts`` or
    ``PVS_WEBHOOK_ALLOWED_HOSTS``.
    """
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError(f"Unsupported or malformed outbound URL: {url!r}")

    host = parsed.hostname.lower()
    if host in _METADATA_HOSTS:
        raise ValueError(f"Blocked cloud metadata endpoint: {host!r}")

    allowlist = _allowed_hosts_from_env(allowed_hosts)
    if host in allowlist:
        if parsed.scheme == "http" and not allow_http:
            raise ValueError(f"Unsupported or malformed outbound URL: {url!r}")
        return cleaned

    if parsed.scheme != "https":
        raise ValueError("Outbound URLs must use HTTPS unless host is allowlisted")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError(f"Blocked local outbound host: {host!r}")

    literal_ip = _parse_ip_literal(host)
    if literal_ip is not None:
        if _is_blocked_ip_obj(literal_ip):
            raise ValueError(f"Blocked non-public IP address: {host!r}")
        return cleaned

    if resolve_dns:
        _validate_resolved_ips(host, resolver)
    return cleaned


def _build_callback_url(action_run_id: str, public_api_url: str = "") -> str:
    """Build the async callback URL injected into external action dispatches."""
    base = (public_api_url or os.environ.get("PVS_PUBLIC_API_URL", "")).strip().rstrip("/")
    if not base:
        return f"/api/v1/idp/action-runs/{action_run_id}/callback"
    return f"{base}/api/v1/idp/action-runs/{action_run_id}/callback"


async def execute_webhook_backend(
    *,
    action_id: str,
    action_identifier: str,
    action_run_id: str,
    tenant_id: str,
    triggered_by: str,
    inputs: dict[str, Any],
    execution_config: dict[str, Any],
    signing_secret: str = "",
    public_api_url: str = "",
    allowed_hosts: tuple[str, ...] = (),
    transport: httpx.AsyncBaseTransport | None = None,
) -> ExternalExecutionResult:
    """Dispatch an HMAC-SHA256 signed JSON webhook with SSRF guard and 1 transient retry."""
    raw_url = str(execution_config.get("webhook_url") or execution_config.get("url") or "").strip()
    if not raw_url:
        return ExternalExecutionResult(
            status="failed",
            outputs={"error": "Missing webhook_url in execution_config"},
            logs=["Webhook dispatch aborted: execution_config.webhook_url is required."],
        )

    allow_http = bool(execution_config.get("allow_http") or allowed_hosts)
    try:
        url = validate_outbound_url(
            raw_url,
            allowed_hosts=allowed_hosts,
            allow_http=allow_http,
            resolve_dns=transport is None,
        )
    except ValueError as exc:
        return ExternalExecutionResult(
            status="failed",
            outputs={"error": str(exc)},
            logs=[f"SSRF guard blocked webhook URL: {exc}"],
        )

    callback_url = _build_callback_url(action_run_id, public_api_url)
    payload = {
        "event": "idp.self_service_action.triggered",
        "action_id": action_id,
        "action_identifier": action_identifier,
        "action_run_id": action_run_id,
        "tenant_id": tenant_id,
        "triggered_by": triggered_by,
        "inputs": inputs,
        "callback_url": callback_url,
    }
    raw_body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    secret = str(
        execution_config.get("signing_secret")
        or signing_secret
        or os.environ.get("PVS_ACTION_WEBHOOK_SECRET", "")
    ).strip()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "PVS-Agentic-IDP/5.6",
        "X-PVS-Action-Run-Id": action_run_id,
        "X-PVS-Tenant-Id": tenant_id,
    }
    if secret:
        headers["X-PVS-Signature-256"] = compute_hmac_signature(raw_body, secret)

    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(10.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    last_err = ""
    async with httpx.AsyncClient(**client_kwargs) as client:
        for attempt in (1, 2):
            try:
                resp = await client.post(url, content=raw_body, headers=headers)
                if 200 <= resp.status_code < 300:
                    sync_complete = bool(execution_config.get("sync_complete", False))
                    final_status = "succeeded" if sync_complete else "in_progress"
                    return ExternalExecutionResult(
                        status=final_status,
                        outputs={
                            "webhook_url": url,
                            "http_status": resp.status_code,
                            "callback_url": callback_url,
                            "signed": bool(secret),
                            "attempt": attempt,
                        },
                        logs=[
                            f"Dispatched signed webhook to {url} (HTTP {resp.status_code}, "
                            f"status={final_status})."
                        ],
                    )
                last_err = f"HTTP {resp.status_code}"
                if resp.status_code < 500:
                    break
            except Exception as exc:
                last_err = str(exc)

    return ExternalExecutionResult(
        status="failed",
        outputs={"webhook_url": url, "error": last_err},
        logs=[f"Webhook dispatch to {url} failed: {last_err}"],
    )


async def _resolve_github_token(github_app: Any | None) -> str:
    """Obtain a GitHub API token from ``GitHubAppClient`` or ``GITHUB_TOKEN``."""
    if github_app is not None and hasattr(github_app, "get_installation_token"):
        token = await github_app.get_installation_token()
        return str(token)
    return os.environ.get("GITHUB_TOKEN", "").strip()


def _validate_github_dispatch_params(
    execution_config: dict[str, Any], inputs: dict[str, Any]
) -> tuple[str, str, str, ExternalExecutionResult | None]:
    """Validate GitHub repository, workflow ID, and branch ref for ``workflow_dispatch``."""
    repo = str(execution_config.get("repo") or inputs.get("repo") or "").strip()
    workflow_id = str(
        execution_config.get("workflow_id") or execution_config.get("workflow") or ""
    ).strip()
    ref = str(execution_config.get("ref") or inputs.get("ref") or "main").strip()
    if not _REPO_RE.fullmatch(repo) or ".." in repo:
        return (
            repo,
            workflow_id,
            ref,
            ExternalExecutionResult(
                status="failed",
                outputs={"error": f"Invalid GitHub repository: {repo!r}"},
                logs=[f"GitHub workflow_dispatch aborted: invalid repo {repo!r}."],
            ),
        )
    if not _WORKFLOW_RE.fullmatch(workflow_id) or ".." in workflow_id:
        return (
            repo,
            workflow_id,
            ref,
            ExternalExecutionResult(
                status="failed",
                outputs={"error": f"Invalid workflow_id: {workflow_id!r}"},
                logs=[f"GitHub workflow_dispatch aborted: invalid workflow_id {workflow_id!r}."],
            ),
        )
    return repo, workflow_id, ref, None


async def execute_github_workflow_backend(
    *,
    action_run_id: str,
    inputs: dict[str, Any],
    execution_config: dict[str, Any],
    github_app: Any | None = None,
    public_api_url: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> ExternalExecutionResult:
    """Trigger a real GitHub Actions ``workflow_dispatch`` event."""
    repo, workflow_id, ref, validation_err = _validate_github_dispatch_params(
        execution_config, inputs
    )
    if validation_err is not None:
        return validation_err

    token = await _resolve_github_token(github_app)
    if not token:
        return ExternalExecutionResult(
            status="failed",
            outputs={"error": "GitHub credentials not configured (GitHubApp or GITHUB_TOKEN)"},
            logs=["GitHub workflow_dispatch requires GitHubAppClient or GITHUB_TOKEN."],
        )

    api_base = str(execution_config.get("api_base_url") or "https://api.github.com").rstrip("/")
    dispatch_url = f"{api_base}/repos/{repo}/actions/workflows/{workflow_id}/dispatches"
    try:
        dispatch_url = validate_outbound_url(
            dispatch_url,
            allowed_hosts=("api.github.com",),
            allow_http=transport is not None,
            resolve_dns=transport is None,
        )
    except ValueError as exc:
        return ExternalExecutionResult(
            status="failed",
            outputs={"repo": repo, "workflow_id": workflow_id, "error": str(exc)},
            logs=[f"SSRF guard blocked GitHub workflow URL: {exc}"],
        )
    callback_url = _build_callback_url(action_run_id, public_api_url)
    wf_inputs = {k: str(v) for k, v in inputs.items() if v is not None}
    wf_inputs["pvs_action_run_id"] = action_run_id
    wf_inputs["pvs_callback_url"] = callback_url

    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(15.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(
                dispatch_url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                json={"ref": ref, "inputs": wf_inputs},
            )
    except Exception as exc:
        return ExternalExecutionResult(
            status="failed",
            outputs={"repo": repo, "workflow_id": workflow_id, "error": str(exc)},
            logs=[f"GitHub workflow_dispatch error: {exc}"],
        )

    if resp.status_code in {200, 201, 202, 204}:
        return ExternalExecutionResult(
            status="in_progress",
            outputs={
                "repo": repo,
                "workflow_id": workflow_id,
                "ref": ref,
                "http_status": resp.status_code,
                "callback_url": callback_url,
            },
            logs=[
                f"Dispatched GitHub workflow '{workflow_id}' on {repo}@{ref} "
                f"(HTTP {resp.status_code}); awaiting callback."
            ],
        )
    return ExternalExecutionResult(
        status="failed",
        outputs={"repo": repo, "workflow_id": workflow_id, "http_status": resp.status_code},
        logs=[f"GitHub workflow_dispatch returned HTTP {resp.status_code}."],
    )


async def execute_gitops_pr_backend(
    *,
    action_title: str,
    action_run_id: str,
    inputs: dict[str, Any],
    execution_config: dict[str, Any],
    github_app: Any | None = None,
) -> ExternalExecutionResult:
    """Scaffold a real GitOps Draft Pull Request via ``GitHubAppClient``."""
    repo = str(execution_config.get("repo") or inputs.get("repo") or "").strip()
    if not _REPO_RE.fullmatch(repo) or ".." in repo:
        return ExternalExecutionResult(
            status="failed",
            outputs={"error": f"Invalid GitOps repository: {repo!r}"},
            logs=[f"GitOps PR scaffolder aborted: invalid repo {repo!r}."],
        )
    if github_app is None:
        return ExternalExecutionResult(
            status="failed",
            outputs={"error": "GitHubAppClient is not configured for GitOps PR scaffolding"},
            logs=["GitOps PR backend requires PVS_GITHUB_APP_ID/INSTALLATION_ID/PRIVATE_KEY_PEM."],
        )

    ident = str(inputs.get("identifier") or inputs.get("service_name") or action_run_id).strip()
    base_branch = str(execution_config.get("base_branch") or "main").strip()
    file_path = str(
        execution_config.get("target_path") or f"catalog/{ident}/service-manifest.json"
    ).strip()
    manifest_content = json.dumps(
        {
            "apiVersion": "pvs.io/v1",
            "kind": "ServiceScaffold",
            "metadata": {"name": ident, "action_run_id": action_run_id},
            "spec": inputs,
        },
        indent=2,
    )
    try:
        pr = await github_app.create_branch_commit_and_open_draft_pr(
            repo=repo,
            base_branch=base_branch,
            issue_key=ident,
            run_id=action_run_id,
            title=f"[Self-Service] {action_title}: {ident}",
            body=(
                f"Automated GitOps scaffold generated by Self-Service Action "
                f"`{action_title}` (`{action_run_id}`).\n\n"
                f"Human review is required before merge."
            ),
            files={file_path: manifest_content + "\n"},
        )
        pr_dict = pr.to_dict() if hasattr(pr, "to_dict") else dict(pr)
        return ExternalExecutionResult(
            status="succeeded",
            outputs={"draft_pr": pr_dict, "pr_url": pr_dict.get("html_url", "")},
            logs=[
                f"Opened Draft PR #{pr_dict.get('pr_number')} on {repo}: "
                f"{pr_dict.get('html_url', '')}"
            ],
        )
    except Exception as exc:
        return ExternalExecutionResult(
            status="failed",
            outputs={"repo": repo, "error": str(exc)},
            logs=[f"GitOps Draft PR creation failed: {exc}"],
        )


__all__ = [
    "ExternalExecutionResult",
    "compute_hmac_signature",
    "execute_github_workflow_backend",
    "execute_gitops_pr_backend",
    "execute_webhook_backend",
    "validate_outbound_url",
    "verify_hmac_signature",
]
