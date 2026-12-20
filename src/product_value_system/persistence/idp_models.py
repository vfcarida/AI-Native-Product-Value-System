"""Dataclass records for the Agentic IDP Context Lake & Operations layer (Wave 12 / v5.3.0).

Defines tenant-scoped domain records for Blueprints, Generic Software Catalog Entities,
Maturity Scorecards, Time-Bound Engineering Campaigns, Self-Service Actions & Action Runs,
Event-Driven DAG Automations, Customizable Dashboards, and Ocean-style Integrations.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601."""
    return datetime.now(UTC).isoformat()


def new_idp_id(prefix: str) -> str:
    """Generate a short collision-resistant identifier with the given prefix."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class BlueprintRecord:
    """Extensible Catalog Blueprint defining entity schema, relations, and computed props."""

    blueprint_id: str
    tenant_id: str
    title: str
    icon: str = "box"
    description: str = ""
    schema: dict[str, Any] = field(default_factory=dict)
    relations: dict[str, Any] = field(default_factory=dict)
    mirror_properties: dict[str, Any] = field(default_factory=dict)
    calculation_properties: dict[str, Any] = field(default_factory=dict)
    aggregation_properties: dict[str, Any] = field(default_factory=dict)
    permissions: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Blueprint record to a JSON-safe dictionary."""
        return {
            "blueprint_id": self.blueprint_id,
            "tenant_id": self.tenant_id,
            "title": self.title,
            "icon": self.icon,
            "description": self.description,
            "schema": dict(self.schema),
            "relations": dict(self.relations),
            "mirror_properties": dict(self.mirror_properties),
            "calculation_properties": dict(self.calculation_properties),
            "aggregation_properties": dict(self.aggregation_properties),
            "permissions": dict(self.permissions),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class CatalogEntityRecord:
    """Generic Software Catalog Entity instantiated from a Blueprint."""

    entity_id: str
    tenant_id: str
    blueprint_id: str
    identifier: str
    title: str
    team: str = ""
    properties: dict[str, Any] = field(default_factory=dict)
    relations: dict[str, Any] = field(default_factory=dict)
    docs_markdown: str = ""
    ttl_expires_at: str | None = None
    created_by: str = "system"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Catalog Entity record to a JSON-safe dictionary."""
        return {
            "entity_id": self.entity_id,
            "tenant_id": self.tenant_id,
            "blueprint_id": self.blueprint_id,
            "identifier": self.identifier,
            "title": self.title,
            "team": self.team,
            "properties": dict(self.properties),
            "relations": dict(self.relations),
            "docs_markdown": self.docs_markdown,
            "ttl_expires_at": self.ttl_expires_at,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ScorecardRecord:
    """Maturity Scorecard with ordered levels (Basic/Bronze/Silver/Gold) and declarative rules."""

    scorecard_id: str
    tenant_id: str
    blueprint_id: str
    title: str
    description: str = ""
    levels: list[dict[str, Any]] = field(default_factory=list)
    rules: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Scorecard record to a JSON-safe dictionary."""
        return {
            "scorecard_id": self.scorecard_id,
            "tenant_id": self.tenant_id,
            "blueprint_id": self.blueprint_id,
            "title": self.title,
            "description": self.description,
            "levels": list(self.levels),
            "rules": list(self.rules),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class CampaignRecord:
    """Time-bound Engineering Standards Initiative / Migration Campaign."""

    campaign_id: str
    tenant_id: str
    title: str
    blueprint_id: str
    scorecard_id: str
    description: str = ""
    target_level: str = "Gold"
    due_date: str = ""
    owner_team: str = "platform"
    status: str = "active"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Campaign record to a JSON-safe dictionary."""
        return {
            "campaign_id": self.campaign_id,
            "tenant_id": self.tenant_id,
            "title": self.title,
            "description": self.description,
            "blueprint_id": self.blueprint_id,
            "scorecard_id": self.scorecard_id,
            "target_level": self.target_level,
            "due_date": self.due_date,
            "owner_team": self.owner_team,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class SelfServiceActionRecord:
    """Self-Service Action definition with dynamic JSON-Schema inputs, RBAC, and approvals."""

    action_id: str
    tenant_id: str
    identifier: str
    title: str
    description: str = ""
    icon: str = "zap"
    category: str = "Feature Release"
    operation: str = "create"
    blueprint_id: str | None = None
    cta_label: str = "Execute"
    input_schema: dict[str, Any] = field(default_factory=dict)
    execution_backend: str = "catalog_upsert"
    execution_config: dict[str, Any] = field(default_factory=dict)
    require_approval: bool = False
    approver_roles: list[str] = field(default_factory=list)
    allowed_roles: list[str] = field(default_factory=list)
    ttl_hours: int | None = None
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Self-Service Action record to a JSON-safe dictionary."""
        return {
            "action_id": self.action_id,
            "tenant_id": self.tenant_id,
            "identifier": self.identifier,
            "title": self.title,
            "description": self.description,
            "icon": self.icon,
            "category": self.category,
            "operation": self.operation,
            "blueprint_id": self.blueprint_id,
            "cta_label": self.cta_label,
            "input_schema": dict(self.input_schema),
            "execution_backend": self.execution_backend,
            "execution_config": dict(self.execution_config),
            "require_approval": self.require_approval,
            "approver_roles": list(self.approver_roles),
            "allowed_roles": list(self.allowed_roles),
            "ttl_hours": self.ttl_hours,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ActionRunRecord:
    """Execution record and audit log for a triggered Self-Service Action."""

    action_run_id: str
    tenant_id: str
    action_id: str
    action_title: str = ""
    entity_identifier: str | None = None
    status: str = "succeeded"
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    logs: list[dict[str, Any]] = field(default_factory=list)
    triggered_by: str = "system"
    approved_by: str | None = None
    linked_run_id: str | None = None
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Self-Service Action Run record to a JSON-safe dictionary."""
        return {
            "action_run_id": self.action_run_id,
            "tenant_id": self.tenant_id,
            "action_id": self.action_id,
            "action_title": self.action_title,
            "entity_identifier": self.entity_identifier,
            "status": self.status,
            "inputs": dict(self.inputs),
            "outputs": dict(self.outputs),
            "logs": list(self.logs),
            "triggered_by": self.triggered_by,
            "approved_by": self.approved_by,
            "linked_run_id": self.linked_run_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class AutomationRecord:
    """Event-driven Automation / Visual Workflow DAG with HITL branches."""

    automation_id: str
    tenant_id: str
    title: str
    description: str = ""
    enabled: bool = True
    trigger_type: str = "entity_updated"
    trigger_blueprint_id: str | None = None
    condition: dict[str, Any] = field(default_factory=dict)
    dag_nodes: list[dict[str, Any]] = field(default_factory=list)
    dag_edges: list[dict[str, Any]] = field(default_factory=list)
    action_config: dict[str, Any] = field(default_factory=dict)
    run_count: int = 0
    last_triggered_at: str | None = None
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Automation record to a JSON-safe dictionary."""
        return {
            "automation_id": self.automation_id,
            "tenant_id": self.tenant_id,
            "title": self.title,
            "description": self.description,
            "enabled": self.enabled,
            "trigger_type": self.trigger_type,
            "trigger_blueprint_id": self.trigger_blueprint_id,
            "condition": dict(self.condition),
            "dag_nodes": list(self.dag_nodes),
            "dag_edges": list(self.dag_edges),
            "action_config": dict(self.action_config),
            "run_count": self.run_count,
            "last_triggered_at": self.last_triggered_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class DashboardRecord:
    """Customizable persona dashboard containing modular analytics and action widgets."""

    dashboard_id: str
    tenant_id: str
    slug: str
    title: str
    persona: str = "all"
    description: str = ""
    widgets: list[dict[str, Any]] = field(default_factory=list)
    is_private: bool = False
    created_by: str = "system"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Dashboard record to a JSON-safe dictionary."""
        return {
            "dashboard_id": self.dashboard_id,
            "tenant_id": self.tenant_id,
            "slug": self.slug,
            "title": self.title,
            "persona": self.persona,
            "description": self.description,
            "widgets": list(self.widgets),
            "is_private": self.is_private,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class IntegrationRecord:
    """Ocean-style Data Source / Exporter with declarative JQ/path mapping rules."""

    integration_id: str
    tenant_id: str
    kind: str
    title: str
    status: str = "connected"
    target_blueprint_id: str = "service"
    mapping_yaml: str = ""
    sample_payload: dict[str, Any] = field(default_factory=dict)
    entities_synced: int = 0
    last_sync_at: str | None = None
    last_error: str = ""
    event_log: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Integration record to a JSON-safe dictionary."""
        return {
            "integration_id": self.integration_id,
            "tenant_id": self.tenant_id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "target_blueprint_id": self.target_blueprint_id,
            "mapping_yaml": self.mapping_yaml,
            "sample_payload": dict(self.sample_payload),
            "entities_synced": self.entities_synced,
            "last_sync_at": self.last_sync_at,
            "last_error": self.last_error,
            "event_log": list(self.event_log),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


__all__ = [
    "ActionRunRecord",
    "AutomationRecord",
    "BlueprintRecord",
    "CampaignRecord",
    "CatalogEntityRecord",
    "DashboardRecord",
    "IntegrationRecord",
    "ScorecardRecord",
    "SelfServiceActionRecord",
    "new_idp_id",
    "now_iso",
]
