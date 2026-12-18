"""Async non-blocking SQLite store for the Engineering Context Graph (W10-03)."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, TypeVar, runtime_checkable

from product_value_system.context_graph.models import EdgeType, GraphEdge, GraphNode, NodeType

_T = TypeVar("_T")
_TOKEN_RE = re.compile(r"[a-z0-9_]+")

_SQLITE_CG_SCHEMA = """
CREATE TABLE IF NOT EXISTS context_graph_nodes (
    node_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    node_type TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cg_nodes_tenant_type
    ON context_graph_nodes(tenant_id, node_type);
CREATE INDEX IF NOT EXISTS idx_cg_nodes_tenant_path
    ON context_graph_nodes(tenant_id, path);

CREATE TABLE IF NOT EXISTS context_graph_edges (
    edge_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    metadata TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (source_id) REFERENCES context_graph_nodes(node_id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES context_graph_nodes(node_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_cg_edges_src_dst
    ON context_graph_edges(tenant_id, source_id, target_id);
"""


def _parse_dt(raw: Any) -> datetime:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(raw))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _tokenize(text: str) -> set[str]:
    """Extract lowercase lexical tokens for lightweight ranking."""
    return set(_TOKEN_RE.findall(text.lower()))


@runtime_checkable
class ContextGraphStore(Protocol):
    """Persistence contract for the Engineering Context Graph."""

    async def initialize(self) -> None:
        """Initialize backing tables and indexes."""
        ...

    async def close(self) -> None:
        """Release underlying connections."""
        ...

    async def upsert_nodes(self, nodes: Sequence[GraphNode]) -> int:
        """Insert or update a batch of graph nodes."""
        ...

    async def upsert_edges(self, edges: Sequence[GraphEdge]) -> int:
        """Insert or update a batch of graph edges."""
        ...

    async def delete_nodes_by_path(self, tenant_id: str, path: str) -> int:
        """Delete all nodes (and cascading edges) bound to ``path`` for incremental re-index."""
        ...

    async def find_nodes_by_path(self, tenant_id: str, path: str) -> list[GraphNode]:
        """Return all graph nodes associated with ``path``."""
        ...

    async def search_nodes(
        self,
        tenant_id: str,
        *,
        query: str = "",
        node_types: Sequence[NodeType] = (),
        paths: Sequence[str] = (),
        limit: int = 20,
    ) -> list[GraphNode]:
        """Rank and retrieve graph nodes matching ``query``, ``node_types``, or ``paths``."""
        ...

    async def get_edges_for_nodes(
        self, tenant_id: str, node_ids: Sequence[str]
    ) -> list[GraphEdge]:
        """Fetch outgoing and incoming edges attached to ``node_ids``."""
        ...

    async def get_reverse_dependents(
        self, tenant_id: str, target_ids: Sequence[str]
    ) -> list[GraphNode]:
        """Return nodes that point into any of ``target_ids`` via dependency edges."""
        ...

    async def stats(self, tenant_id: str) -> dict[str, Any]:
        """Return node and edge counts grouped by type for observability."""
        ...


class SQLiteContextGraphStore:
    """Thread-safe non-blocking SQLite WAL backend for ``EngineeringContextGraph``."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    async def _run_db(self, fn: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
        """Run a blocking SQLite operation on a worker thread under ``self._lock``."""

        def _locked() -> _T:
            with self._lock:
                return fn(*args, **kwargs)

        return await asyncio.to_thread(_locked)

    def _require_conn(self) -> sqlite3.Connection:
        """Return initialized SQLite connection or raise ``RuntimeError``."""
        if self._conn is None:
            raise RuntimeError("SQLiteContextGraphStore not initialized; call initialize() first")
        return self._conn

    def _initialize_sync(self) -> None:
        if self._conn is not None:
            return
        is_mem = self.db_path == ":memory:"
        if not is_mem:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if not is_mem:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript(_SQLITE_CG_SCHEMA)
        conn.commit()
        self._conn = conn

    async def initialize(self) -> None:
        """Initialize the SQLite Context Graph schema off the event loop."""
        await self._run_db(self._initialize_sync)

    def _close_sync(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    async def close(self) -> None:
        """Close the SQLite connection safely off the event loop."""
        await self._run_db(self._close_sync)

    @staticmethod
    def _row_to_node(row: Any) -> GraphNode:
        raw_meta = row["metadata"]
        meta = raw_meta if isinstance(raw_meta, dict) else json.loads(str(raw_meta or "{}"))
        return GraphNode(
            node_id=str(row["node_id"]),
            tenant_id=str(row["tenant_id"]),
            node_type=NodeType(str(row["node_type"])),
            name=str(row["name"]),
            path=str(row["path"] or ""),
            summary=str(row["summary"] or ""),
            content_hash=str(row["content_hash"] or ""),
            metadata=meta if isinstance(meta, dict) else {},
            updated_at=_parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_edge(row: Any) -> GraphEdge:
        raw_meta = row["metadata"]
        meta = raw_meta if isinstance(raw_meta, dict) else json.loads(str(raw_meta or "{}"))
        return GraphEdge(
            edge_id=str(row["edge_id"]),
            tenant_id=str(row["tenant_id"]),
            source_id=str(row["source_id"]),
            target_id=str(row["target_id"]),
            edge_type=EdgeType(str(row["edge_type"])),
            weight=float(row["weight"]),
            metadata=meta if isinstance(meta, dict) else {},
        )

    def _upsert_nodes_sync(self, nodes: Sequence[GraphNode]) -> int:
        if not nodes:
            return 0
        conn = self._require_conn()
        conn.executemany(
            """
            INSERT INTO context_graph_nodes (
                node_id, tenant_id, node_type, name, path, summary,
                content_hash, metadata, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                node_type = excluded.node_type,
                name = excluded.name,
                path = excluded.path,
                summary = excluded.summary,
                content_hash = excluded.content_hash,
                metadata = excluded.metadata,
                updated_at = excluded.updated_at
            """,
            [
                (
                    n.node_id,
                    n.tenant_id,
                    n.node_type.value,
                    n.name,
                    n.path,
                    n.summary,
                    n.content_hash,
                    json.dumps(n.metadata, sort_keys=True),
                    n.updated_at.isoformat(),
                )
                for n in nodes
            ],
        )
        conn.commit()
        return len(nodes)

    async def upsert_nodes(self, nodes: Sequence[GraphNode]) -> int:
        """Batch-upsert graph nodes asynchronously."""
        return await self._run_db(self._upsert_nodes_sync, nodes)

    def _upsert_edges_sync(self, edges: Sequence[GraphEdge]) -> int:
        if not edges:
            return 0
        conn = self._require_conn()
        valid_ids = {
            str(r[0])
            for r in conn.execute("SELECT node_id FROM context_graph_nodes").fetchall()
        }
        filtered = [e for e in edges if e.source_id in valid_ids and e.target_id in valid_ids]
        if not filtered:
            return 0
        conn.executemany(
            """
            INSERT INTO context_graph_edges (
                edge_id, tenant_id, source_id, target_id, edge_type, weight, metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(edge_id) DO UPDATE SET
                edge_type = excluded.edge_type,
                weight = excluded.weight,
                metadata = excluded.metadata
            """,
            [
                (
                    e.edge_id,
                    e.tenant_id,
                    e.source_id,
                    e.target_id,
                    e.edge_type.value,
                    float(e.weight),
                    json.dumps(e.metadata, sort_keys=True),
                )
                for e in filtered
            ],
        )
        conn.commit()
        return len(filtered)

    async def upsert_edges(self, edges: Sequence[GraphEdge]) -> int:
        """Batch-upsert valid graph edges asynchronously."""
        return await self._run_db(self._upsert_edges_sync, edges)

    def _delete_nodes_by_path_sync(self, tenant_id: str, path: str) -> int:
        conn = self._require_conn()
        cur = conn.execute(
            "DELETE FROM context_graph_nodes WHERE tenant_id = ? AND path = ?",
            (tenant_id, path),
        )
        conn.commit()
        return int(cur.rowcount)

    async def delete_nodes_by_path(self, tenant_id: str, path: str) -> int:
        """Delete stale nodes for ``path`` before incremental re-indexing."""
        return await self._run_db(self._delete_nodes_by_path_sync, tenant_id, path)

    def _find_nodes_by_path_sync(self, tenant_id: str, path: str) -> list[GraphNode]:
        conn = self._require_conn()
        rows = conn.execute(
            "SELECT * FROM context_graph_nodes WHERE tenant_id = ? AND path = ?",
            (tenant_id, path),
        ).fetchall()
        return [self._row_to_node(r) for r in rows]

    async def find_nodes_by_path(self, tenant_id: str, path: str) -> list[GraphNode]:
        """Return all indexed nodes belonging to ``path``."""
        return await self._run_db(self._find_nodes_by_path_sync, tenant_id, path)

    def _search_nodes_sync(
        self,
        tenant_id: str,
        query: str,
        node_types: Sequence[NodeType],
        paths: Sequence[str],
        limit: int,
    ) -> list[GraphNode]:
        conn = self._require_conn()
        rows = conn.execute(
            "SELECT * FROM context_graph_nodes WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchall()
        allowed_types = {nt.value for nt in node_types}
        norm_paths = {p.replace("\\", "/").lstrip("./") for p in paths if p}
        q_tokens = _tokenize(query)

        scored: list[tuple[float, GraphNode]] = []
        for row in rows:
            if allowed_types and str(row["node_type"]) not in allowed_types:
                continue
            node = self._row_to_node(row)
            score = self._score_node(node, q_tokens, norm_paths, query)
            if score > 0.0:
                scored.append((score, node))
        scored.sort(key=lambda item: (-item[0], item[1].node_id))
        return [n for _, n in scored[: max(1, limit)]]

    @staticmethod
    def _score_node(
        node: GraphNode, q_tokens: set[str], norm_paths: set[str], raw_query: str
    ) -> float:
        """Compute deterministic relevance score combining path match and lexical overlap."""
        score = 0.0
        if norm_paths and node.path in norm_paths:
            score += 5.0
        if not q_tokens:
            return score if norm_paths else 1.0
        haystack = _tokenize(f"{node.name} {node.path} {node.summary} {node.node_type.value}")
        overlap = len(q_tokens & haystack)
        score += float(overlap) * 2.0
        if raw_query.strip().lower() in node.name.lower():
            score += 3.0
        return score

    async def search_nodes(
        self,
        tenant_id: str,
        *,
        query: str = "",
        node_types: Sequence[NodeType] = (),
        paths: Sequence[str] = (),
        limit: int = 20,
    ) -> list[GraphNode]:
        """Search and rank graph nodes by lexical relevance and path affinity."""
        return await self._run_db(
            self._search_nodes_sync, tenant_id, query, node_types, paths, limit
        )

    def _get_edges_for_nodes_sync(
        self, tenant_id: str, node_ids: Sequence[str]
    ) -> list[GraphEdge]:
        if not node_ids:
            return []
        conn = self._require_conn()
        placeholders = ",".join("?" for _ in node_ids)
        params = [tenant_id, *node_ids, *node_ids]
        rows = conn.execute(
            f"SELECT * FROM context_graph_edges WHERE tenant_id = ? "
            f"AND (source_id IN ({placeholders}) OR target_id IN ({placeholders}))",
            params,
        ).fetchall()
        return [self._row_to_edge(r) for r in rows]

    async def get_edges_for_nodes(
        self, tenant_id: str, node_ids: Sequence[str]
    ) -> list[GraphEdge]:
        """Retrieve all edges adjacent to ``node_ids``."""
        return await self._run_db(self._get_edges_for_nodes_sync, tenant_id, node_ids)

    def _get_reverse_dependents_sync(
        self, tenant_id: str, target_ids: Sequence[str]
    ) -> list[GraphNode]:
        if not target_ids:
            return []
        conn = self._require_conn()
        placeholders = ",".join("?" for _ in target_ids)
        rows = conn.execute(
            f"""
            SELECT DISTINCT n.*
            FROM context_graph_edges e
            JOIN context_graph_nodes n ON n.node_id = e.source_id
            WHERE e.tenant_id = ?
              AND e.target_id IN ({placeholders})
              AND e.edge_type IN ('imports', 'depends_on', 'calls', 'implements')
            """,
            [tenant_id, *target_ids],
        ).fetchall()
        return [self._row_to_node(r) for r in rows]

    async def get_reverse_dependents(
        self, tenant_id: str, target_ids: Sequence[str]
    ) -> list[GraphNode]:
        """Return upstream nodes that import, call, or depend on ``target_ids``."""
        return await self._run_db(self._get_reverse_dependents_sync, tenant_id, target_ids)

    def _stats_sync(self, tenant_id: str) -> dict[str, Any]:
        conn = self._require_conn()
        node_rows = conn.execute(
            "SELECT node_type, COUNT(*) AS cnt FROM context_graph_nodes "
            "WHERE tenant_id = ? GROUP BY node_type",
            (tenant_id,),
        ).fetchall()
        edge_rows = conn.execute(
            "SELECT edge_type, COUNT(*) AS cnt FROM context_graph_edges "
            "WHERE tenant_id = ? GROUP BY edge_type",
            (tenant_id,),
        ).fetchall()
        by_node = {str(r["node_type"]): int(r["cnt"]) for r in node_rows}
        by_edge = {str(r["edge_type"]): int(r["cnt"]) for r in edge_rows}
        return {
            "tenant_id": tenant_id,
            "total_nodes": sum(by_node.values()),
            "total_edges": sum(by_edge.values()),
            "nodes_by_type": by_node,
            "edges_by_type": by_edge,
        }

    async def stats(self, tenant_id: str) -> dict[str, Any]:
        """Return aggregate Context Graph node and edge counts."""
        return await self._run_db(self._stats_sync, tenant_id)


__all__ = ["ContextGraphStore", "SQLiteContextGraphStore"]
