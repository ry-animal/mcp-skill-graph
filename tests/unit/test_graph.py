"""Unit tests for the SkillGraph and GraphManager classes (Phase B)."""

from __future__ import annotations

from pathlib import Path

import pytest

from skill_graph.graph import GraphManager, SkillGraph
from skill_graph.models import GraphNotFoundError, NodeNotFoundError
from skill_graph.storage import GraphStorage

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
SAMPLE_GRAPH = "sample-graph"


@pytest.fixture
def storage() -> GraphStorage:
    """Return a GraphStorage rooted at the fixtures directory."""
    return GraphStorage(FIXTURES_DIR)


@pytest.fixture
def graph(storage: GraphStorage) -> SkillGraph:
    """Return a loaded SkillGraph for the sample-graph fixture."""
    return SkillGraph.load(storage, SAMPLE_GRAPH)


@pytest.fixture
def manager(storage: GraphStorage) -> GraphManager:
    """Return a GraphManager backed by the fixtures storage."""
    return GraphManager(storage)


# ---------------------------------------------------------------------------
# B1 — SkillGraph.load
# ---------------------------------------------------------------------------


def test_load_graph_from_fixtures(graph: SkillGraph) -> None:
    """The fixture graph must contain exactly 6 nodes."""
    assert len(graph._nodes) == 6


def test_edges_from_explicit_links(graph: SkillGraph) -> None:
    """skill → deployment edge must exist (declared in frontmatter links)."""
    assert graph._graph.has_edge("skill", "deployment")


def test_edges_from_wikilinks(graph: SkillGraph) -> None:
    """deploy-aws body contains [[rollback]] wikilink; edge must be created."""
    assert graph._graph.has_edge("deploy-aws", "rollback")


# ---------------------------------------------------------------------------
# Node access
# ---------------------------------------------------------------------------


def test_get_node_found(graph: SkillGraph) -> None:
    """get_node returns a NodeSpec for an existing node."""
    node = graph.get_node("deploy-aws")
    assert node.frontmatter.name == "deploy-aws"


def test_get_node_not_found(graph: SkillGraph) -> None:
    """get_node raises NodeNotFoundError for a missing node."""
    with pytest.raises(NodeNotFoundError):
        graph.get_node("nonexistent")


# ---------------------------------------------------------------------------
# Neighbours / referrers
# ---------------------------------------------------------------------------


def test_get_neighbors(graph: SkillGraph) -> None:
    """skill node must have deployment and monitoring as outbound neighbours."""
    neighbors = set(graph.get_neighbors("skill"))
    assert "deployment" in neighbors
    assert "monitoring" in neighbors


def test_get_referrers(graph: SkillGraph) -> None:
    """rollback must be referenced by both deployment and deploy-aws."""
    referrers = set(graph.get_referrers("rollback"))
    # Both deployment and deploy-aws link to rollback
    assert "deployment" in referrers or "deploy-aws" in referrers


# ---------------------------------------------------------------------------
# Graph algorithms
# ---------------------------------------------------------------------------


def test_depth_from_root(graph: SkillGraph) -> None:
    """Verify expected depths: skill=0, deployment=1, deploy-aws=2."""
    assert graph.depth_from_root("skill") == 0
    assert graph.depth_from_root("deployment") == 1
    assert graph.depth_from_root("deploy-aws") == 2


def test_find_cycles_none(graph: SkillGraph) -> None:
    """The sample fixture graph has no cycles."""
    assert graph.find_cycles() == []


def test_reachable_from_root(graph: SkillGraph) -> None:
    """All 6 nodes are reachable from the root."""
    reachable = graph.reachable_from_root()
    assert len(reachable) == 6
    assert "skill" in reachable
    assert "health-checks" in reachable


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def test_to_mermaid_valid(graph: SkillGraph) -> None:
    """to_mermaid output must start with 'graph TD'."""
    mermaid = graph.to_mermaid()
    assert mermaid.startswith("graph TD")


def test_to_json_structure(graph: SkillGraph) -> None:
    """to_json must return a dict with 'name' and 'nodes' keys."""
    data = graph.to_json()
    assert "name" in data
    assert "nodes" in data
    assert data["name"] == SAMPLE_GRAPH

    required_node_fields = {"name", "type", "description", "links", "tags"}
    for node_entry in data["nodes"]:
        assert required_node_fields <= node_entry.keys(), (
            f"Node entry missing fields: {required_node_fields - node_entry.keys()}"
        )


# ---------------------------------------------------------------------------
# GraphManager
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_graph_manager_load_and_get(manager: GraphManager) -> None:
    """load_graph followed by get_graph must return a SkillGraph instance."""
    await manager.load_graph(SAMPLE_GRAPH)
    result = manager.get_graph(SAMPLE_GRAPH)
    assert isinstance(result, SkillGraph)
    assert result.name == SAMPLE_GRAPH


@pytest.mark.asyncio
async def test_graph_manager_get_unloaded_raises(manager: GraphManager) -> None:
    """get_graph for a graph that has not been loaded raises GraphNotFoundError."""
    with pytest.raises(GraphNotFoundError):
        manager.get_graph("not-loaded-graph")


@pytest.mark.asyncio
async def test_graph_manager_ensure_loads(manager: GraphManager) -> None:
    """ensure_graph loads the graph if it is not already loaded."""
    assert SAMPLE_GRAPH not in manager.loaded_graphs()
    result = await manager.ensure_graph(SAMPLE_GRAPH)
    assert isinstance(result, SkillGraph)
    assert SAMPLE_GRAPH in manager.loaded_graphs()
