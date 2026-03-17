"""In-memory graph engine for the Skill Graph Builder MCP Server."""

from __future__ import annotations

import asyncio

import networkx as nx

from skill_graph.models import (
    GraphNotFoundError,
    GraphStats,
    NodeNotFoundError,
    NodeSpec,
    NodeType,
)
from skill_graph.parser import extract_wikilinks
from skill_graph.storage import GraphStorage


# ---------------------------------------------------------------------------
# SkillGraph
# ---------------------------------------------------------------------------


class SkillGraph:
    def __init__(self, name: str) -> None:
        self.name = name
        self._graph: nx.DiGraph = nx.DiGraph()
        self._nodes: dict[str, NodeSpec] = {}  # name -> NodeSpec

    # ------------------------------------------------------------------
    # Class methods
    # ------------------------------------------------------------------

    @classmethod
    def load(cls, storage: GraphStorage, graph_name: str) -> "SkillGraph":
        """Load a SkillGraph from storage, building the in-memory graph."""
        instance = cls(graph_name)

        paths = storage.list_nodes(graph_name)

        for path in paths:
            # Derive node_name from filename: SKILL.md -> "skill", foo.md -> "foo"
            stem = path.stem
            if stem == "SKILL":
                node_name = "skill"
            else:
                node_name = stem.lower()

            node_spec = storage.read_node(graph_name, node_name)
            instance._nodes[node_spec.frontmatter.name] = node_spec
            instance._graph.add_node(
                node_spec.frontmatter.name,
                spec=node_spec,
            )

        # Build edges after all nodes are added
        for node_name, node_spec in instance._nodes.items():
            # Source 1: explicit frontmatter links
            explicit_targets = set(node_spec.frontmatter.links)

            # Source 2: wikilinks from body
            wikilink_targets = {
                wl.target for wl in extract_wikilinks(node_spec.body)
            }

            all_targets = explicit_targets | wikilink_targets

            for target in all_targets:
                if target in instance._nodes:
                    instance._graph.add_edge(node_name, target)
                # else: dead link — silently skip

        return instance

    # ------------------------------------------------------------------
    # Node access
    # ------------------------------------------------------------------

    def get_node(self, name: str) -> NodeSpec:
        """Return the NodeSpec for *name*, raising NodeNotFoundError if absent."""
        if name not in self._nodes:
            raise NodeNotFoundError(f"Node '{name}' not found in graph '{self.name}'.")
        return self._nodes[name]

    def get_neighbors(self, name: str) -> list[str]:
        """Return list of successor node names (outbound edges)."""
        return list(self._graph.successors(name))

    def get_referrers(self, name: str) -> list[str]:
        """Return list of predecessor node names (inbound edges)."""
        return list(self._graph.predecessors(name))

    # ------------------------------------------------------------------
    # Graph algorithms
    # ------------------------------------------------------------------

    def shortest_path(self, source: str, target: str) -> list[str]:
        """Return shortest directed path from *source* to *target*.

        Returns an empty list if no path exists.
        """
        try:
            return nx.shortest_path(self._graph, source, target)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []

    def _find_root(self) -> str | None:
        """Return the root node name ('skill' or 'index'), or None if absent."""
        for candidate in ("skill", "index"):
            if candidate in self._nodes:
                return candidate
        return None

    def depth_from_root(self, node_name: str) -> int:
        """Return shortest path length from root to *node_name*.

        Returns 0 for root, -1 if unreachable or root not found.
        """
        root = self._find_root()
        if root is None:
            return -1
        if node_name == root:
            return 0
        try:
            return nx.shortest_path_length(self._graph, root, node_name)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return -1

    def find_cycles(self) -> list[list[str]]:
        """Return a list of all simple cycles in the graph."""
        return list(nx.simple_cycles(self._graph))

    def reachable_from_root(self) -> set[str]:
        """Return the set of all nodes reachable from root (including root itself).

        Returns an empty set if root not found.
        """
        root = self._find_root()
        if root is None:
            return set()
        reachable = nx.descendants(self._graph, root)
        reachable.add(root)
        return reachable

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def to_mermaid(self) -> str:
        """Produce a valid Mermaid graph TD diagram."""
        lines = ["graph TD"]

        # Node declarations
        for node_name, node_spec in self._nodes.items():
            node_type = node_spec.frontmatter.type.value
            lines.append(f'    {node_name}["{node_name}\\n({node_type})"]')

        # Edges
        for source, target in self._graph.edges():
            lines.append(f"    {source} --> {target}")

        return "\n".join(lines)

    def to_json(self) -> dict:
        """Return a JSON-serializable dict representation of the graph."""
        return {
            "name": self.name,
            "nodes": [
                {
                    "name": node.frontmatter.name,
                    "type": node.frontmatter.type.value,
                    "description": node.frontmatter.description,
                    "links": list(self._graph.successors(node.frontmatter.name)),
                    "tags": node.frontmatter.tags,
                }
                for node in self._nodes.values()
            ],
        }

    def stats(self) -> GraphStats:
        """Compute and return GraphStats for this graph."""
        node_count = len(self._nodes)

        # counts_by_type
        counts_by_type: dict[str, int] = {t.value: 0 for t in NodeType}
        for node_spec in self._nodes.values():
            counts_by_type[node_spec.frontmatter.type.value] += 1

        # max_depth: max of depth_from_root for reachable nodes
        depths = [
            self.depth_from_root(n)
            for n in self._nodes
        ]
        reachable_depths = [d for d in depths if d >= 0]
        max_depth = max(reachable_depths) if reachable_depths else 0

        # orphan_count: nodes not reachable from root
        orphan_count = node_count - len(self.reachable_from_root())

        # link_count: total edges
        link_count = self._graph.number_of_edges()

        return GraphStats(
            graph_name=self.name,
            node_count=node_count,
            counts_by_type=counts_by_type,
            max_depth=max_depth,
            link_count=link_count,
            orphan_count=orphan_count,
        )


# ---------------------------------------------------------------------------
# GraphManager
# ---------------------------------------------------------------------------


class GraphManager:
    def __init__(self, storage: GraphStorage) -> None:
        self._storage = storage
        self._graphs: dict[str, SkillGraph] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def load_graph(self, name: str) -> SkillGraph:
        """Load (or reload) a graph by name, storing it in the cache."""
        if name not in self._locks:
            self._locks[name] = asyncio.Lock()
        async with self._locks[name]:
            graph = SkillGraph.load(self._storage, name)
            self._graphs[name] = graph
            return graph

    def get_graph(self, name: str) -> SkillGraph:
        """Return a loaded graph by name.

        Raises GraphNotFoundError if the graph is not loaded.
        """
        if name not in self._graphs:
            raise GraphNotFoundError(f"Graph '{name}' is not loaded")
        return self._graphs[name]

    async def ensure_graph(self, name: str) -> SkillGraph:
        """Return the graph if already loaded, otherwise load it."""
        if name in self._graphs:
            return self._graphs[name]
        return await self.load_graph(name)

    def unload_graph(self, name: str) -> None:
        """Remove a graph from the cache if present."""
        self._graphs.pop(name, None)

    def loaded_graphs(self) -> list[str]:
        """Return the list of currently loaded graph names."""
        return list(self._graphs.keys())

    async def invalidate_graph(self, name: str) -> None:
        """Reload a graph, replacing any existing cached entry."""
        await self.load_graph(name)
