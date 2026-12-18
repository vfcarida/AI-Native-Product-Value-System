"""Engineering Context Graph ("Context Lake") package (W10-03 — v5.0.0).

Provides lazy PEP 562 exports for graph data models, async non-blocking SQLite
storage (matching Alembic revision ``009``), incremental AST/multi-language
repository indexing, and token-budgeted subgraph / blast-radius queries.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.context_graph.engine import EngineeringContextGraph
    from product_value_system.context_graph.indexer import RepositoryGraphIndexer
    from product_value_system.context_graph.models import (
        BlastRadiusReport,
        ContextSubgraph,
        EdgeType,
        GraphEdge,
        GraphNode,
        NodeType,
    )
    from product_value_system.context_graph.store import (
        ContextGraphStore,
        SQLiteContextGraphStore,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BlastRadiusReport": ("product_value_system.context_graph.models", "BlastRadiusReport"),
    "ContextGraphStore": ("product_value_system.context_graph.store", "ContextGraphStore"),
    "ContextSubgraph": ("product_value_system.context_graph.models", "ContextSubgraph"),
    "EdgeType": ("product_value_system.context_graph.models", "EdgeType"),
    "EngineeringContextGraph": (
        "product_value_system.context_graph.engine",
        "EngineeringContextGraph",
    ),
    "GraphEdge": ("product_value_system.context_graph.models", "GraphEdge"),
    "GraphNode": ("product_value_system.context_graph.models", "GraphNode"),
    "NodeType": ("product_value_system.context_graph.models", "NodeType"),
    "RepositoryGraphIndexer": (
        "product_value_system.context_graph.indexer",
        "RepositoryGraphIndexer",
    ),
    "SQLiteContextGraphStore": (
        "product_value_system.context_graph.store",
        "SQLiteContextGraphStore",
    ),
}


def __getattr__(name: str) -> Any:
    """Resolve exported Context Graph symbols lazily on first access."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public Context Graph exports."""
    return sorted(_LAZY_EXPORTS)


__all__ = [
    "BlastRadiusReport",
    "ContextGraphStore",
    "ContextSubgraph",
    "EdgeType",
    "EngineeringContextGraph",
    "GraphEdge",
    "GraphNode",
    "NodeType",
    "RepositoryGraphIndexer",
    "SQLiteContextGraphStore",
]
