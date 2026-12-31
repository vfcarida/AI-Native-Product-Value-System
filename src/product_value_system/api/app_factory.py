"""
Production ASGI composition root with FastAPI lifespan management (EVO-P3-01).

Wires together all production subsystems into a single runnable ASGI app:
- Real database connectivity (PostgreSQL HA via ``DATABASE_URL`` or SQLite WAL)
- Real ``/health/ready`` and ``/health/startup`` probes (returns 503 if DB down)
- Live ``/health/metrics-summary`` connection pool telemetry
- OpenTelemetry distributed tracing initialization (``init_tracing()``)
- Immutable HMAC-signed ``AuditLogger`` & ``GDPRHandler`` (``/api/v1/audit/*``)
- Non-punitive SPACE/DORA ``DevXTracker`` (``/devx``)
- Multi-tenant Control Plane REST API (``/api/v1/runs``, ``/approve``, ``/agents``)
- Graceful connection pool draining on ``SIGTERM``
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from product_value_system.api.auth import (
    DEFAULT_ROLE_PERMISSIONS,
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    JWKSKeyResolver,
    OIDCGroupMappingConfig,
    TenantContext,
)
from product_value_system.api.health import create_app
from product_value_system.api.routes.audit import AuditPrincipal
from product_value_system.api.routes.finops import create_finops_router
from product_value_system.api.routes.protocols import create_protocols_router
from product_value_system.api.routes.runs import create_control_plane_router
from product_value_system.api.routes.squads import create_platform_catalog_router
from product_value_system.api.worker import (
    DurableRunWorker,
    LiveAgentStageExecutor,
    PostgresRunJobQueue,
    RunEventBus,
    RunJobQueue,
    SQLiteRunJobQueue,
    StageExecutor,
)
from product_value_system.compliance.audit_logger import (
    AuditLogger,
    AuditStore,
    DeferredPostgresAuditStore,
    DeferredSQLiteAuditStore,
    InMemoryAuditStore,
)
from product_value_system.compliance.gdpr_handler import GDPRHandler
from product_value_system.compliance.signing import generate_signing_key
from product_value_system.finops.distributed_budget import (
    DistributedFinOpsBudget,
    FinOpsLedgerStore,
    PostgresFinOpsLedgerStore,
    SQLiteFinOpsLedgerStore,
)
from product_value_system.harness.tools import ToolRegistry
from product_value_system.metrics.devx_tracker import DevXTracker
from product_value_system.monitoring.metrics import PVSMetrics
from product_value_system.observability.tracing import init_tracing
from product_value_system.persistence.platform_store import (
    PlatformCatalogStore,
    PostgresPlatformCatalogStore,
    SQLitePlatformCatalogStore,
)
from product_value_system.persistence.postgres import PostgresDatabase
from product_value_system.persistence.run_store import (
    DurableRunStore,
    PostgresDurableRunStore,
    SQLiteDurableRunStore,
)
from product_value_system.policy.engine import PolicyEngine
from product_value_system.protocols.a2a import A2ARegistry, A2ATaskDispatcher
from product_value_system.protocols.mcp import MCPServer

logger = logging.getLogger(__name__)


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ProductionSettings:
    """Environment-driven settings for the production ASGI control plane."""

    database_url: str = ""
    redis_url: str = ""
    metrics_api_key: str = ""
    jwt_secret: str = ""
    jwt_public_key: str = ""
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    jwks_url: str = ""
    jwks_cache_ttl_seconds: float = 300.0
    audit_signing_key: str = ""
    github_webhook_secret: str = ""
    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key_pem: str = ""
    slack_signing_secret: str = ""
    jira_webhook_secret: str = ""
    jira_trigger_label: str = "pvs-ready"
    action_webhook_secret: str = ""
    ocean_webhook_secret: str = ""
    public_api_url: str = ""
    sla_alert_webhook_url: str = ""
    enable_idp_scheduler: bool = True
    idp_scheduler_interval_seconds: float = 60.0
    enable_devx: bool = True
    enable_audit: bool = True
    enable_tracing: bool = True
    enable_control_plane: bool = True
    enable_protocols: bool = True
    enable_integrations: bool = True
    enable_platform_catalog: bool = True
    enable_finops: bool = True
    enable_feature_flags: bool = True
    enable_fabric: bool = True
    enable_product_platform: bool = True
    enable_worker: bool = True
    repo_root: str = ""
    workflow_engine: str = "local"
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "pvs-value-stream"
    temporal_api_key: str = ""
    worker_executor: str = "mock"
    model_provider: str = "auto"
    allow_anonymous_dev: bool = False
    rate_limit_per_minute: int = 120
    api_keys: dict[str, TenantContext] = field(default_factory=dict)
    audit_principals: dict[str, AuditPrincipal] = field(default_factory=dict)
    oidc_group_map: dict[str, dict[str, str]] = field(default_factory=dict)
    oidc_default_squad: str = ""
    gdpr_export_dir: Path = field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "pvs-gdpr-exports"
    )

    @staticmethod
    def _parse_api_keys(
        raw_keys: str,
    ) -> tuple[dict[str, TenantContext], dict[str, AuditPrincipal]]:
        """Parse ``PVS_API_KEYS_JSON`` into control-plane and audit principal maps."""
        api_keys: dict[str, TenantContext] = {}
        audit_principals: dict[str, AuditPrincipal] = {}
        if not raw_keys:
            return api_keys, audit_principals
        try:
            parsed = json.loads(raw_keys)
        except json.JSONDecodeError as exc:
            logger.warning("Ignoring malformed PVS_API_KEYS_JSON: %s", exc)
            return api_keys, audit_principals
        if not isinstance(parsed, dict):
            return api_keys, audit_principals
        for key_val, meta in parsed.items():
            if not isinstance(meta, dict):
                continue
            role = str(meta.get("role", "developer")).lower()
            perms_raw = meta.get("permissions")
            perms = (
                frozenset(str(p) for p in perms_raw)
                if isinstance(perms_raw, list)
                else DEFAULT_ROLE_PERMISSIONS.get(role, DEFAULT_ROLE_PERMISSIONS["viewer"])
            )
            user_id = str(meta.get("user_id", "api-user"))
            api_keys[str(key_val)] = TenantContext(
                tenant_id=str(meta.get("tenant_id", "default")),
                user_id=user_id,
                role=role,
                permissions=perms,
                auth_method="api_key",
            )
            audit_principals[str(key_val)] = AuditPrincipal(
                user_id=user_id, role=role, permissions=perms
            )
        return api_keys, audit_principals

    @staticmethod
    def _parse_oidc_group_map(raw_groups: str) -> dict[str, dict[str, str]]:
        """Parse ``PVS_OIDC_GROUP_MAP_JSON`` into squad/role mapping entries."""
        oidc_group_map: dict[str, dict[str, str]] = {}
        if not raw_groups:
            return oidc_group_map
        try:
            parsed_groups = json.loads(raw_groups)
        except json.JSONDecodeError as exc:
            logger.warning("Ignoring malformed PVS_OIDC_GROUP_MAP_JSON: %s", exc)
            return oidc_group_map
        if not isinstance(parsed_groups, dict):
            return oidc_group_map
        for grp_name, mapping in parsed_groups.items():
            if isinstance(mapping, dict):
                oidc_group_map[str(grp_name)] = {str(k): str(v) for k, v in mapping.items()}
        return oidc_group_map

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ProductionSettings:
        """Build ``ProductionSettings`` from environment variables."""
        environ = os.environ if env is None else env
        default_sqlite = str(Path(tempfile.gettempdir()) / "pvs-control-plane.db")
        db_url = environ.get("DATABASE_URL") or f"sqlite:///{default_sqlite}"
        api_keys, audit_principals = cls._parse_api_keys(
            environ.get("PVS_API_KEYS_JSON", "").strip()
        )
        oidc_group_map = cls._parse_oidc_group_map(
            environ.get("PVS_OIDC_GROUP_MAP_JSON", "").strip()
        )
        raw_wf = environ.get("PVS_WORKFLOW_ENGINE", "local").strip().lower()
        workflow_engine_mode = raw_wf if raw_wf in {"local", "temporal"} else "local"
        raw_executor = environ.get("PVS_WORKER_EXECUTOR", "mock").strip().lower()
        worker_executor = (
            raw_executor if raw_executor in {"mock", "live", "orchestrated"} else "mock"
        )
        model_provider = environ.get("PVS_MODEL_PROVIDER", "auto").strip().lower() or "auto"

        return cls(
            database_url=db_url,
            redis_url=environ.get("REDIS_URL", ""),
            metrics_api_key=environ.get("PVS_METRICS_API_KEY", ""),
            jwt_secret=environ.get("PVS_JWT_SECRET", ""),
            jwt_public_key=environ.get("PVS_JWT_PUBLIC_KEY", ""),
            jwt_issuer=environ.get("PVS_JWT_ISSUER") or None,
            jwt_audience=environ.get("PVS_JWT_AUDIENCE") or None,
            jwks_url=environ.get("PVS_JWKS_URL", ""),
            jwks_cache_ttl_seconds=float(environ.get("PVS_JWKS_CACHE_TTL_SECONDS", "300")),
            audit_signing_key=environ.get("PVS_AUDIT_SIGNING_KEY", ""),
            github_webhook_secret=environ.get("PVS_GITHUB_WEBHOOK_SECRET", ""),
            github_app_id=environ.get("PVS_GITHUB_APP_ID", ""),
            github_installation_id=environ.get("PVS_GITHUB_INSTALLATION_ID", ""),
            github_private_key_pem=environ.get("PVS_GITHUB_PRIVATE_KEY_PEM", ""),
            slack_signing_secret=environ.get("PVS_SLACK_SIGNING_SECRET", ""),
            jira_webhook_secret=environ.get("PVS_JIRA_WEBHOOK_SECRET", ""),
            jira_trigger_label=environ.get("PVS_JIRA_TRIGGER_LABEL", "pvs-ready"),
            action_webhook_secret=environ.get("PVS_ACTION_WEBHOOK_SECRET", ""),
            ocean_webhook_secret=environ.get("PVS_OCEAN_WEBHOOK_SECRET", ""),
            public_api_url=environ.get("PVS_PUBLIC_API_URL", ""),
            sla_alert_webhook_url=environ.get("PVS_SLA_ALERT_WEBHOOK_URL", ""),
            enable_idp_scheduler=_parse_bool(environ.get("PVS_ENABLE_IDP_SCHEDULER"), True),
            idp_scheduler_interval_seconds=float(
                environ.get("PVS_IDP_SCHEDULER_INTERVAL_SECONDS", "60")
            ),
            enable_devx=_parse_bool(environ.get("PVS_ENABLE_DEVX"), True),
            enable_audit=_parse_bool(environ.get("PVS_ENABLE_AUDIT"), True),
            enable_tracing=_parse_bool(environ.get("PVS_ENABLE_TRACING"), True),
            enable_control_plane=_parse_bool(environ.get("PVS_ENABLE_CONTROL_PLANE"), True),
            enable_protocols=_parse_bool(environ.get("PVS_ENABLE_PROTOCOLS"), True),
            enable_integrations=_parse_bool(environ.get("PVS_ENABLE_INTEGRATIONS"), True),
            enable_platform_catalog=_parse_bool(environ.get("PVS_ENABLE_PLATFORM_CATALOG"), True),
            enable_finops=_parse_bool(environ.get("PVS_ENABLE_FINOPS"), True),
            enable_feature_flags=_parse_bool(environ.get("PVS_ENABLE_FEATURE_FLAGS"), True),
            enable_fabric=_parse_bool(environ.get("PVS_ENABLE_FABRIC"), True),
            enable_product_platform=_parse_bool(environ.get("PVS_ENABLE_PRODUCT_PLATFORM"), True),
            enable_worker=_parse_bool(environ.get("PVS_ENABLE_WORKER"), True),
            repo_root=environ.get("PVS_REPO_ROOT", ""),
            workflow_engine=workflow_engine_mode,
            temporal_address=environ.get("TEMPORAL_ADDRESS", "localhost:7233"),
            temporal_namespace=environ.get("TEMPORAL_NAMESPACE", "default"),
            temporal_task_queue=environ.get("TEMPORAL_TASK_QUEUE", "pvs-value-stream"),
            temporal_api_key=environ.get("TEMPORAL_API_KEY", ""),
            worker_executor=worker_executor,
            model_provider=model_provider,
            allow_anonymous_dev=_parse_bool(environ.get("PVS_ALLOW_ANONYMOUS_DEV"), False),
            rate_limit_per_minute=int(environ.get("PVS_RATE_LIMIT_PER_MINUTE", "120")),
            api_keys=api_keys,
            audit_principals=audit_principals,
            oidc_group_map=oidc_group_map,
            oidc_default_squad=environ.get("PVS_OIDC_DEFAULT_SQUAD", "").strip(),
        )


def _build_run_store(database_url: str) -> DurableRunStore:
    if database_url.startswith(("postgresql://", "postgres://")):
        pg_db = PostgresDatabase.from_env(dsn=database_url)
        return PostgresDurableRunStore(pg_db)
    if database_url == ":memory:":
        return SQLiteDurableRunStore(":memory:")
    sqlite_path = database_url.removeprefix("sqlite:///")
    return SQLiteDurableRunStore(sqlite_path)


def _build_job_queue(database_url: str, store: DurableRunStore) -> RunJobQueue:
    if isinstance(store, PostgresDurableRunStore):
        return PostgresRunJobQueue(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteRunJobQueue(str(store_path))
    if database_url == ":memory:":
        return SQLiteRunJobQueue(":memory:")
    sqlite_path = database_url.removeprefix("sqlite:///")
    return SQLiteRunJobQueue(sqlite_path)


def _build_audit_store(database_url: str, store: DurableRunStore) -> AuditStore:
    if isinstance(store, PostgresDurableRunStore):
        return DeferredPostgresAuditStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
            if path_str == ":memory:":
                return InMemoryAuditStore()
            return DeferredSQLiteAuditStore(path_str)
    if not database_url or database_url == ":memory:":
        return InMemoryAuditStore()
    sqlite_path = database_url.removeprefix("sqlite:///")
    if sqlite_path == ":memory:":
        return InMemoryAuditStore()
    return DeferredSQLiteAuditStore(sqlite_path)


def _build_platform_store(database_url: str, store: DurableRunStore) -> PlatformCatalogStore:
    if isinstance(store, PostgresDurableRunStore):
        return PostgresPlatformCatalogStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLitePlatformCatalogStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLitePlatformCatalogStore(":memory:")
    sqlite_path = database_url.removeprefix("sqlite:///")
    return SQLitePlatformCatalogStore(sqlite_path)


def _build_finops_ledger_store(database_url: str, store: DurableRunStore) -> FinOpsLedgerStore:
    if isinstance(store, PostgresDurableRunStore):
        return PostgresFinOpsLedgerStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteFinOpsLedgerStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLiteFinOpsLedgerStore(":memory:")
    sqlite_path = database_url.removeprefix("sqlite:///")
    return SQLiteFinOpsLedgerStore(sqlite_path)


class _DefaultKnowledgeBaseTool:
    """Built-in safe read-only knowledge base tool exposed via Cedar-governed MCP."""

    @property
    def name(self) -> str:
        """Return the name attribute for ``_DefaultKnowledgeBaseTool``.

        Returns:
            str: Computed result of ``name``.
        """
        return "knowledge_base"

    @property
    def description(self) -> str:
        """Return the description attribute for ``_DefaultKnowledgeBaseTool``.

        Returns:
            str: Computed result of ``description``.
        """
        return "Query Product Value System architecture & operational knowledge base."

    @property
    def parameters(self) -> dict[str, Any]:
        """Return the parameters attribute for ``_DefaultKnowledgeBaseTool``.

        Returns:
            dict[str, Any]: Computed result of ``parameters``.
        """
        return {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Search query"}},
            "required": ["query"],
        }

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Execute the requested operation for ``_DefaultKnowledgeBaseTool``.

        Args:
            kwargs: Input value for kwargs.

        Returns:
            dict[str, Any]: Computed result of ``execute``.
        """
        query = str(kwargs.get("query", "")).strip()
        return {
            "query": query,
            "matches": [
                {
                    "source": "pvs-architecture",
                    "summary": f"Indexed PDLC/SDLC knowledge result for: {query}",
                }
            ],
        }


class _ContextGraphQueryTool:
    """Built-in read-only MCP tool querying the Engineering Context Graph."""

    name = "context_graph.query"
    description = "Query the Engineering Context Graph with a strict token budget."
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Natural language or symbol query"},
            "tenant_id": {"type": "string", "default": "default"},
            "max_tokens": {"type": "integer", "default": 1500},
        },
        "required": ["query"],
    }

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Run a token-budgeted Context Graph lookup and return serialized subgraph."""
        sub = await self._graph.query_context(
            str(kwargs.get("query", "")),
            tenant_id=str(kwargs.get("tenant_id", "default")),
            max_tokens=int(kwargs.get("max_tokens", 1500)),
        )
        return dict(sub.to_dict())


class _FactoryConfigResolveTool:
    """Built-in read-only MCP tool resolving repository Factory Config as Code."""

    name = "factory.resolve_config"
    description = "Load AGENTS.md, .pvs/validation.yaml, skills, and review rules for paths."
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "paths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Repository-relative changed file paths",
            }
        },
    }

    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Resolve Factory Config as Code for the requested paths."""
        from product_value_system.fabric.config_as_code import FactoryConfigLoader

        cfg = FactoryConfigLoader().load(self._repo_root)
        raw_paths = kwargs.get("paths") or []
        paths = [str(p) for p in raw_paths] if isinstance(raw_paths, list) else []
        return dict(cfg.resolve_for_paths(paths).to_dict())


def _build_context_graph(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate an ``EngineeringContextGraph`` on PostgreSQL HA+RLS or local SQLite."""
    from product_value_system.context_graph.engine import EngineeringContextGraph
    from product_value_system.context_graph.store import SQLiteContextGraphStore

    if isinstance(store, PostgresDurableRunStore):
        from product_value_system.persistence.postgres_idp_graph_stores import (
            PostgresContextGraphStore,
        )

        return EngineeringContextGraph(store=PostgresContextGraphStore(store._db))
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return EngineeringContextGraph(store=SQLiteContextGraphStore(str(store_path)))
    if not database_url or database_url == ":memory:":
        return EngineeringContextGraph(store=SQLiteContextGraphStore(":memory:"))
    return EngineeringContextGraph(
        store=SQLiteContextGraphStore(database_url.removeprefix("sqlite:///"))
    )


def _build_product_store(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate ``PostgresProductPlatformStore`` or ``SQLiteProductPlatformStore``."""
    from product_value_system.persistence.product_store import SQLiteProductPlatformStore

    if isinstance(store, PostgresDurableRunStore):
        from product_value_system.persistence.postgres_product_delivery_stores import (
            PostgresProductPlatformStore,
        )

        return PostgresProductPlatformStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteProductPlatformStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLiteProductPlatformStore(":memory:")
    return SQLiteProductPlatformStore(database_url.removeprefix("sqlite:///"))


def _build_delivery_store(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate ``PostgresDeliveryStore`` or ``SQLiteDeliveryStore``."""
    from product_value_system.persistence.delivery_store import SQLiteDeliveryStore

    if isinstance(store, PostgresDurableRunStore):
        from product_value_system.persistence.postgres_product_delivery_stores import (
            PostgresDeliveryStore,
        )

        return PostgresDeliveryStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteDeliveryStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLiteDeliveryStore(":memory:")
    return SQLiteDeliveryStore(database_url.removeprefix("sqlite:///"))


def _build_flag_repository(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate a persistent PostgreSQL or SQLite Feature Flag repository."""
    from product_value_system.feature_flags.sqlite_store import (
        DeferredPostgresFlagRepository,
        SQLiteFlagRepository,
    )
    from product_value_system.feature_flags.store import InMemoryFlagRepository

    if isinstance(store, PostgresDurableRunStore):
        return DeferredPostgresFlagRepository(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
            return (
                InMemoryFlagRepository()
                if path_str == ":memory:"
                else SQLiteFlagRepository(path_str)
            )
    if not database_url or database_url == ":memory:":
        return InMemoryFlagRepository()
    sqlite_path = database_url.removeprefix("sqlite:///")
    return (
        InMemoryFlagRepository() if sqlite_path == ":memory:" else SQLiteFlagRepository(sqlite_path)
    )


class _CatalogSearchTool:
    """Built-in read-only MCP tool querying the Agentic IDP Software Catalog (Context Lake)."""

    name = "catalog.search_entities"
    description = "Search Software Catalog Blueprints & Entities with computed properties."
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "blueprint_id": {"type": "string", "description": "Optional blueprint filter"},
            "query": {"type": "string", "description": "Search keyword", "default": ""},
            "tenant_id": {"type": "string", "default": "default"},
        },
    }

    def __init__(self, idp_store: Any) -> None:
        self._store = idp_store

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Return matching catalog entities from the tenant Context Lake."""
        tenant_id = str(kwargs.get("tenant_id", "default"))
        bp = kwargs.get("blueprint_id")
        q = str(kwargs.get("query", "")).lower().strip()
        await self._store.ensure_seeded(tenant_id)
        ents = await self._store.list_entities(tenant_id=tenant_id, blueprint_id=bp or None)
        matches = [
            e.to_dict()
            for e in ents
            if not q or q in e.title.lower() or q in e.identifier.lower() or q in e.team.lower()
        ]
        return {"count": len(matches), "entities": matches[:20]}


class _CatalogScorecardsTool:
    """Built-in read-only MCP tool returning Maturity Scorecard evaluations."""

    name = "catalog.get_scorecards"
    description = "Evaluate Bronze/Silver/Gold Maturity Scorecards across Catalog entities."
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "blueprint_id": {"type": "string", "description": "Optional blueprint filter"},
            "tenant_id": {"type": "string", "default": "default"},
        },
    }

    def __init__(self, idp_store: Any) -> None:
        self._store = idp_store

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Return evaluated Maturity Scorecards for the tenant."""
        from product_value_system.idp.evaluator import evaluate_scorecard

        tenant_id = str(kwargs.get("tenant_id", "default"))
        bp = kwargs.get("blueprint_id")
        await self._store.ensure_seeded(tenant_id)
        scs = await self._store.list_scorecards(tenant_id=tenant_id, blueprint_id=bp or None)
        ents = await self._store.list_entities(tenant_id=tenant_id)
        return {"count": len(scs), "scorecards": [evaluate_scorecard(sc, ents) for sc in scs]}


def _build_idp_store(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate ``PostgresIDPStore`` or ``SQLiteIDPStore``."""
    from product_value_system.persistence.idp_store import SQLiteIDPStore

    if isinstance(store, PostgresDurableRunStore):
        from product_value_system.persistence.postgres_idp_graph_stores import PostgresIDPStore

        return PostgresIDPStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteIDPStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLiteIDPStore(":memory:")
    return SQLiteIDPStore(database_url.removeprefix("sqlite:///"))


def _build_skill_registry_store(database_url: str, store: DurableRunStore) -> Any:
    """Instantiate ``PostgresSkillRegistryStore`` or ``SQLiteSkillRegistryStore``."""
    from product_value_system.fabric.skill_registry import (
        PostgresSkillRegistryStore,
        SQLiteSkillRegistryStore,
    )

    if isinstance(store, PostgresDurableRunStore):
        return PostgresSkillRegistryStore(store._db)
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            return SQLiteSkillRegistryStore(str(store_path))
    if not database_url or database_url == ":memory:":
        return SQLiteSkillRegistryStore(":memory:")
    return SQLiteSkillRegistryStore(database_url.removeprefix("sqlite:///"))


def _build_wave18_stores(database_url: str, store: DurableRunStore) -> tuple[Any, Any]:
    """Instantiate Mission and Shadow Parity stores with SQLite/PostgreSQL RLS parity."""
    from product_value_system.fabric.missions import PostgresMissionStore, SQLiteMissionStore
    from product_value_system.fabric.shadow_verifier import (
        PostgresShadowParityStore,
        SQLiteShadowParityStore,
    )

    if isinstance(store, PostgresDurableRunStore):
        return PostgresMissionStore(store._db), PostgresShadowParityStore(store._db)
    path_str = ":memory:"
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
    elif database_url and database_url != ":memory:":
        path_str = database_url.removeprefix("sqlite:///")
    return SQLiteMissionStore(path_str), SQLiteShadowParityStore(path_str)


def _build_wave19_stores(
    cfg: ProductionSettings, store: DurableRunStore
) -> tuple[Any | None, Any | None]:
    """Instantiate Wave 19 Retrospective & Autonomous SRE stores with SQLite/PG RLS parity."""
    if not cfg.enable_product_platform:
        return None, None
    from product_value_system.fabric.retrospective_engine import (
        PostgresRetrospectiveStore,
        SQLiteRetrospectiveStore,
    )
    from product_value_system.fabric.sre_agent import (
        PostgresSREIncidentStore,
        SQLiteSREIncidentStore,
    )

    if isinstance(store, PostgresDurableRunStore):
        return (
            PostgresRetrospectiveStore(store._db),
            PostgresSREIncidentStore(store._db),
        )
    path_str = ":memory:"
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
    elif cfg.database_url and cfg.database_url != ":memory:":
        path_str = cfg.database_url.removeprefix("sqlite:///")
    return SQLiteRetrospectiveStore(path_str), SQLiteSREIncidentStore(path_str)


def _build_wave25_calibration_store(
    cfg: ProductionSettings, store: DurableRunStore
) -> Any | None:
    """Instantiate Wave 25 EverydayBench CalibrationStore with SQLite/PG RLS parity."""
    if not cfg.enable_product_platform:
        return None
    from product_value_system.persistence.calibration_store import CalibrationStore

    if isinstance(store, PostgresDurableRunStore):
        return CalibrationStore(postgres_db=store._db)
    path_str = ":memory:"
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
    elif cfg.database_url and cfg.database_url != ":memory:":
        path_str = cfg.database_url.removeprefix("sqlite:///")
    return CalibrationStore(db_path=path_str)


def _mount_wave25_calibration_router(
    app: FastAPI,
    *,
    calibration_store: Any | None,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
) -> None:
    """Mount Wave 25 EverydayBench Open-Outcome Eval & Blind Calibration routes."""
    if calibration_store is None:
        return
    from product_value_system.api.routes.calibration import create_calibration_router

    app.include_router(
        create_calibration_router(
            calibration_store=calibration_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
        )
    )


def _build_wave26_pr_governance_store(
    cfg: ProductionSettings, store: DurableRunStore
) -> Any | None:
    """Instantiate Wave 26 Banking PR Governance store with SQLite/PG RLS parity."""
    if not cfg.enable_product_platform:
        return None
    from product_value_system.persistence.pr_governance_store import (
        PostgresPRGovernanceStore,
        SQLitePRGovernanceStore,
    )

    if isinstance(store, PostgresDurableRunStore):
        return PostgresPRGovernanceStore(store._db)
    path_str = ":memory:"
    if isinstance(store, SQLiteDurableRunStore):
        store_path = getattr(store, "db_path", None) or getattr(store, "_db_path", None)
        if store_path is not None:
            path_str = str(store_path)
    elif cfg.database_url and cfg.database_url != ":memory:":
        path_str = cfg.database_url.removeprefix("sqlite:///")
    return SQLitePRGovernanceStore(db_path=path_str)


def _mount_wave26_pr_governance_router(
    app: FastAPI,
    *,
    pr_governance_store: Any | None,
    calibration_store: Any | None,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
) -> None:
    """Mount Wave 26 Banking-Scale PR Governance & Attestation routes."""
    if pr_governance_store is None:
        return
    from product_value_system.api.routes.pr_governance import create_pr_governance_router

    app.include_router(
        create_pr_governance_router(
            pr_governance_store=pr_governance_store,
            calibration_store=calibration_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
        )
    )


def _mount_wave19_evolution_router(
    app: FastAPI,
    *,
    retrospective_store: Any | None,
    sre_store: Any | None,
    mission_store: Any | None,
    shadow_store: Any | None,
    skill_registry_store: Any | None,
    context_graph: Any | None,
    delivery_store: Any | None,
    repo_root: Path,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
    audit: AuditLogger | None,
) -> None:
    """Mount Wave 19 Outermost Loop Retrospectives, Autonomous SRE & BYO Harness routes."""
    if retrospective_store is None or sre_store is None:
        return
    from product_value_system.api.routes.evolution import create_evolution_router

    app.include_router(
        create_evolution_router(
            retrospective_store=retrospective_store,
            sre_store=sre_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            audit_logger=audit,
            mission_store=mission_store,
            shadow_store=shadow_store,
            skill_registry_store=skill_registry_store,
            context_graph=context_graph,
            delivery_store=delivery_store,
            default_repo_root=repo_root,
        )
    )


def _resolve_platform_stores(
    cfg: ProductionSettings,
    store: DurableRunStore,
    product_store: Any | None,
    delivery_store: Any | None,
    idp_store: Any | None,
) -> tuple[Any | None, Any | None, Any | None]:
    """Resolve optional Product Platform, Delivery, and Agentic IDP SQLite stores."""
    if not cfg.enable_product_platform:
        return product_store, delivery_store, idp_store
    active_prod = product_store or _build_product_store(cfg.database_url, store)
    active_deliv = delivery_store or _build_delivery_store(cfg.database_url, store)
    active_idp = idp_store or _build_idp_store(cfg.database_url, store)
    return active_prod, active_deliv, active_idp


def _mount_product_platform_routers(
    app: FastAPI,
    *,
    cfg: ProductionSettings,
    product_store: Any | None,
    delivery_store: Any | None,
    idp_store: Any | None,
    skill_registry_store: Any | None,
    mission_store: Any | None,
    mcp_server: Any | None,
    run_store: DurableRunStore | None,
    workflow_engine: Any | None,
    context_graph: Any | None,
    live_assist: Any | None,
    github_app: Any | None,
    idp_event_bus: Any | None,
    idp_scheduler: Any | None,
    repo_root: Path,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
    audit: AuditLogger | None,
) -> None:
    """Mount Wave 11–13 Product Platform, Copilot, Specs/Board, Outcomes & Agentic IDP routers."""
    if not cfg.enable_product_platform or product_store is None:
        return
    from product_value_system.api.routes.copilot import create_copilot_router
    from product_value_system.api.routes.discovery_lab import create_discovery_lab_router
    from product_value_system.api.routes.idp_actions_and_ops import (
        create_idp_actions_and_ops_router,
    )
    from product_value_system.api.routes.idp_catalog import create_idp_catalog_router
    from product_value_system.api.routes.outcomes_and_posture import (
        create_outcomes_and_posture_router,
    )
    from product_value_system.api.routes.product_platform import create_product_platform_router
    from product_value_system.api.routes.specs_and_board import create_specs_and_board_router

    app.include_router(
        create_copilot_router(
            product_store=product_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            context_graph=context_graph,
            live_assist=live_assist,
        )
    )
    app.include_router(
        create_product_platform_router(
            product_store=product_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            audit_logger=audit,
            context_graph=context_graph,
        )
    )
    app.include_router(
        create_discovery_lab_router(
            product_store=product_store,
            authenticator=authenticator,
            rate_limiter=rate_limiter,
            live_assist=live_assist,
        )
    )
    if delivery_store is not None:
        app.include_router(
            create_specs_and_board_router(
                delivery_store=delivery_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                run_store=run_store,
                workflow_engine=workflow_engine,
                context_graph=context_graph,
                live_assist=live_assist,
                default_repo_root=repo_root,
            )
        )
        app.include_router(
            create_outcomes_and_posture_router(
                delivery_store=delivery_store,
                product_store=product_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
            )
        )
    if idp_store is not None:
        app.include_router(
            create_idp_catalog_router(
                idp_store=idp_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                run_store=run_store,
                product_store=product_store,
                delivery_store=delivery_store,
                idp_event_bus=idp_event_bus,
            )
        )
        app.include_router(
            create_idp_actions_and_ops_router(
                idp_store=idp_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                run_store=run_store,
                workflow_engine=workflow_engine,
                live_assist=live_assist,
                github_app=github_app,
                action_webhook_secret=cfg.action_webhook_secret,
                public_api_url=cfg.public_api_url,
                idp_event_bus=idp_event_bus,
                idp_scheduler=idp_scheduler,
            )
        )
        reg_fn = getattr(mcp_server, "register_platform_tool", None)
        if callable(reg_fn):
            reg_fn(_CatalogSearchTool(idp_store), tags=("catalog", "context-lake"))
            reg_fn(_CatalogScorecardsTool(idp_store), tags=("scorecards", "context-lake"))
    if skill_registry_store is not None:
        from product_value_system.api.routes.registry import create_registry_router

        app.include_router(
            create_registry_router(
                registry_store=skill_registry_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                mcp_gateway=mcp_server,
                default_repo_root=repo_root,
            )
        )
    if mission_store is not None:
        from product_value_system.api.routes.missions import create_missions_router
        from product_value_system.fabric.mission_collab import MissionCollaborationHub

        mission_collab_hub = MissionCollaborationHub()
        app.state.mission_collab_hub = mission_collab_hub
        app.include_router(
            create_missions_router(
                mission_store=mission_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                delivery_store=delivery_store,
                idp_event_bus=idp_event_bus,
                collab_hub=mission_collab_hub,
            )
        )


async def _maybe_await(obj: Any, *method_names: str) -> None:
    """Invoke the first callable lifecycle method on ``obj``, awaiting if coroutine."""
    if obj is None:
        return
    for name in method_names:
        fn = getattr(obj, name, None)
        if not callable(fn):
            continue
        res = fn()
        if hasattr(res, "__await__"):
            await res
        return


def _resolve_audit_logger(
    cfg: ProductionSettings, store: DurableRunStore, audit_logger: AuditLogger | None
) -> tuple[AuditLogger | None, AuditStore | None]:
    """Build or return the active ``AuditLogger`` and its optional managed store."""
    if audit_logger is not None or not cfg.enable_audit:
        return audit_logger, None
    if not cfg.audit_signing_key and not cfg.allow_anonymous_dev:
        logger.warning(
            "PVS_AUDIT_SIGNING_KEY is unset; generating an ephemeral per-pod key. "
            "Set PVS_AUDIT_SIGNING_KEY via Vault/ESO for cross-pod HMAC verification."
        )
    signing_key: bytes | str = (
        cfg.audit_signing_key if cfg.audit_signing_key else generate_signing_key()
    )
    managed_store = _build_audit_store(cfg.database_url, store)
    audit = AuditLogger(store=managed_store, signing_key=signing_key, enable_async=False)
    return audit, managed_store


def _resolve_stage_executor(
    cfg: ProductionSettings, stage_executor: StageExecutor | None
) -> StageExecutor | None:
    """Resolve the background worker stage executor from explicit override or config."""
    if stage_executor is not None:
        return stage_executor
    exec_mode = cfg.worker_executor.strip().lower()
    if exec_mode == "live":
        return LiveAgentStageExecutor(provider=cfg.model_provider)
    if exec_mode == "orchestrated":
        from product_value_system.workflows.stage_runner import OrchestratedStageRunner

        return OrchestratedStageRunner(provider=cfg.model_provider)
    return None


def _resolve_workflow_engine(
    cfg: ProductionSettings,
    workflow_engine: Any | None,
    job_queue: RunJobQueue,
    worker: DurableRunWorker | None,
) -> Any:
    """Select Temporal or local durable workflow engine."""
    if workflow_engine is not None:
        return workflow_engine
    from product_value_system.workflows.engine import LocalWorkflowEngine, TemporalWorkflowEngine

    if cfg.workflow_engine == "temporal":
        return TemporalWorkflowEngine(
            target_host=cfg.temporal_address,
            namespace=cfg.temporal_namespace,
            task_queue=cfg.temporal_task_queue,
            api_key=cfg.temporal_api_key or None,
        )
    return LocalWorkflowEngine(job_queue=job_queue, worker=worker)


def _resolve_github_app(cfg: ProductionSettings, github_app_client: Any | None) -> Any | None:
    """Instantiate ``GitHubAppClient`` when App credentials are configured."""
    if github_app_client is not None:
        return github_app_client
    if not (cfg.github_app_id and cfg.github_installation_id and cfg.github_private_key_pem):
        return None
    from product_value_system.integrations.github_app import GitHubAppClient, GitHubAppConfig

    return GitHubAppClient(
        GitHubAppConfig(
            app_id=cfg.github_app_id,
            installation_id=cfg.github_installation_id,
            private_key_pem=cfg.github_private_key_pem,
        )
    )


def _mount_control_plane_routers(
    app: FastAPI,
    *,
    cfg: ProductionSettings,
    store: DurableRunStore,
    platform_store: PlatformCatalogStore,
    finops: DistributedFinOpsBudget | None,
    workflow_engine: Any,
    job_queue: RunJobQueue,
    event_bus: RunEventBus,
    worker: DurableRunWorker | None,
    devx: DevXTracker | None,
    audit: AuditLogger | None,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
    github_app: Any | None,
    flag_repository: Any | None,
    tool_registry: ToolRegistry | None,
    mcp_server: MCPServer | None,
    context_graph: Any | None,
    repo_root: Path,
    idp_store: Any | None = None,
    delivery_store: Any | None = None,
    idp_event_bus: Any | None = None,
    shadow_store: Any | None = None,
    policy_port: Any | None = None,
    pr_governance_store: Any | None = None,
) -> tuple[MCPServer | None, A2ARegistry, Any | None]:
    """Mount enabled Control Plane, FinOps, Feature Flags, Protocols, and Integrations routers."""
    if cfg.enable_control_plane:
        app.include_router(
            create_control_plane_router(
                run_store=store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                job_queue=job_queue,
                event_bus=event_bus,
                worker=worker,
                platform_store=platform_store,
                finops_budget=finops,
                workflow_engine=workflow_engine,
            )
        )
    if cfg.enable_platform_catalog:
        app.include_router(
            create_platform_catalog_router(
                platform_store=platform_store,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
            )
        )
    if cfg.enable_finops and finops is not None:
        app.include_router(
            create_finops_router(
                finops_budget=finops,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                workflow_engine=workflow_engine,
            )
        )

    active_flag_repo = flag_repository
    if cfg.enable_feature_flags:
        from product_value_system.api.routes.feature_flags import create_feature_flags_router

        if active_flag_repo is None:
            active_flag_repo = _build_flag_repository(cfg.database_url, store)
        app.include_router(
            create_feature_flags_router(
                repository=active_flag_repo,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
            )
        )

    active_mcp: MCPServer | None = mcp_server
    a2a_registry = A2ARegistry()
    if cfg.enable_protocols:
        if active_mcp is None:
            from product_value_system.protocols.mcp_gateway import MCPGateway

            resolved_registry = tool_registry or ToolRegistry(policy_port or PolicyEngine())
            if resolved_registry.get_tool("knowledge_base") is None:
                resolved_registry.register(_DefaultKnowledgeBaseTool())
            gateway = MCPGateway(resolved_registry, audit_logger=audit)
            if context_graph is not None:
                gateway.register_platform_tool(
                    _ContextGraphQueryTool(context_graph), tags=("context-graph", "fabric")
                )
            gateway.register_platform_tool(
                _FactoryConfigResolveTool(repo_root), tags=("config", "fabric")
            )
            from product_value_system.api.mcp_governance_tools import (
                register_governance_mcp_tools,
            )

            register_governance_mcp_tools(
                gateway,
                context_graph=context_graph,
                pr_governance_store=pr_governance_store,
            )
            active_mcp = gateway
        a2a_dispatcher = A2ATaskDispatcher(
            run_store=store,
            registry=a2a_registry,
            job_queue=job_queue,
            event_bus=event_bus,
            workflow_engine=workflow_engine,
        )
        app.include_router(
            create_protocols_router(
                mcp_server=active_mcp,
                a2a_registry=a2a_registry,
                a2a_dispatcher=a2a_dispatcher,
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                event_bus=event_bus,
            )
        )

    if cfg.enable_fabric:
        from product_value_system.api.routes.fabric import create_fabric_router

        app.include_router(
            create_fabric_router(
                authenticator=authenticator,
                rate_limiter=rate_limiter,
                audit_logger=audit,
                context_graph=context_graph,
                default_repo_root=repo_root,
                idp_store=idp_store,
                delivery_store=delivery_store,
                run_store=store,
                mcp_server=active_mcp,
                shadow_store=shadow_store,
            )
        )

    if cfg.enable_integrations:
        from product_value_system.api.routes.integrations import create_integrations_router

        app.include_router(
            create_integrations_router(
                run_store=store,
                devx_tracker=devx,
                audit_logger=audit,
                github_webhook_secret=cfg.github_webhook_secret,
                slack_signing_secret=cfg.slack_signing_secret,
                jira_webhook_secret=cfg.jira_webhook_secret,
                ocean_webhook_secret=cfg.ocean_webhook_secret,
                jira_trigger_label=cfg.jira_trigger_label,
                job_queue=job_queue,
                event_bus=event_bus,
                worker=worker,
                platform_store=platform_store,
                finops_budget=finops,
                workflow_engine=workflow_engine,
                github_app_client=github_app,
                idp_store=idp_store,
                idp_event_bus=idp_event_bus,
                pr_governance_store=pr_governance_store,
            )
        )
    return active_mcp, a2a_registry, active_flag_repo


def _configure_redis_clients(
    cfg: ProductionSettings,
    state: dict[str, Any],
    rate_limiter: DistributedRateLimiter,
    event_bus: RunEventBus,
    finops: DistributedFinOpsBudget | None,
    idp_event_bus: Any | None = None,
    idp_scheduler: Any | None = None,
    mission_collab_hub: Any | None = None,
) -> None:
    """Attach an existing or URL-initialized async Redis client to runtime services."""
    if state["redis"] is None and cfg.redis_url:
        try:
            import redis.asyncio as aioredis

            state["redis"] = aioredis.from_url(cfg.redis_url)
            rate_limiter.set_redis_client(state["redis"])
        except Exception as exc:
            logger.warning("Redis connection skipped (%s); using local fallback", exc)
            return
    if state["redis"] is not None:
        event_bus.set_redis_client(state["redis"])
        if finops is not None:
            finops.set_redis_client(state["redis"])
        if idp_event_bus is not None and hasattr(idp_event_bus, "set_redis_client"):
            idp_event_bus.set_redis_client(state["redis"])
        if idp_scheduler is not None and hasattr(idp_scheduler, "set_redis_client"):
            idp_scheduler.set_redis_client(state["redis"])
        if mission_collab_hub is not None and hasattr(mission_collab_hub, "set_redis_client"):
            mission_collab_hub.set_redis_client(state["redis"])


def _build_lifespan(
    *,
    cfg: ProductionSettings,
    state: dict[str, Any],
    store: DurableRunStore,
    platform_store: PlatformCatalogStore,
    finops: DistributedFinOpsBudget | None,
    job_queue: RunJobQueue,
    managed_audit_store: AuditStore | None,
    rate_limiter: DistributedRateLimiter,
    event_bus: RunEventBus,
    worker: DurableRunWorker | None,
    github_app: Any | None,
    flag_repository: Any | None = None,
    context_graph: Any | None = None,
    product_store: Any | None = None,
    delivery_store: Any | None = None,
    idp_store: Any | None = None,
    idp_scheduler: Any | None = None,
    skill_registry_store: Any | None = None,
    mission_store: Any | None = None,
    shadow_store: Any | None = None,
    retrospective_store: Any | None = None,
    sre_store: Any | None = None,
) -> Any:
    """Create the managed ASGI lifespan context for startup and graceful shutdown."""

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if cfg.enable_tracing:
            try:
                init_tracing()
            except Exception as exc:
                logger.warning("Tracing initialization degraded (%s)", exc)

        await store.initialize()
        await platform_store.initialize()
        await _maybe_await(finops, "initialize")
        await job_queue.initialize()
        await _maybe_await(managed_audit_store, "initialize")
        await _maybe_await(flag_repository, "initialize")
        await _maybe_await(context_graph, "initialize")
        await _maybe_await(product_store, "initialize")
        await _maybe_await(delivery_store, "initialize")
        await _maybe_await(idp_store, "initialize")
        await _maybe_await(skill_registry_store, "initialize")
        await _maybe_await(mission_store, "initialize")
        await _maybe_await(shadow_store, "initialize")
        await _maybe_await(retrospective_store, "initialize")
        await _maybe_await(sre_store, "initialize")
        _configure_redis_clients(
            cfg,
            state,
            rate_limiter,
            event_bus,
            finops,
            idp_event_bus=getattr(_app.state, "idp_event_bus", None),
            idp_scheduler=idp_scheduler,
            mission_collab_hub=getattr(_app.state, "mission_collab_hub", None),
        )
        if worker is not None:
            worker.start()
        if cfg.enable_worker and cfg.enable_idp_scheduler and idp_scheduler is not None:
            idp_scheduler.start()

        state["started"] = True
        logger.info("PVS production control plane started (%s)", store.get_pool_stats())
        try:
            yield
        finally:
            state["started"] = False
            await _maybe_await(idp_scheduler, "stop")
            await _maybe_await(worker, "stop")
            await job_queue.close()
            await _maybe_await(idp_store, "close")
            await _maybe_await(skill_registry_store, "close")
            await _maybe_await(mission_store, "close")
            await _maybe_await(shadow_store, "close")
            await _maybe_await(retrospective_store, "close")
            await _maybe_await(sre_store, "close")
            await _maybe_await(delivery_store, "close")
            await _maybe_await(product_store, "close")
            await _maybe_await(context_graph, "close")
            await _maybe_await(flag_repository, "close")
            await _maybe_await(finops, "close")
            await platform_store.close()
            await _maybe_await(managed_audit_store, "close")
            await store.close()
            await _maybe_await(github_app, "close")
            await _maybe_await(state["redis"], "aclose", "close")
            logger.info("PVS production control plane shut down cleanly")

    return _lifespan


def _resolve_runtime_services(
    cfg: ProductionSettings,
    *,
    store: DurableRunStore,
    platform_store: PlatformCatalogStore,
    job_queue: RunJobQueue,
    event_bus: RunEventBus,
    devx_tracker: DevXTracker | None,
    audit_logger: AuditLogger | None,
    finops_budget: DistributedFinOpsBudget | None,
    worker: DurableRunWorker | None,
    stage_executor: StageExecutor | None,
    gdpr_handler: GDPRHandler | None,
    redis_client: Any | None,
) -> tuple[
    DevXTracker | None,
    AuditLogger | None,
    AuditStore | None,
    DistributedFinOpsBudget | None,
    DurableRunWorker | None,
    GDPRHandler | None,
]:
    """Assemble optional DevX, Audit, FinOps, Worker, and GDPR runtime services."""
    active_devx = devx_tracker or (
        DevXTracker({"enabled": True, "privacy": {"aggregate_only": True, "anonymize": True}})
        if cfg.enable_devx
        else None
    )
    active_audit, managed_audit_store = _resolve_audit_logger(cfg, store, audit_logger)
    active_finops = finops_budget or (
        DistributedFinOpsBudget(
            ledger_store=_build_finops_ledger_store(cfg.database_url, store),
            platform_store=platform_store,
            redis_client=redis_client,
            audit_logger=active_audit,
        )
        if cfg.enable_finops
        else None
    )
    resolved_stage_executor = _resolve_stage_executor(cfg, stage_executor)
    active_worker = worker or (
        DurableRunWorker(
            run_store=store,
            job_queue=job_queue,
            event_bus=event_bus,
            stage_executor=resolved_stage_executor,
            finops_budget=active_finops,
        )
        if cfg.enable_worker and cfg.workflow_engine != "temporal"
        else None
    )
    active_gdpr = gdpr_handler or (
        GDPRHandler(audit_logger=active_audit) if active_audit is not None else None
    )
    return (
        active_devx,
        active_audit,
        managed_audit_store,
        active_finops,
        active_worker,
        active_gdpr,
    )


def _resolve_ports_and_edition(
    cfg: ProductionSettings,
    *,
    auth_port: Any | None,
    policy_port: Any | None,
    audit_port: Any | None,
    audit_logger: AuditLogger | None,
    edition_config: Any | None,
    jwks_resolver: JWKSKeyResolver | None,
) -> tuple[Any, Any, Any | None, Any]:
    """Resolve Open-Core protocol ports (auth, policy, audit) and edition manifest."""
    from product_value_system.core.ports import EditionConfig as _EditionConfig

    active_edition = edition_config or _EditionConfig.from_env()
    active_policy: Any = policy_port or PolicyEngine()
    resolved_audit = audit_port if audit_port is not None else audit_logger
    authenticator: Any = auth_port or ControlPlaneAuthenticator(
        api_keys=cfg.api_keys,
        jwt_secret=cfg.jwt_secret,
        jwt_public_key=cfg.jwt_public_key,
        jwt_issuer=cfg.jwt_issuer,
        jwt_audience=cfg.jwt_audience,
        jwks_url=cfg.jwks_url,
        jwks_resolver=jwks_resolver,
        jwks_cache_ttl_seconds=cfg.jwks_cache_ttl_seconds,
        oidc_group_mapping=OIDCGroupMappingConfig(
            group_map=cfg.oidc_group_map,
            default_squad=cfg.oidc_default_squad,
        ),
        allow_anonymous_dev=cfg.allow_anonymous_dev,
    )
    return authenticator, active_policy, resolved_audit, active_edition


def create_production_app(
    settings: ProductionSettings | None = None,
    *,
    run_store: DurableRunStore | None = None,
    platform_store: PlatformCatalogStore | None = None,
    finops_budget: DistributedFinOpsBudget | None = None,
    workflow_engine: Any | None = None,
    github_app_client: Any | None = None,
    metrics: PVSMetrics | None = None,
    audit_logger: AuditLogger | None = None,
    gdpr_handler: GDPRHandler | None = None,
    devx_tracker: DevXTracker | None = None,
    redis_client: Any | None = None,
    tool_registry: ToolRegistry | None = None,
    mcp_server: MCPServer | None = None,
    job_queue: RunJobQueue | None = None,
    event_bus: RunEventBus | None = None,
    worker: DurableRunWorker | None = None,
    stage_executor: StageExecutor | None = None,
    jwks_resolver: JWKSKeyResolver | None = None,
    flag_repository: Any | None = None,
    context_graph: Any | None = None,
    product_store: Any | None = None,
    delivery_store: Any | None = None,
    idp_store: Any | None = None,
    live_assist: Any | None = None,
    auth_port: Any | None = None,
    policy_port: Any | None = None,
    audit_port: Any | None = None,
    edition_config: Any | None = None,
) -> FastAPI:
    """Build the fully wired production FastAPI application with managed ASGI lifespan."""
    cfg = settings or ProductionSettings.from_env()
    authenticator, active_policy_port, injected_audit, active_edition = (
        _resolve_ports_and_edition(
            cfg,
            auth_port=auth_port,
            policy_port=policy_port,
            audit_port=audit_port,
            audit_logger=audit_logger,
            edition_config=edition_config,
            jwks_resolver=jwks_resolver,
        )
    )
    store: DurableRunStore = run_store or _build_run_store(cfg.database_url)
    active_platform_store: PlatformCatalogStore = platform_store or _build_platform_store(
        cfg.database_url, store
    )
    active_job_queue: RunJobQueue = job_queue or _build_job_queue(cfg.database_url, store)
    active_event_bus: RunEventBus = event_bus or RunEventBus(
        active_job_queue, redis_client=redis_client
    )
    active_metrics = metrics or PVSMetrics(register_global_prometheus=False)
    (
        active_devx,
        active_audit,
        managed_audit_store,
        active_finops,
        active_worker,
        active_gdpr,
    ) = _resolve_runtime_services(
        cfg,
        store=store,
        platform_store=active_platform_store,
        job_queue=active_job_queue,
        event_bus=active_event_bus,
        devx_tracker=devx_tracker,
        audit_logger=injected_audit,
        finops_budget=finops_budget,
        worker=worker,
        stage_executor=stage_executor,
        gdpr_handler=gdpr_handler,
        redis_client=redis_client,
    )
    active_workflow_engine = _resolve_workflow_engine(
        cfg, workflow_engine, active_job_queue, active_worker
    )
    state: dict[str, Any] = {"started": False, "redis": redis_client}

    async def _db_health_check() -> dict[str, Any]:
        healthy = await store.health_check()
        return (
            {"status": "ok", "pool": store.get_pool_stats()}
            if healthy
            else {"status": "error", "message": "Database connectivity check failed"}
        )

    async def _startup_check() -> dict[str, Any]:
        if state["started"] and await store.health_check():
            return {"status": "ok", "detail": "lifespan_initialized"}
        return {"status": "error", "message": "Application lifespan not initialized"}
    rate_limiter = DistributedRateLimiter(
        max_requests=cfg.rate_limit_per_minute,
        window_seconds=60.0,
        redis_client=redis_client,
    )
    active_github_app = _resolve_github_app(cfg, github_app_client)
    resolved_repo_root = Path(cfg.repo_root).resolve() if cfg.repo_root else Path.cwd()
    active_context_graph = (
        context_graph
        if context_graph is not None
        else (_build_context_graph(cfg.database_url, store) if cfg.enable_fabric else None)
    )
    active_product_store, active_delivery_store, active_idp_store = _resolve_platform_stores(
        cfg, store, product_store, delivery_store, idp_store
    )
    active_skill_registry_store = (
        _build_skill_registry_store(cfg.database_url, store)
        if cfg.enable_product_platform
        else None
    )
    active_mission_store, active_shadow_store = (
        _build_wave18_stores(cfg.database_url, store)
        if cfg.enable_product_platform
        else (None, None)
    )
    active_retrospective_store, active_sre_store = _build_wave19_stores(cfg, store)
    active_calibration_store = _build_wave25_calibration_store(cfg, store)
    active_pr_governance_store = _build_wave26_pr_governance_store(cfg, store)
    active_idp_event_bus: Any | None = None
    active_idp_scheduler: Any | None = None
    if active_idp_store is not None:
        from product_value_system.idp.runtime import IDPBackgroundScheduler, IDPEventBus

        active_idp_event_bus = IDPEventBus()
        active_idp_scheduler = IDPBackgroundScheduler(
            idp_store=active_idp_store,
            event_bus=active_idp_event_bus,
            interval_seconds=cfg.idp_scheduler_interval_seconds,
            sla_alert_webhook_url=cfg.sla_alert_webhook_url,
            webhook_signing_secret=cfg.action_webhook_secret,
            retrospective_store=active_retrospective_store,
        )
    app = create_app(
        metrics=active_metrics,
        metrics_api_key=cfg.metrics_api_key,
        db_check=_db_health_check,
        startup_check=_startup_check,
        pool_stats_provider=store.get_pool_stats,
        devx_tracker=active_devx,
        audit_logger=active_audit,
        gdpr_handler=active_gdpr,
        audit_principals=cfg.audit_principals,
        audit_authenticator=authenticator,
        gdpr_export_dir=cfg.gdpr_export_dir,
        enable_tracing=cfg.enable_tracing,
    )
    active_mcp, a2a_registry, active_flag_repo = _mount_control_plane_routers(
        app,
        cfg=cfg,
        store=store,
        platform_store=active_platform_store,
        finops=active_finops,
        workflow_engine=active_workflow_engine,
        job_queue=active_job_queue,
        event_bus=active_event_bus,
        worker=active_worker,
        devx=active_devx,
        audit=active_audit,
        authenticator=authenticator,
        rate_limiter=rate_limiter,
        github_app=active_github_app,
        flag_repository=flag_repository,
        tool_registry=tool_registry,
        mcp_server=mcp_server,
        context_graph=active_context_graph,
        repo_root=resolved_repo_root,
        idp_store=active_idp_store,
        delivery_store=active_delivery_store,
        idp_event_bus=active_idp_event_bus,
        shadow_store=active_shadow_store,
        policy_port=active_policy_port,
        pr_governance_store=active_pr_governance_store,
    )
    from product_value_system.gateway.live_assist import LiveModelAssist

    active_live_assist = live_assist or LiveModelAssist(
        provider=cfg.model_provider,
        finops_budget=active_finops,
    )
    _mount_product_platform_routers(
        app,
        cfg=cfg,
        product_store=active_product_store,
        delivery_store=active_delivery_store,
        idp_store=active_idp_store,
        skill_registry_store=active_skill_registry_store,
        mission_store=active_mission_store,
        mcp_server=active_mcp,
        run_store=store,
        workflow_engine=active_workflow_engine,
        context_graph=active_context_graph,
        live_assist=active_live_assist,
        github_app=active_github_app,
        idp_event_bus=active_idp_event_bus,
        idp_scheduler=active_idp_scheduler,
        repo_root=resolved_repo_root,
        authenticator=authenticator,
        rate_limiter=rate_limiter,
        audit=active_audit,
    )
    _mount_wave19_evolution_router(
        app,
        retrospective_store=active_retrospective_store,
        sre_store=active_sre_store,
        mission_store=active_mission_store,
        shadow_store=active_shadow_store,
        skill_registry_store=active_skill_registry_store,
        context_graph=active_context_graph,
        delivery_store=active_delivery_store,
        repo_root=resolved_repo_root,
        authenticator=authenticator,
        rate_limiter=rate_limiter,
        audit=active_audit,
    )
    _mount_wave25_calibration_router(
        app,
        calibration_store=active_calibration_store,
        authenticator=authenticator,
        rate_limiter=rate_limiter,
    )
    _mount_wave26_pr_governance_router(
        app,
        pr_governance_store=active_pr_governance_store,
        calibration_store=active_calibration_store,
        authenticator=authenticator,
        rate_limiter=rate_limiter,
    )
    app.router.lifespan_context = _build_lifespan(
        cfg=cfg,
        state=state,
        store=store,
        platform_store=active_platform_store,
        finops=active_finops,
        job_queue=active_job_queue,
        managed_audit_store=managed_audit_store,
        rate_limiter=rate_limiter,
        event_bus=active_event_bus,
        worker=active_worker,
        github_app=active_github_app,
        flag_repository=active_flag_repo,
        context_graph=active_context_graph,
        product_store=active_product_store,
        delivery_store=active_delivery_store,
        idp_store=active_idp_store,
        idp_scheduler=active_idp_scheduler,
        skill_registry_store=active_skill_registry_store,
        mission_store=active_mission_store,
        shadow_store=active_shadow_store,
        retrospective_store=active_retrospective_store,
        sre_store=active_sre_store,
    )
    app.state.run_store = store
    app.state.platform_store = active_platform_store
    app.state.finops_budget = active_finops
    app.state.workflow_engine = active_workflow_engine
    app.state.job_queue = active_job_queue
    app.state.event_bus = active_event_bus
    app.state.worker = active_worker
    app.state.audit_logger = active_audit
    app.state.authenticator = authenticator
    app.state.policy_port = active_policy_port
    app.state.edition_config = active_edition
    app.state.settings = cfg
    app.state.mcp_server = active_mcp
    app.state.a2a_registry = a2a_registry
    app.state.github_app_client = active_github_app
    app.state.flag_repository = active_flag_repo
    app.state.context_graph = active_context_graph
    app.state.product_store = active_product_store
    app.state.delivery_store = active_delivery_store
    app.state.idp_store = active_idp_store
    app.state.skill_registry_store = active_skill_registry_store
    app.state.mission_store = active_mission_store
    app.state.calibration_store = active_calibration_store
    app.state.pr_governance_store = active_pr_governance_store
    app.state.shadow_store = active_shadow_store
    app.state.retrospective_store = active_retrospective_store
    app.state.sre_store = active_sre_store
    app.state.idp_event_bus = active_idp_event_bus
    app.state.idp_scheduler = active_idp_scheduler
    app.state.live_assist = active_live_assist
    return app


_DEFAULT_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily instantiate the module-level ``app`` ASGI singleton on first access."""
    global _DEFAULT_APP
    if name == "app":
        if _DEFAULT_APP is None:
            _DEFAULT_APP = create_production_app()
        return _DEFAULT_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
