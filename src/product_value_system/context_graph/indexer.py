"""Incremental multi-language repository indexer for the Context Graph (W10-03).

Extracts Modules, Symbols (Python AST + TypeScript/Go structural extractors),
Imports, ADRs, Specs, SLO definitions, and Skills with incremental ``git diff``
re-indexing support and zero heavy native dependencies.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

from product_value_system.context_graph.models import EdgeType, GraphEdge, GraphNode, NodeType

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".next",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        "htmlcov",
    }
)
_INDEXABLE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".go", ".md", ".yaml", ".yml"})
_TS_SYMBOL_RE = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function|class|interface|type|const)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.MULTILINE,
)
_TS_IMPORT_RE = re.compile(r"""from\s+["']([^"']+)["']""")
_GO_SYMBOL_RE = re.compile(
    r"^(?:func(?:\s*\([^)]+\))?\s+|type\s+)([A-Z][A-Za-z0-9_]*)", re.MULTILINE
)
_MD_TITLE_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


def _norm_rel(path: Path, root: Path) -> str:
    """Return a normalized POSIX relative path string."""
    return str(path.relative_to(root)).replace("\\", "/")


def _sha256_short(text: str) -> str:
    """Return a 16-char SHA-256 hex digest for content change tracking."""
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _module_node_id(tenant_id: str, rel_path: str) -> str:
    """Build deterministic node ID for a repository file or module."""
    return f"{tenant_id}:mod:{rel_path}"


def _edge_id(tenant_id: str, src: str, etype: EdgeType, dst: str) -> str:
    """Build deterministic SHA-256 edge identifier."""
    digest = hashlib.sha256(f"{tenant_id}|{src}|{etype.value}|{dst}".encode()).hexdigest()[:16]
    return f"edge:{digest}"


def _python_module_key(rel_path: str) -> str:
    """Convert a Python relative file path into its dotted module suffix."""
    cleaned = rel_path
    if cleaned.startswith("src/"):
        cleaned = cleaned[4:]
    cleaned = cleaned.removesuffix("/__init__.py").removesuffix(".py")
    return cleaned.replace("/", ".")


def _extract_python_file(
    rel_path: str, text: str, tenant_id: str
) -> tuple[list[GraphNode], list[tuple[str, str]]]:
    """Parse Python AST to extract module, symbols, and raw import module names."""
    mod_id = _module_node_id(tenant_id, rel_path)
    content_hash = _sha256_short(text)
    nodes: list[GraphNode] = []
    raw_imports: list[tuple[str, str]] = []

    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        nodes.append(
            GraphNode(
                node_id=mod_id,
                tenant_id=tenant_id,
                node_type=NodeType.MODULE,
                name=Path(rel_path).name,
                path=rel_path,
                summary="Python module (syntax error skipped)",
                content_hash=content_hash,
                metadata={"language": "python", "loc": len(text.splitlines())},
            )
        )
        return nodes, raw_imports

    mod_doc = (ast.get_docstring(tree) or "").splitlines()
    mod_summary = mod_doc[0][:180] if mod_doc else f"Python module {rel_path}"
    nodes.append(
        GraphNode(
            node_id=mod_id,
            tenant_id=tenant_id,
            node_type=NodeType.MODULE,
            name=_python_module_key(rel_path),
            path=rel_path,
            summary=mod_summary,
            content_hash=content_hash,
            metadata={"language": "python", "loc": len(text.splitlines())},
        )
    )

    for stmt in tree.body:
        if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc_lines = (ast.get_docstring(stmt) or "").splitlines()
            sym_summary = doc_lines[0][:160] if doc_lines else f"{type(stmt).__name__} {stmt.name}"
            nodes.append(
                GraphNode(
                    node_id=f"{tenant_id}:sym:{rel_path}::{stmt.name}",
                    tenant_id=tenant_id,
                    node_type=NodeType.SYMBOL,
                    name=stmt.name,
                    path=rel_path,
                    summary=sym_summary,
                    content_hash=content_hash,
                    metadata={"kind": type(stmt).__name__, "lineno": stmt.lineno},
                )
            )
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                raw_imports.append((mod_id, alias.name))
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            raw_imports.append((mod_id, stmt.module))
    return nodes, raw_imports


def _extract_ts_or_go_file(
    rel_path: str, text: str, tenant_id: str, suffix: str
) -> tuple[list[GraphNode], list[tuple[str, str]]]:
    """Extract exported symbols and imports from TypeScript or Go source files."""
    mod_id = _module_node_id(tenant_id, rel_path)
    content_hash = _sha256_short(text)
    lang = "typescript" if suffix in {".ts", ".tsx"} else "go"
    pattern = _TS_SYMBOL_RE if lang == "typescript" else _GO_SYMBOL_RE
    nodes: list[GraphNode] = [
        GraphNode(
            node_id=mod_id,
            tenant_id=tenant_id,
            node_type=NodeType.MODULE,
            name=Path(rel_path).stem,
            path=rel_path,
            summary=f"{lang.title()} module {rel_path}",
            content_hash=content_hash,
            metadata={"language": lang, "loc": len(text.splitlines())},
        )
    ]
    for sym_name in pattern.findall(text)[:40]:
        nodes.append(
            GraphNode(
                node_id=f"{tenant_id}:sym:{rel_path}::{sym_name}",
                tenant_id=tenant_id,
                node_type=NodeType.SYMBOL,
                name=sym_name,
                path=rel_path,
                summary=f"Exported {lang} symbol {sym_name}",
                content_hash=content_hash,
                metadata={"language": lang},
            )
        )
    raw_imports: list[tuple[str, str]] = []
    if lang == "typescript":
        for target in _TS_IMPORT_RE.findall(text):
            raw_imports.append((mod_id, target))
    return nodes, raw_imports


def _classify_doc_or_config(rel_path: str) -> NodeType | None:
    """Classify ADR, Spec, SLO, or Skill files into Context Graph ``NodeType``s."""
    lower = rel_path.lower()
    if lower.endswith("skill.md"):
        return NodeType.SKILL
    if "adr" in lower and lower.endswith(".md"):
        return NodeType.ADR
    if "slo" in lower and lower.endswith((".yaml", ".yml")):
        return NodeType.SLO
    if ("spec" in lower or "schemas/" in lower) and lower.endswith((".yaml", ".yml", ".md")):
        return NodeType.SPEC
    return None


class RepositoryGraphIndexer:
    """Extracts typed Context Graph nodes and dependency edges from a repository."""

    def extract_file(
        self, repo_root: Path, file_path: Path, *, tenant_id: str = "default"
    ) -> tuple[list[GraphNode], list[GraphEdge], list[tuple[str, str]]]:
        """Extract nodes, containment edges, and unresolved imports for a single file."""
        rel_path = _norm_rel(file_path, repo_root)
        suffix = file_path.suffix.lower()
        if suffix not in _INDEXABLE_SUFFIXES:
            return [], [], []
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return [], [], []

        nodes: list[GraphNode] = []
        raw_imports: list[tuple[str, str]] = []
        if suffix == ".py":
            nodes, raw_imports = _extract_python_file(rel_path, text, tenant_id)
        elif suffix in {".ts", ".tsx", ".go"}:
            nodes, raw_imports = _extract_ts_or_go_file(rel_path, text, tenant_id, suffix)
        else:
            doc_type = _classify_doc_or_config(rel_path)
            if doc_type is not None:
                title_match = _MD_TITLE_RE.search(text)
                summary = title_match.group(1).strip()[:180] if title_match else rel_path
                nodes.append(
                    GraphNode(
                        node_id=f"{tenant_id}:{doc_type.value}:{rel_path}",
                        tenant_id=tenant_id,
                        node_type=doc_type,
                        name=file_path.stem,
                        path=rel_path,
                        summary=summary,
                        content_hash=_sha256_short(text),
                        metadata={"loc": len(text.splitlines())},
                    )
                )

        edges: list[GraphEdge] = []
        if len(nodes) > 1:
            parent_id = nodes[0].node_id
            for child in nodes[1:]:
                edges.append(
                    GraphEdge(
                        edge_id=_edge_id(tenant_id, parent_id, EdgeType.CONTAINS, child.node_id),
                        tenant_id=tenant_id,
                        source_id=parent_id,
                        target_id=child.node_id,
                        edge_type=EdgeType.CONTAINS,
                    )
                )
        return nodes, edges, raw_imports

    def collect_repository_graph(
        self,
        repo_root: Path | str,
        *,
        tenant_id: str = "default",
        only_files: Sequence[str] | None = None,
        max_files: int = 600,
    ) -> tuple[list[GraphNode], list[GraphEdge]]:
        """Walk ``repo_root`` (or ``only_files``) and resolve cross-module import edges."""
        root = Path(repo_root).resolve()
        files = self._select_files(root, only_files=only_files, max_files=max_files)
        all_nodes: list[GraphNode] = []
        all_edges: list[GraphEdge] = []
        unresolved_imports: list[tuple[str, str]] = []

        for file_path in files:
            nodes, edges, imports = self.extract_file(root, file_path, tenant_id=tenant_id)
            all_nodes.extend(nodes)
            all_edges.extend(edges)
            unresolved_imports.extend(imports)

        module_index = {
            n.name: n.node_id for n in all_nodes if n.node_type == NodeType.MODULE
        }
        for src_id, imported_mod in unresolved_imports:
            target_id = module_index.get(imported_mod)
            if target_id is not None and target_id != src_id:
                all_edges.append(
                    GraphEdge(
                        edge_id=_edge_id(tenant_id, src_id, EdgeType.IMPORTS, target_id),
                        tenant_id=tenant_id,
                        source_id=src_id,
                        target_id=target_id,
                        edge_type=EdgeType.IMPORTS,
                    )
                )
        return all_nodes, all_edges

    @staticmethod
    def _select_files(
        root: Path, *, only_files: Sequence[str] | None, max_files: int
    ) -> list[Path]:
        """Return bounded list of indexable files under ``root``."""
        if only_files is not None:
            selected: list[Path] = []
            for raw in only_files:
                candidate = (root / raw).resolve()
                if candidate.is_file() and candidate.suffix.lower() in _INDEXABLE_SUFFIXES:
                    selected.append(candidate)
            return selected[:max_files]

        collected: list[Path] = []
        for path in sorted(root.rglob("*")):
            if len(collected) >= max_files:
                break
            if not path.is_file() or path.suffix.lower() not in _INDEXABLE_SUFFIXES:
                continue
            rel = path.relative_to(root)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            collected.append(path)
        return collected


__all__ = ["RepositoryGraphIndexer"]
