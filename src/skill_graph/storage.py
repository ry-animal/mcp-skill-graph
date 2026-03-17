"""Filesystem storage layer for the Skill Graph Builder MCP Server."""

from __future__ import annotations

import os
from pathlib import Path

from skill_graph.models import (
    GraphNotFoundError,
    NodeExistsError,
    NodeNotFoundError,
    NodeSpec,
)
from skill_graph.parser import parse_node_file, write_node_file

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_SKILL_ROOT = {"skill", "index"}
_SKILL_FILENAME = "SKILL.md"


# ---------------------------------------------------------------------------
# GraphStorage
# ---------------------------------------------------------------------------


class GraphStorage:
    def __init__(self, base_path: Path) -> None:
        self.base_path = base_path
        self.base_path.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Graph-level helpers
    # ------------------------------------------------------------------

    def list_graphs(self) -> list[str]:
        """Return names of all subdirectories that contain a SKILL.md file."""
        return [
            entry.name
            for entry in sorted(self.base_path.iterdir())
            if entry.is_dir() and (entry / _SKILL_FILENAME).exists()
        ]

    def graph_exists(self, name: str) -> bool:
        """Return True if base_path / name / SKILL.md exists."""
        return (self.base_path / name / _SKILL_FILENAME).exists()

    # ------------------------------------------------------------------
    # Node path helpers
    # ------------------------------------------------------------------

    def get_node_path(self, graph_name: str, node_name: str) -> Path:
        """Return the filesystem path for *node_name* inside *graph_name*.

        Does NOT check whether the file exists — caller's responsibility.
        """
        if node_name in _SKILL_ROOT:
            return self.base_path / graph_name / _SKILL_FILENAME
        return self.base_path / graph_name / "nodes" / f"{node_name}.md"

    # ------------------------------------------------------------------
    # Node CRUD
    # ------------------------------------------------------------------

    def list_nodes(self, graph_name: str) -> list[Path]:
        """Return all .md files under base_path / graph_name recursively.

        Raises GraphNotFoundError if the graph does not exist.
        """
        if not self.graph_exists(graph_name):
            raise GraphNotFoundError(f"Graph '{graph_name}' not found.")
        graph_dir = self.base_path / graph_name
        return sorted(graph_dir.rglob("*.md"))

    def read_node(self, graph_name: str, node_name: str) -> NodeSpec:
        """Parse and return the NodeSpec for *node_name* in *graph_name*.

        Raises NodeNotFoundError if the file does not exist.
        """
        path = self.get_node_path(graph_name, node_name)
        if not path.exists():
            raise NodeNotFoundError(
                f"Node '{node_name}' not found in graph '{graph_name}'."
            )
        return parse_node_file(path)

    def write_node(self, graph_name: str, node: NodeSpec) -> None:
        """Write *node* to disk, creating intermediate directories as needed."""
        node_name = node.frontmatter.name
        if node_name in _SKILL_ROOT:
            path = self.base_path / graph_name / _SKILL_FILENAME
        else:
            path = self.base_path / graph_name / "nodes" / f"{node_name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_node_file(path, node)

    def delete_node(self, graph_name: str, node_name: str) -> None:
        """Delete the file for *node_name* from *graph_name*.

        Raises NodeNotFoundError if the file does not exist.
        """
        path = self.get_node_path(graph_name, node_name)
        if not path.exists():
            raise NodeNotFoundError(
                f"Node '{node_name}' not found in graph '{graph_name}'."
            )
        path.unlink()

    # ------------------------------------------------------------------
    # Scaffolding
    # ------------------------------------------------------------------

    def scaffold_graph(self, graph_name: str) -> list[str]:
        """Create the directory skeleton and stub SKILL.md for a new graph.

        Raises NodeExistsError if the graph already exists.
        Returns a list of created path strings.
        """
        if self.graph_exists(graph_name):
            raise NodeExistsError(f"Graph '{graph_name}' already exists.")

        graph_dir = self.base_path / graph_name
        nodes_dir = graph_dir / "nodes"
        references_dir = graph_dir / "references"

        nodes_dir.mkdir(parents=True, exist_ok=True)
        references_dir.mkdir(parents=True, exist_ok=True)

        skill_md = graph_dir / _SKILL_FILENAME
        skill_content = (
            f"---\n"
            f"name: skill\n"
            f"description: Root entry point for the {graph_name} skill graph.\n"
            f"type: map-of-content\n"
            f"---\n"
            f"\n"
            f"# {graph_name}\n"
            f"\n"
            f"_Entry point. Add links to sub-domains here._\n"
        )
        skill_md.write_text(skill_content, encoding="utf-8")

        return [str(nodes_dir), str(references_dir), str(skill_md)]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def get_default_storage() -> GraphStorage:
    """Return a GraphStorage rooted at SKILL_GRAPHS_BASE_PATH (default: ./graphs)."""
    path = Path(os.getenv("SKILL_GRAPHS_BASE_PATH", "./graphs"))
    return GraphStorage(path)
