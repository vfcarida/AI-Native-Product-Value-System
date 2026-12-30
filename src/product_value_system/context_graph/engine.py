"""Engineering Context Graph query, blast-radius, and indexing facade (W10-03)."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from product_value_system.context_graph.indexer import RepositoryGraphIndexer
from product_value_system.context_graph.models import (
    BlastRadiusReport,
    ContextSubgraph,
    CrossRepoBlastRadius,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
)
from product_value_system.context_graph.store import ContextGraphStore, SQLiteContextGraphStore

_PROTECTED_PREFIXES: tuple[str, ...] = (
    "policies/",
    "src/product_value_system/policy/",
    "src/product_value_system/security/",
    "src/product_value_system/compliance/",
    "alembic/",
    "migrations/",
    "deploy/",
    ".github/workflows/",
)


def _estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~4 chars/token)."""
    return max(1, (len(text) + 3) // 4) if text else 0


def _norm_path(raw: str) -> str:
    """Normalize a repository-relative path to POSIX format."""
    clean = raw.replace("\\", "/").strip()
    while clean.startswith("./"):
        clean = clean[2:]
    return clean.lstrip("/")


class EngineeringContextGraph:
    """High-level Context Lake engine for symbol lookup, RAG reduction, and blast radius."""

    def __init__(
        self,
        store: ContextGraphStore | None = None,
        *,
        indexer: RepositoryGraphIndexer | None = None,
    ) -> None:
        self.store: ContextGraphStore = store or SQLiteContextGraphStore(":memory:")
        self.indexer = indexer or RepositoryGraphIndexer()
        self._initialized = False

    async def initialize(self) -> None:
        """Ensure backing graph storage is initialized."""
        if not self._initialized:
            await self.store.initialize()
            self._initialized = True

    async def close(self) -> None:
        """Release underlying graph store connections."""
        await self.store.close()
        self._initialized = False

    async def index_repository(
        self,
        repo_root: Path | str,
        *,
        tenant_id: str = "default",
        max_files: int = 600,
    ) -> dict[str, Any]:
        """Full-scan ``repo_root`` into the Engineering Context Graph."""
        await self.initialize()
        nodes, edges = self.indexer.collect_repository_graph(
            repo_root, tenant_id=tenant_id, max_files=max_files
        )
        n_count = await self.store.upsert_nodes(nodes)
        e_count = await self.store.upsert_edges(edges)
        return {
            "tenant_id": tenant_id,
            "repo_root": str(Path(repo_root).resolve()),
            "nodes_indexed": n_count,
            "edges_indexed": e_count,
        }

    async def index_changed_files(
        self,
        repo_root: Path | str,
        changed_files: Sequence[str],
        *,
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        """Incrementally re-index only ``changed_files`` (e.g. from ``git diff``)."""
        await self.initialize()
        norm_files = [_norm_path(p) for p in changed_files if p and p.strip()]
        deleted = 0
        for rel_path in norm_files:
            deleted += await self.store.delete_nodes_by_path(tenant_id, rel_path)
        nodes, edges = self.indexer.collect_repository_graph(
            repo_root, tenant_id=tenant_id, only_files=norm_files
        )
        n_count = await self.store.upsert_nodes(nodes)
        e_count = await self.store.upsert_edges(edges)
        return {
            "tenant_id": tenant_id,
            "files_processed": len(norm_files),
            "stale_nodes_removed": deleted,
            "nodes_indexed": n_count,
            "edges_indexed": e_count,
        }

    async def record_entity(
        self,
        *,
        node_id: str,
        node_type: NodeType,
        name: str,
        tenant_id: str = "default",
        path: str = "",
        summary: str = "",
        metadata: dict[str, Any] | None = None,
        edges: Sequence[tuple[str, EdgeType]] = (),
    ) -> GraphNode:
        """Upsert an operational entity (Service, Owner, PR, Incident, SLO) and edges."""
        await self.initialize()
        node = GraphNode(
            node_id=node_id,
            tenant_id=tenant_id,
            node_type=node_type,
            name=name,
            path=_norm_path(path) if path else "",
            summary=summary,
            metadata=dict(metadata or {}),
        )
        await self.store.upsert_nodes([node])
        if edges:
            built_edges = [
                GraphEdge(
                    edge_id=f"edge:{node_id}:{etype.value}:{target_id}",
                    tenant_id=tenant_id,
                    source_id=node_id,
                    target_id=target_id,
                    edge_type=etype,
                )
                for target_id, etype in edges
            ]
            await self.store.upsert_edges(built_edges)
        return node

    async def query_context(
        self,
        query: str,
        *,
        tenant_id: str = "default",
        paths: Sequence[str] = (),
        node_types: Sequence[NodeType] = (),
        max_tokens: int = 2000,
        top_k: int = 15,
    ) -> ContextSubgraph:
        """Retrieve a compact token-budgeted subgraph matching ``query`` and ``paths``."""
        await self.initialize()
        candidates = await self.store.search_nodes(
            tenant_id,
            query=query,
            node_types=node_types,
            paths=paths,
            limit=top_k,
        )
        selected: list[GraphNode] = []
        used_tokens = 0
        raw_dump_tokens = 0
        for node in candidates:
            entry_text = f"{node.node_type.value} {node.name} {node.path} {node.summary}"
            entry_tokens = _estimate_tokens(entry_text)
            loc = int(node.metadata.get("loc", 40))
            raw_dump_tokens += max(entry_tokens, loc * 10)
            if used_tokens + entry_tokens > max_tokens and selected:
                break
            selected.append(node)
            used_tokens += entry_tokens

        edges = await self.store.get_edges_for_nodes(
            tenant_id, [n.node_id for n in selected]
        )
        savings = (
            max(0.0, (1.0 - (used_tokens / raw_dump_tokens)) * 100.0)
            if raw_dump_tokens > 0
            else 0.0
        )
        return ContextSubgraph(
            query=query,
            tenant_id=tenant_id,
            nodes=tuple(selected),
            edges=tuple(edges),
            estimated_tokens=used_tokens,
            raw_dump_tokens=raw_dump_tokens,
            token_savings_pct=savings,
        )

    async def _traverse_reverse_dependents(
        self,
        tenant_id: str,
        seed_ids: set[str],
        *,
        max_hops: int,
    ) -> list[GraphNode]:
        """BFS traversal over reverse dependency edges up to ``max_hops``."""
        visited = set(seed_ids)
        frontier: deque[tuple[str, int]] = deque((nid, 0) for nid in seed_ids)
        transitive: list[GraphNode] = []

        while frontier:
            current_depth = frontier[0][1]
            if current_depth >= max_hops:
                break
            batch_ids: list[str] = []
            while frontier and frontier[0][1] == current_depth:
                batch_ids.append(frontier.popleft()[0])
            dependents = await self.store.get_reverse_dependents(tenant_id, batch_ids)
            for dep in dependents:
                if dep.node_id not in visited:
                    visited.add(dep.node_id)
                    transitive.append(dep)
                    frontier.append((dep.node_id, current_depth + 1))
        return transitive

    async def compute_blast_radius(
        self,
        changed_files: Sequence[str],
        *,
        tenant_id: str = "default",
        max_hops: int = 2,
    ) -> BlastRadiusReport:
        """Compute direct and transitive change blast radius over reverse dependency edges."""
        await self.initialize()
        norm_files = tuple(_norm_path(p) for p in changed_files if p and p.strip())
        direct_nodes: list[GraphNode] = []
        for path in norm_files:
            direct_nodes.extend(await self.store.find_nodes_by_path(tenant_id, path))

        direct_ids = {n.node_id for n in direct_nodes}
        transitive_nodes = await self._traverse_reverse_dependents(
            tenant_id, direct_ids, max_hops=max_hops
        )

        protected = tuple(
            p for p in norm_files if any(p.startswith(prefix) for prefix in _PROTECTED_PREFIXES)
        )
        services = sorted(
            {
                n.name
                for n in (*direct_nodes, *transitive_nodes)
                if n.node_type == NodeType.SERVICE
            }
        )
        score = min(
            100.0,
            len(norm_files) * 4.0
            + len(transitive_nodes) * 6.0
            + len(protected) * 25.0
            + len(services) * 10.0,
        )
        return BlastRadiusReport(
            changed_files=norm_files,
            directly_affected_nodes=tuple(sorted(direct_ids)),
            transitively_affected_nodes=tuple(sorted(n.node_id for n in transitive_nodes)),
            affected_services=tuple(services),
            protected_paths_touched=protected,
            blast_radius_score=score,
            risk_tier=self._classify_risk_tier(score, protected),
        )

    @staticmethod
    def _classify_risk_tier(score: float, protected: Sequence[str]) -> str:
        """Map blast-radius score and protected paths to a risk tier."""
        if score >= 75.0 or len(protected) >= 2:
            return "critical"
        if score >= 45.0 or len(protected) == 1:
            return "high"
        if score >= 20.0:
            return "medium"
        return "low"

    async def record_cross_repo_link(
        self,
        *,
        tenant_id: str = "default",
        source_repo: str,
        target_entity: str,
        edge_type: EdgeType,
        provenance_confidence: str = "proven",
        codeowner: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> GraphEdge:
        """Record a typed cross-repo dependency edge tagged ``proven`` or ``inferred``."""
        await self.initialize()
        src_id = f"repo:{source_repo}"
        dst_id = target_entity if ":" in target_entity else f"repo:{target_entity}"
        src_node = GraphNode(
            node_id=src_id,
            tenant_id=tenant_id,
            node_type=NodeType.REPOSITORY,
            name=source_repo,
            metadata={"codeowner": codeowner} if codeowner else {},
        )
        dst_node = GraphNode(
            node_id=dst_id,
            tenant_id=tenant_id,
            node_type=NodeType.SERVICE if dst_id.startswith("service:") else NodeType.REPOSITORY,
            name=target_entity.split(":", 1)[-1],
            metadata={"codeowner": codeowner} if codeowner else {},
        )
        await self.store.upsert_nodes([src_node, dst_node])
        edge_meta = dict(metadata or {})
        edge_meta["provenance_confidence"] = provenance_confidence
        if codeowner:
            edge_meta["codeowner"] = codeowner
        edge = GraphEdge(
            edge_id=f"xrepo:{src_id}:{edge_type.value}:{dst_id}",
            tenant_id=tenant_id,
            source_id=src_id,
            target_id=dst_id,
            edge_type=edge_type,
            metadata=edge_meta,
            provenance_confidence=provenance_confidence,
        )
        await self.store.upsert_edges([edge])
        return edge

    async def compute_cross_repo_blast_radius(
        self,
        repo: str,
        *,
        tenant_id: str = "default",
        high_fanout_threshold: int = 5,
    ) -> CrossRepoBlastRadius:
        """Compute cross-repository consumers, proven vs. inferred edges, and fan-out."""
        await self.initialize()
        repo_node_id = f"repo:{repo}"
        dependents = await self.store.get_reverse_dependents(tenant_id, [repo_node_id])
        edges = await self.store.get_edges_for_nodes(tenant_id, [repo_node_id])

        proven: list[str] = []
        inferred: list[str] = []
        topics: list[str] = []
        owners: list[str] = []
        dep_by_id = {d.node_id: d for d in dependents}

        for edge in edges:
            conf = str(edge.metadata.get("provenance_confidence", edge.provenance_confidence))
            if edge.target_id == repo_node_id:
                dep_node = dep_by_id.get(edge.source_id)
                dep_name = (
                    dep_node.name
                    if dep_node is not None
                    else edge.source_id.removeprefix("repo:")
                )
                if conf == "inferred":
                    inferred.append(dep_name)
                else:
                    proven.append(dep_name)
            if edge.edge_type in {EdgeType.PRODUCES_TOPIC, EdgeType.SUBSCRIBES_TOPIC}:
                topics.append(edge.target_id)
            if edge.edge_type == EdgeType.OWNED_BY_CODEOWNER:
                owners.append(edge.target_id.split(":", 1)[-1])
            edge_owner = str(edge.metadata.get("codeowner") or "").strip()
            if edge_owner:
                owners.append(edge_owner)

        for dep in dependents:
            owner = str(dep.metadata.get("codeowner") or "").strip()
            if owner:
                owners.append(owner)

        affected = sorted(set(proven) | set(inferred))
        fanout = len(set(proven))
        return CrossRepoBlastRadius(
            source_repo=repo,
            affected_repos=tuple(affected),
            proven_dependents=tuple(sorted(set(proven))),
            inferred_dependents=tuple(sorted(set(inferred))),
            shared_lib_fanout=fanout,
            is_high_fanout_shared_lib=fanout >= high_fanout_threshold,
            impacted_topics=tuple(sorted(set(topics))),
            required_codeowners=tuple(sorted(set(owners))),
        )

    async def stats(self, tenant_id: str = "default") -> dict[str, Any]:
        """Return aggregate Context Graph node and edge counts."""
        await self.initialize()
        return await self.store.stats(tenant_id)


__all__ = ["EngineeringContextGraph"]
