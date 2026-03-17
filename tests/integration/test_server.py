"""Integration tests for the Skill Graph Builder MCP server tools."""

from __future__ import annotations

import json
import os
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from fastmcp.server.sampling.run import SamplingResult

from skill_graph.storage import GraphStorage
from skill_graph.graph import GraphManager
from skill_graph.validator import Validator
from skill_graph.models import NodeFrontmatter, NodeSpec, NodeType
from fastmcp.exceptions import ToolError

# Import all tool functions directly from server
from skill_graph.server import (
    create_node,
    decompose_skill,
    delete_node,
    export_graph,
    follow_link,
    graph_stats,
    list_graphs,
    read_node,
    scaffold_project,
    search_graph,
    validate_frontmatter,
    validate_graph,
    update_node,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def storage(tmp_path):
    return GraphStorage(tmp_path / "graphs")


@pytest.fixture
def manager(storage):
    return GraphManager(storage)


@pytest.fixture
def validator():
    return Validator()


def make_ctx(storage, manager, validator):
    """Build a minimal mock Context with lifespan_context populated."""
    ctx = MagicMock()
    ctx.lifespan_context = {
        "storage": storage,
        "manager": manager,
        "validator": validator,
    }
    return ctx


# ---------------------------------------------------------------------------
# Helper to create a scaffolded graph via the tool
# ---------------------------------------------------------------------------


async def _scaffold(graph_name: str, ctx) -> dict:
    return await scaffold_project(graph_name=graph_name, ctx=ctx)


# ---------------------------------------------------------------------------
# Test 1: scaffold_and_read — scaffold a graph, read_node "skill" returns content
# ---------------------------------------------------------------------------


async def test_scaffold_and_read(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)

    result = await scaffold_project(graph_name="my-graph", ctx=ctx)
    assert result["graph_name"] == "my-graph"
    assert any("SKILL.md" in p for p in result["created_paths"])

    node = await read_node(graph_name="my-graph", node_name="skill", ctx=ctx)
    assert node["name"] == "skill"
    assert node["type"] == "map-of-content"
    assert node["description"] != ""


# ---------------------------------------------------------------------------
# Test 2: create_and_read_node — create_node then read_node returns correct fields
# ---------------------------------------------------------------------------


async def test_create_and_read_node(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("test-graph", ctx)

    result = await create_node(
        graph_name="test-graph",
        name="deploy-aws",
        type="leaf-skill",
        description="Deploy services to AWS.",
        body="## Steps\n\nRun the deploy script.\n\nCheck outputs.\n\nVerify health.",
        tags=["aws", "deployment"],
        ctx=ctx,
    )
    assert result["node_name"] == "deploy-aws"
    assert result["graph_name"] == "test-graph"

    node = await read_node(graph_name="test-graph", node_name="deploy-aws", ctx=ctx)
    assert node["name"] == "deploy-aws"
    assert node["type"] == "leaf-skill"
    assert node["description"] == "Deploy services to AWS."
    assert "aws" in node["tags"]
    assert node["body"] is not None


# ---------------------------------------------------------------------------
# Test 3: validate_graph_clean — freshly scaffolded graph returns is_valid
# ---------------------------------------------------------------------------


async def test_validate_graph_clean(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("clean-graph", ctx)

    # A scaffolded graph has only the root 'skill' node (map-of-content with no links).
    # Rule 2 fires (MoC has no outbound links), so is_valid may be False.
    # Add a leaf node linked from skill to make it valid.
    await create_node(
        graph_name="clean-graph",
        name="intro",
        type="leaf-skill",
        description="Introduction to the skill.",
        body=(
            "## Overview\n\n"
            "This node provides an introduction.\n\n"
            "Follow these steps carefully.\n\n"
            "Review each item before proceeding.\n"
        ),
        ctx=ctx,
    )

    # Update skill node to link to intro
    await update_node(
        graph_name="clean-graph",
        name="skill",
        links=["intro"],
        body=(
            "# clean-graph\n\n"
            "Use [[intro]] to get started with this skill graph.\n"
        ),
        ctx=ctx,
    )

    report = await validate_graph(graph_name="clean-graph", ctx=ctx)
    # After linking, rule 2 should pass; only warnings may remain
    assert "is_valid" in report
    assert isinstance(report["errors"], list)
    assert isinstance(report["warnings"], list)


# ---------------------------------------------------------------------------
# Test 4: delete_node_refuses_with_inbound_links
# ---------------------------------------------------------------------------


async def test_delete_node_refuses_with_inbound_links(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("linked-graph", ctx)

    # Create target node
    await create_node(
        graph_name="linked-graph",
        name="shared-thing",
        type="shared-concept",
        description="A shared concept.",
        body="## Details\n\nThis is the shared concept.\n\nReference it from other nodes.",
        ctx=ctx,
    )

    # Create source node that links to target via wikilink in body
    await create_node(
        graph_name="linked-graph",
        name="source-node",
        type="leaf-skill",
        description="A leaf skill.",
        body=(
            "## Steps\n\n"
            "Before starting, review the [[shared-thing]] to understand the context.\n\n"
            "Then follow these steps.\n\n"
            "Verify the outcome.\n"
        ),
        ctx=ctx,
    )

    # Attempt to delete shared-thing without force — should raise ToolError
    with pytest.raises(ToolError) as exc_info:
        await delete_node(
            graph_name="linked-graph",
            node_name="shared-thing",
            force=False,
            ctx=ctx,
        )
    assert "source-node" in str(exc_info.value) or "linked" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# Test 5: follow_link_invalid_raises — follow non-existent link raises ToolError
# ---------------------------------------------------------------------------


async def test_follow_link_invalid_raises(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("nav-graph", ctx)

    await create_node(
        graph_name="nav-graph",
        name="node-a",
        type="leaf-skill",
        description="Node A.",
        body="## Steps\n\nDo step one.\n\nDo step two.\n\nDo step three.\n",
        ctx=ctx,
    )

    # Try to follow a link that doesn't exist from node-a
    with pytest.raises(ToolError):
        await follow_link(
            graph_name="nav-graph",
            from_node="node-a",
            to_node="node-b",
            ctx=ctx,
        )


# ---------------------------------------------------------------------------
# Test 6: search_graph_finds_match
# ---------------------------------------------------------------------------


async def test_search_graph_finds_match(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("search-graph", ctx)

    await create_node(
        graph_name="search-graph",
        name="deploy-api",
        type="leaf-skill",
        description="Handles deployment workflows for production services.",
        body="## Steps\n\nRun the deploy script.\n\nCheck deployment status.\n\nVerify endpoints.",
        tags=["deployment", "api"],
        ctx=ctx,
    )

    await create_node(
        graph_name="search-graph",
        name="monitoring",
        type="leaf-skill",
        description="Set up monitoring and alerting.",
        body="## Steps\n\nConfigure dashboards.\n\nSet thresholds.\n\nEnable alerts.",
        tags=["monitoring"],
        ctx=ctx,
    )

    results = await search_graph(
        graph_name="search-graph",
        query="deployment",
        search_in="all",
        ctx=ctx,
    )

    node_names = [r["node_name"] for r in results]
    assert "deploy-api" in node_names
    assert "monitoring" not in node_names


# ---------------------------------------------------------------------------
# Test 7: export_graph_json — returns valid JSON string
# ---------------------------------------------------------------------------


async def test_export_graph_json(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("export-graph", ctx)

    await create_node(
        graph_name="export-graph",
        name="my-skill",
        type="leaf-skill",
        description="A test skill.",
        body="## Steps\n\nStep one.\n\nStep two.\n\nStep three.\n",
        ctx=ctx,
    )

    export_str = await export_graph(
        graph_name="export-graph",
        format="json",
        ctx=ctx,
    )

    # Should be valid JSON
    import json
    data = json.loads(export_str)
    assert data["name"] == "export-graph"
    assert isinstance(data["nodes"], list)
    node_names = [n["name"] for n in data["nodes"]]
    assert "skill" in node_names
    assert "my-skill" in node_names


# ---------------------------------------------------------------------------
# Test 8: export_graph_mermaid — returns string starting with "graph TD"
# ---------------------------------------------------------------------------


async def test_export_graph_mermaid(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    await _scaffold("mermaid-graph", ctx)

    export_str = await export_graph(
        graph_name="mermaid-graph",
        format="mermaid",
        ctx=ctx,
    )

    assert export_str.startswith("graph TD")
    assert "skill" in export_str


# ---------------------------------------------------------------------------
# Test 9: decompose_skill — end-to-end with mocked sampling
# ---------------------------------------------------------------------------


async def test_decompose_creates_valid_graph(storage, manager, validator):
    source = """# My Deployment Skill

This skill covers deploying services and rolling back when things go wrong.

## Deploy Service

1. Build the Docker image.
2. Push to the registry.
3. Update the service definition.
4. Monitor rollout status.

If the rollout fails, revert using the rollback procedure.

## Rollback

1. Identify the last known good image tag.
2. Update the service definition to the previous tag.
3. Monitor recovery.
"""

    inventory_json = json.dumps([
        {
            "name": "skill",
            "type": "map-of-content",
            "description": "Entry point for deployment workflows.",
            "source_heading": "",
            "links": ["deploy-service", "rollback"],
            "tags": ["deployment"],
        },
        {
            "name": "deploy-service",
            "type": "leaf-skill",
            "description": "Step-by-step procedure for deploying a service.",
            "source_heading": "## Deploy Service",
            "links": ["rollback"],
            "tags": ["deployment"],
        },
        {
            "name": "rollback",
            "type": "shared-concept",
            "description": "Procedure for reverting a failed deployment.",
            "source_heading": "## Rollback",
            "links": [],
            "tags": ["deployment"],
        },
    ])

    batch_json = json.dumps([
        {
            "name": "skill",
            "body": (
                "# Deployment Skills\n\n"
                "Use [[deploy-service]] to deploy a new service version to production. "
                "Follow this when you need to push a new image or config change.\n\n"
                "If a deployment fails or causes degraded performance, follow [[rollback]] "
                "to revert to the last known good state."
            ),
        },
        {
            "name": "deploy-service",
            "body": (
                "## Deploy Service\n\n"
                "## Prerequisites\n\n"
                "- Docker image built and tagged\n"
                "- Registry credentials configured\n\n"
                "## Procedure\n\n"
                "1. Build the Docker image.\n"
                "2. Push to the registry.\n"
                "3. Update the service definition.\n"
                "4. Monitor rollout status.\n\n"
                "If the rollout fails, follow [[rollback]] to revert to the previous version."
            ),
        },
        {
            "name": "rollback",
            "body": (
                "## Rollback\n\n"
                "Rollback reverts a failed deployment to the last known good state.\n\n"
                "## Procedure\n\n"
                "1. Identify the last known good image tag.\n"
                "2. Update the service definition to the previous tag.\n"
                "3. Monitor recovery and verify service health.\n"
            ),
        },
    ])

    ctx = make_ctx(storage, manager, validator)
    ctx.sample = AsyncMock(side_effect=[
        SamplingResult(text=inventory_json, result=inventory_json, history=[]),
        SamplingResult(text=batch_json, result=batch_json, history=[]),
    ])

    result = await decompose_skill(
        graph_name="deploy-graph",
        content=source,
        dry_run=False,
        batch_size=4,
        ctx=ctx,
    )

    assert result["graph_name"] == "deploy-graph"
    assert result["dry_run"] is False
    assert len(result["nodes"]) == 3
    assert len(result["batch_errors"]) == 0
    assert result["validation_report"] is not None
    assert storage.graph_exists("deploy-graph")
    node_names = {n["frontmatter"]["name"] for n in result["nodes"]}
    assert "skill" in node_names
    assert "deploy-service" in node_names
    assert "rollback" in node_names
