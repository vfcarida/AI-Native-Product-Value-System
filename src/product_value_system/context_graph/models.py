"""Typed entity and edge models for the Engineering Context Graph (W10-03)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class NodeType(str, Enum):
    """Canonical node categories in the Engineering Context Graph."""

    SERVICE = "service"
    REPOSITORY = "repository"
    MODULE = "module"
    SYMBOL = "symbol"
    OWNER = "owner"
    SPEC = "spec"
    ADR = "adr"
    PR = "pr"
    INCIDENT = "incident"
    SLO = "slo"
    SKILL = "skill"


class EdgeType(str, Enum):
    """Canonical relationship edges connecting Context Graph entities."""

    CONTAINS = "contains"
    IMPORTS = "imports"
    CALLS = "calls"
    OWNED_BY = "owned_by"
    IMPLEMENTS = "implements"
    GOVERNED_BY = "governed_by"
    AFFECTS = "affects"
    DEPENDS_ON = "depends_on"
    CONSUMES_API = "consumes_api"
    PRODUCES_TOPIC = "produces_topic"
    SUBSCRIBES_TOPIC = "subscribes_topic"
    OWNS_TABLE = "owns_table"
    SHARED_LIB_DEPENDENCY = "shared_lib_dependency"
    OWNED_BY_CODEOWNER = "owned_by_codeowner"


@dataclass(frozen=True)
class GraphNode:
    """Single entity indexed in the Engineering Context Graph."""

    node_id: str
    tenant_id: str
    node_type: NodeType
    name: str
    path: str = ""
    summary: str = ""
    content_hash: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this node to a JSON-safe dictionary."""
        return {
            "node_id": self.node_id,
            "tenant_id": self.tenant_id,
            "node_type": self.node_type.value,
            "name": self.name,
            "path": self.path,
            "summary": self.summary,
            "content_hash": self.content_hash,
            "metadata": dict(self.metadata),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True)
class GraphEdge:
    """Directed typed relationship between two Context Graph nodes."""

    edge_id: str
    tenant_id: str
    source_id: str
    target_id: str
    edge_type: EdgeType
    weight: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)
    provenance_confidence: str = "proven"  # "proven" | "inferred"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this edge to a JSON-safe dictionary."""
        return {
            "edge_id": self.edge_id,
            "tenant_id": self.tenant_id,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "edge_type": self.edge_type.value,
            "weight": round(self.weight, 4),
            "provenance_confidence": self.provenance_confidence,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class ContextSubgraph:
    """Token-budgeted Context Graph retrieval result ready for LLM injection."""

    query: str
    tenant_id: str
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    estimated_tokens: int
    raw_dump_tokens: int
    token_savings_pct: float

    def render_markdown(self) -> str:
        """Render a compact Markdown context brief for an agent prompt."""
        lines: list[str] = [
            f"### Context Graph Subgraph ({len(self.nodes)} nodes, ~{self.estimated_tokens} tokens)"
        ]
        for node in self.nodes:
            loc = f" (`{node.path}`)" if node.path else ""
            desc = f" — {node.summary}" if node.summary else ""
            lines.append(f"- [{node.node_type.value}] **{node.name}**{loc}{desc}")
        if self.edges:
            lines.append("")
            lines.append("#### Key Relationships")
            for edge in self.edges[:20]:
                lines.append(f"- `{edge.source_id}` --{edge.edge_type.value}--> `{edge.target_id}`")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this subgraph to a JSON-safe dictionary."""
        return {
            "query": self.query,
            "tenant_id": self.tenant_id,
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "estimated_tokens": self.estimated_tokens,
            "raw_dump_tokens": self.raw_dump_tokens,
            "token_savings_pct": round(self.token_savings_pct, 2),
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
        }


@dataclass(frozen=True)
class BlastRadiusReport:
    """Deterministic change impact analysis computed over Context Graph edges."""

    changed_files: tuple[str, ...]
    directly_affected_nodes: tuple[str, ...]
    transitively_affected_nodes: tuple[str, ...]
    affected_services: tuple[str, ...]
    protected_paths_touched: tuple[str, ...]
    blast_radius_score: float  # 0.0 .. 100.0
    risk_tier: str  # low | medium | high | critical

    def to_dict(self) -> dict[str, Any]:
        """Serialize this blast-radius report to a JSON-safe dictionary."""
        return {
            "changed_files": list(self.changed_files),
            "directly_affected_count": len(self.directly_affected_nodes),
            "transitively_affected_count": len(self.transitively_affected_nodes),
            "directly_affected_nodes": list(self.directly_affected_nodes),
            "transitively_affected_nodes": list(self.transitively_affected_nodes),
            "affected_services": list(self.affected_services),
            "protected_paths_touched": list(self.protected_paths_touched),
            "blast_radius_score": round(self.blast_radius_score, 2),
            "risk_tier": self.risk_tier,
        }


@dataclass(frozen=True)
class CrossRepoBlastRadius:
    """Cross-repository coordination graph blast radius (Wave 26C)."""

    source_repo: str
    affected_repos: tuple[str, ...]
    proven_dependents: tuple[str, ...]
    inferred_dependents: tuple[str, ...]
    shared_lib_fanout: int
    is_high_fanout_shared_lib: bool
    impacted_topics: tuple[str, ...]
    required_codeowners: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize cross-repo blast radius to a JSON-safe dictionary."""
        return {
            "source_repo": self.source_repo,
            "affected_repos": list(self.affected_repos),
            "proven_dependents": list(self.proven_dependents),
            "inferred_dependents": list(self.inferred_dependents),
            "shared_lib_fanout": self.shared_lib_fanout,
            "is_high_fanout_shared_lib": self.is_high_fanout_shared_lib,
            "impacted_topics": list(self.impacted_topics),
            "required_codeowners": list(self.required_codeowners),
        }


__all__ = [
    "BlastRadiusReport",
    "ContextSubgraph",
    "CrossRepoBlastRadius",
    "EdgeType",
    "GraphEdge",
    "GraphNode",
    "NodeType",
]
