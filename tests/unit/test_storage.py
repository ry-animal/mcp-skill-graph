"""Unit tests for skill_graph.storage."""

import pytest
from pathlib import Path

from skill_graph.storage import GraphStorage
from skill_graph.models import (
    NodeSpec,
    NodeFrontmatter,
    NodeType,
    GraphNotFoundError,
    NodeNotFoundError,
    NodeExistsError,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_storage(tmp_path: Path) -> GraphStorage:
    return GraphStorage(tmp_path / "graphs")


def _make_node_spec(name: str, storage: GraphStorage, graph_name: str) -> NodeSpec:
    fm = NodeFrontmatter(
        name=name,
        description=f"Description for {name}.",
        type=NodeType.LEAF_SKILL,
    )
    path = storage.get_node_path(graph_name, name)
    return NodeSpec(frontmatter=fm, body=f"# {name}\n\nSome content.", file_path=path)


# ---------------------------------------------------------------------------
# 1. scaffold_graph creates expected structure
# ---------------------------------------------------------------------------


def test_scaffold_graph_creates_structure(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    graph_dir = storage.base_path / "my-skill"
    assert (graph_dir / "nodes").is_dir()
    assert (graph_dir / "references").is_dir()
    assert (graph_dir / "SKILL.md").is_file()


# ---------------------------------------------------------------------------
# 2. scaffold_graph raises NodeExistsError on second call
# ---------------------------------------------------------------------------


def test_scaffold_graph_raises_if_exists(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    with pytest.raises(NodeExistsError):
        storage.scaffold_graph("my-skill")


# ---------------------------------------------------------------------------
# 3. graph_exists returns True after scaffold
# ---------------------------------------------------------------------------


def test_graph_exists_true(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")
    assert storage.graph_exists("my-skill") is True


# ---------------------------------------------------------------------------
# 4. graph_exists returns False for non-existent graph
# ---------------------------------------------------------------------------


def test_graph_exists_false(tmp_path):
    storage = _make_storage(tmp_path)
    assert storage.graph_exists("does-not-exist") is False


# ---------------------------------------------------------------------------
# 5. list_graphs returns all scaffolded graph names
# ---------------------------------------------------------------------------


def test_list_graphs(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("alpha")
    storage.scaffold_graph("beta")

    graphs = storage.list_graphs()
    assert "alpha" in graphs
    assert "beta" in graphs
    assert len(graphs) == 2


# ---------------------------------------------------------------------------
# 6. list_nodes returns SKILL.md plus any written nodes
# ---------------------------------------------------------------------------


def test_list_nodes(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    spec = _make_node_spec("deploy-aws", storage, "my-skill")
    storage.write_node("my-skill", spec)

    nodes = storage.list_nodes("my-skill")
    filenames = [p.name for p in nodes]

    assert "SKILL.md" in filenames
    assert "deploy-aws.md" in filenames


# ---------------------------------------------------------------------------
# 7. read_node on SKILL.md returns frontmatter with name == "skill"
# ---------------------------------------------------------------------------


def test_read_node_skill(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    node = storage.read_node("my-skill", "skill")
    assert node.frontmatter.name == "skill"


# ---------------------------------------------------------------------------
# 8. read_node raises NodeNotFoundError for non-existent node
# ---------------------------------------------------------------------------


def test_read_node_not_found_raises(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    with pytest.raises(NodeNotFoundError):
        storage.read_node("my-skill", "does-not-exist")


# ---------------------------------------------------------------------------
# 9. write_node then read_node returns identical fields
# ---------------------------------------------------------------------------


def test_write_and_read_node(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    spec = _make_node_spec("deploy-aws", storage, "my-skill")
    storage.write_node("my-skill", spec)

    retrieved = storage.read_node("my-skill", "deploy-aws")
    assert retrieved.frontmatter.name == "deploy-aws"
    assert retrieved.frontmatter.description == "Description for deploy-aws."
    assert retrieved.frontmatter.type == NodeType.LEAF_SKILL


# ---------------------------------------------------------------------------
# 10. delete_node removes the file; subsequent read raises NodeNotFoundError
# ---------------------------------------------------------------------------


def test_delete_node(tmp_path):
    storage = _make_storage(tmp_path)
    storage.scaffold_graph("my-skill")

    spec = _make_node_spec("deploy-aws", storage, "my-skill")
    storage.write_node("my-skill", spec)

    storage.delete_node("my-skill", "deploy-aws")

    with pytest.raises(NodeNotFoundError):
        storage.read_node("my-skill", "deploy-aws")


# ---------------------------------------------------------------------------
# 11. list_nodes raises GraphNotFoundError for missing graph
# ---------------------------------------------------------------------------


def test_list_nodes_raises_for_missing_graph(tmp_path):
    storage = _make_storage(tmp_path)

    with pytest.raises(GraphNotFoundError):
        storage.list_nodes("ghost-graph")
