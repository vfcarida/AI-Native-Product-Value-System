"""Live Ocean-style Pull & Webhook Data Ingestion Engine (Wave 15 / v5.6.0).

Extends the deterministic JQ/path mapper in ``idp/evaluator.py`` with live remote
pull connectors and signed webhook ingestion:
- ``github``: pulls live repository metadata from GitHub REST API (``/orgs/{org}/repos``
  or ``/repos/{owner}/{repo}``).
- ``prometheus``: pulls live instant vector metrics from Prometheus HTTP API
  (``/api/v1/query``).
- ``http_json`` / ``kubernetes``: SSRF-validated JSON endpoint ingestion.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

import httpx

from product_value_system.idp.evaluator import apply_integration_mapping
from product_value_system.idp.executors import validate_outbound_url
from product_value_system.persistence.idp_models import (
    CatalogEntityRecord,
    IntegrationRecord,
    now_iso,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LivePullResult:
    """Result of fetching live upstream payload(s) for an Ocean exporter."""

    source: str  # "live" | "sample_fallback"
    payloads: list[dict[str, Any]]
    warning: str = ""


async def _pull_github_payloads(
    config: dict[str, Any],
    *,
    github_app: Any | None,
    transport: httpx.AsyncBaseTransport | None,
) -> list[dict[str, Any]]:
    """Fetch live repository records from the GitHub REST API."""
    token = ""
    if github_app is not None and hasattr(github_app, "get_installation_token"):
        token = str(await github_app.get_installation_token())
    if not token:
        token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GitHub live pull requires GitHubAppClient or GITHUB_TOKEN")

    api_base = str(config.get("api_base_url") or "https://api.github.com").rstrip("/")
    org = str(config.get("org") or "").strip()
    repo = str(config.get("repo") or "").strip()
    if repo:
        url = f"{api_base}/repos/{repo}"
    elif org:
        url = f"{api_base}/orgs/{org}/repos?per_page=25&sort=updated"
    else:
        raise RuntimeError("GitHub live pull requires config.org or config.repo")

    client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(12.0)}
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        resp.raise_for_status()
        body = resp.json()

    items = body if isinstance(body, list) else [body]
    return [item for item in items if isinstance(item, dict)]


async def _pull_prometheus_payloads(
    config: dict[str, Any],
    *,
    allowed_hosts: tuple[str, ...],
    transport: httpx.AsyncBaseTransport | None,
) -> list[dict[str, Any]]:
    """Fetch live instant metrics from Prometheus ``/api/v1/query``."""
    base_url = str(
        config.get("prometheus_url") or os.environ.get("PVS_PROMETHEUS_URL", "")
    ).strip()
    promql = str(config.get("query") or "up").strip()
    if not base_url:
        raise RuntimeError(
            "Prometheus live pull requires config.prometheus_url or PVS_PROMETHEUS_URL"
        )

    query_url = f"{base_url.rstrip('/')}/api/v1/query"
    validate_outbound_url(
        query_url,
        allowed_hosts=allowed_hosts,
        allow_http=bool(config.get("allow_http") or allowed_hosts),
        resolve_dns=transport is None,
    )

    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(10.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.get(query_url, params={"query": promql})
        resp.raise_for_status()
        data = resp.json()

    results = data.get("data", {}).get("result", []) if isinstance(data, dict) else []
    payloads: list[dict[str, Any]] = []
    for entry in results:
        if not isinstance(entry, dict):
            continue
        metric = entry.get("metric") or {}
        raw_val = entry.get("value")
        numeric = float(raw_val[1]) if isinstance(raw_val, list) and len(raw_val) >= 2 else 0.0
        payloads.append({"metric": metric, "value": numeric, "query": promql})
    return payloads


def _normalize_json_payloads(body: Any) -> list[dict[str, Any]]:
    """Normalize a JSON object, list, or Kubernetes ``{items: [...]}`` payload into dict records."""
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    if isinstance(body, dict) and isinstance(body.get("items"), list):
        return [item for item in body["items"] if isinstance(item, dict)]
    return [body] if isinstance(body, dict) else []


async def _pull_http_json_payloads(
    config: dict[str, Any],
    *,
    allowed_hosts: tuple[str, ...],
    transport: httpx.AsyncBaseTransport | None,
) -> list[dict[str, Any]]:
    """Fetch live JSON object(s) from an SSRF-validated HTTP endpoint."""
    endpoint = str(config.get("endpoint_url") or config.get("url") or "").strip()
    if not endpoint:
        raise RuntimeError("HTTP JSON live pull requires config.endpoint_url")
    validate_outbound_url(
        endpoint,
        allowed_hosts=allowed_hosts,
        allow_http=bool(config.get("allow_http") or allowed_hosts),
        resolve_dns=transport is None,
    )

    headers: dict[str, str] = {"Accept": "application/json"}
    bearer_env = str(config.get("bearer_env_var") or "").strip()
    if bearer_env and os.environ.get(bearer_env):
        headers["Authorization"] = f"Bearer {os.environ[bearer_env].strip()}"

    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(10.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.get(endpoint, headers=headers)
        resp.raise_for_status()
        return _normalize_json_payloads(resp.json())


async def pull_live_integration_payloads(
    integration: IntegrationRecord,
    *,
    mode: str = "auto",
    pull_config: dict[str, Any] | None = None,
    github_app: Any | None = None,
    allowed_hosts: tuple[str, ...] = (),
    transport: httpx.AsyncBaseTransport | None = None,
) -> LivePullResult:
    """Resolve upstream payloads using live pull connectors or sample fallback.

    Args:
        integration: Ocean exporter record containing kind and ``sample_payload``.
        mode: ``"sample"`` (force sample_payload), ``"live"`` (require real upstream pull),
            or ``"auto"`` (try live pull if pull config exists, else fall back cleanly).
        pull_config: Optional live connector parameters (``org``, ``repo``, ``prometheus_url``,
            ``endpoint_url``, etc.).
        github_app: Optional ``GitHubAppClient`` for GitHub live pull.
        allowed_hosts: Extra SSRF allowlist hosts (for internal clusters or tests).
        transport: Optional ``httpx.AsyncBaseTransport`` for test injection.
    """
    cfg = dict(pull_config or {})
    if mode == "sample":
        return LivePullResult(source="sample_fallback", payloads=[integration.sample_payload])

    kind = integration.kind.lower()
    has_live_cfg = bool(
        cfg.get("org")
        or cfg.get("repo")
        or cfg.get("prometheus_url")
        or cfg.get("endpoint_url")
        or cfg.get("url")
    )
    if mode == "auto" and not has_live_cfg:
        return LivePullResult(source="sample_fallback", payloads=[integration.sample_payload])

    try:
        if "github" in kind:
            payloads = await _pull_github_payloads(
                cfg, github_app=github_app, transport=transport
            )
        elif "prometheus" in kind or "datadog" in kind:
            payloads = await _pull_prometheus_payloads(
                cfg, allowed_hosts=allowed_hosts, transport=transport
            )
        else:
            payloads = await _pull_http_json_payloads(
                cfg, allowed_hosts=allowed_hosts, transport=transport
            )
        return LivePullResult(source="live", payloads=payloads)
    except Exception as exc:
        if mode == "live":
            raise
        logger.warning(
            "Live pull degraded for %s (%s); using sample_payload", integration.kind, exc
        )
        return LivePullResult(
            source="sample_fallback",
            payloads=[integration.sample_payload],
            warning=str(exc),
        )


async def ingest_mapped_payloads(
    *,
    idp_store: Any,
    integration: IntegrationRecord,
    tenant_id: str,
    payloads: list[dict[str, Any]],
    source_label: str = "sync",
) -> tuple[list[str], IntegrationRecord]:
    """Map one or more raw payloads through an integration's YAML and upsert Catalog entities."""
    synced_ids: list[str] = []
    for raw_payload in payloads:
        result = apply_integration_mapping(
            integration.mapping_yaml,
            raw_payload,
            target_blueprint_id=integration.target_blueprint_id,
        )
        if not result["valid"]:
            err_msg = str(result["errors"][0]["message"])
            integration.last_error = err_msg
            integration.event_log.append({"ts": now_iso(), "level": "error", "message": err_msg})
            await idp_store.upsert_integration(integration)
            raise ValueError(err_msg)

        for item in result["entities"]:
            existing = await idp_store.get_entity(
                item["blueprint_id"], item["identifier"], tenant_id=tenant_id
            )
            merged_props = (
                {**existing.properties, **item["properties"]}
                if existing is not None
                else item["properties"]
            )
            saved_ent = await idp_store.upsert_entity(
                CatalogEntityRecord(
                    entity_id=f"{tenant_id}:{item['blueprint_id']}:{item['identifier']}",
                    tenant_id=tenant_id,
                    blueprint_id=item["blueprint_id"],
                    identifier=item["identifier"],
                    title=item["title"],
                    team=item["team"] or (existing.team if existing else ""),
                    properties=merged_props,
                    relations=existing.relations if existing else {},
                    docs_markdown=existing.docs_markdown if existing else "",
                    ttl_expires_at=existing.ttl_expires_at if existing else None,
                    created_by=f"integration:{integration.kind}:{source_label}",
                )
            )
            synced_ids.append(saved_ent.identifier)

    integration.entities_synced = len(synced_ids)
    integration.last_sync_at = now_iso()
    integration.last_error = ""
    integration.event_log.append(
        {
            "ts": integration.last_sync_at,
            "level": "info",
            "message": f"[{source_label}] Synced {len(synced_ids)} entity(ies): "
            f"{', '.join(synced_ids[:10])}",
        }
    )
    saved_int = await idp_store.upsert_integration(integration)
    return synced_ids, saved_int


__all__ = [
    "LivePullResult",
    "ingest_mapped_payloads",
    "pull_live_integration_payloads",
]
