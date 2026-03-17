"""Unit tests for skill_graph.models."""

import pytest
from pathlib import Path
from pydantic import ValidationError as PydanticValidationError

from skill_graph.models import (
    NodeType,
    NodeFrontmatter,
    WikiLink,
    NodeSpec,
    ValidationError as SGValidationError,
    GraphStats,
    GraphSummary,
    NodeResult,
    DeleteResult,
    ScaffoldResult,
    GraphValidationReport,
    SearchResult,
    DomainDiscoveryResult,
    TopologyDesign,
    TraversalNarrative,
    GraphNotFoundError,
    NodeNotFoundError,
    NodeExistsError,
)


def _make_frontmatter(**overrides) -> dict:
    base = {
        "name": "deploy-aws",
        "description": "Step-by-step deployment to AWS ECS.",
        "type": NodeType.LEAF_SKILL,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 1. NodeType values
# ---------------------------------------------------------------------------


def test_node_type_values():
    assert NodeType.MAP_OF_CONTENT.value == "map-of-content"
    assert NodeType.LEAF_SKILL.value == "leaf-skill"
    assert NodeType.SHARED_CONCEPT.value == "shared-concept"
    assert NodeType.REFERENCE.value == "reference"


# ---------------------------------------------------------------------------
# 2. NodeFrontmatter valid
# ---------------------------------------------------------------------------


def test_node_frontmatter_valid():
    fm = NodeFrontmatter(**_make_frontmatter())
    assert fm.name == "deploy-aws"
    assert fm.description == "Step-by-step deployment to AWS ECS."
    assert fm.type == NodeType.LEAF_SKILL


# ---------------------------------------------------------------------------
# 3. Reject CamelCase name
# ---------------------------------------------------------------------------


def test_node_frontmatter_rejects_camel_case():
    with pytest.raises(PydanticValidationError):
        NodeFrontmatter(**_make_frontmatter(name="CamelCase"))


# ---------------------------------------------------------------------------
# 4. Reject snake_case name
# ---------------------------------------------------------------------------


def test_node_frontmatter_rejects_snake_case():
    with pytest.raises(PydanticValidationError):
        NodeFrontmatter(**_make_frontmatter(name="snake_case"))


# ---------------------------------------------------------------------------
# 5. Reject empty description
# ---------------------------------------------------------------------------


def test_node_frontmatter_rejects_empty_description():
    with pytest.raises(PydanticValidationError):
        NodeFrontmatter(**_make_frontmatter(description=""))


# ---------------------------------------------------------------------------
# 6. Links must be kebab-case — uppercase raises
# ---------------------------------------------------------------------------


def test_node_frontmatter_links_kebab_validated():
    with pytest.raises(PydanticValidationError):
        NodeFrontmatter(**_make_frontmatter(links=["ValidButUppercase"]))


# ---------------------------------------------------------------------------
# 7. NodeSpec.name delegates to frontmatter.name
# ---------------------------------------------------------------------------


def test_node_spec_name_property():
    fm = NodeFrontmatter(**_make_frontmatter())
    spec = NodeSpec(frontmatter=fm, body="# Body", file_path=Path("/tmp/deploy-aws.md"))
    assert spec.name == "deploy-aws"


# ---------------------------------------------------------------------------
# 8. GraphValidationReport.is_valid True when no errors
# ---------------------------------------------------------------------------


def test_graph_validation_report_is_valid_true():
    report = GraphValidationReport(
        graph_name="my-graph",
        errors=[],
        warnings=[],
        passed_rules=[1, 2],
        failed_rules=[],
    )
    assert report.is_valid is True


# ---------------------------------------------------------------------------
# 9. GraphValidationReport.is_valid False when errors present
# ---------------------------------------------------------------------------


def test_graph_validation_report_is_valid_false():
    err = SGValidationError(
        rule_id=1,
        node_name="deploy-aws",
        message="Orphaned node.",
        severity="error",
    )
    report = GraphValidationReport(
        graph_name="my-graph",
        errors=[err],
        warnings=[],
        passed_rules=[],
        failed_rules=[1],
    )
    assert report.is_valid is False


# ---------------------------------------------------------------------------
# 10. Smoke test for NodeResult, DeleteResult, ScaffoldResult
# ---------------------------------------------------------------------------


def test_all_result_models_instantiate():
    nr = NodeResult(graph_name="g", node_name="n", file_path="/tmp/n.md")
    assert nr.graph_name == "g"

    dr = DeleteResult(graph_name="g", node_name="n", affected_nodes=["a", "b"])
    assert dr.affected_nodes == ["a", "b"]

    sr = ScaffoldResult(graph_name="g", created_paths=["/tmp/nodes"], base_path="/tmp")
    assert sr.graph_name == "g"


# ---------------------------------------------------------------------------
# 11. Custom exceptions are Exception subclasses
# ---------------------------------------------------------------------------


def test_custom_exceptions_are_exceptions():
    assert issubclass(GraphNotFoundError, Exception)
    assert issubclass(NodeNotFoundError, Exception)
    assert issubclass(NodeExistsError, Exception)

    # They can be raised and caught
    with pytest.raises(GraphNotFoundError):
        raise GraphNotFoundError("not found")

    with pytest.raises(NodeNotFoundError):
        raise NodeNotFoundError("not found")

    with pytest.raises(NodeExistsError):
        raise NodeExistsError("already exists")


def test_decompose_result_valid():
    from skill_graph.models import DecomposeResult, GraphValidationReport
    report = GraphValidationReport(
        graph_name="g",
        errors=[],
        warnings=[],
        passed_rules=[1, 2, 3, 4, 5, 6, 7],
        failed_rules=[],
    )
    result = DecomposeResult(
        graph_name="test-graph",
        nodes=[],
        validation_report=report,
        dry_run=False,
        batch_errors=[],
    )
    assert result.graph_name == "test-graph"
    assert result.dry_run is False
    assert result.validation_report.is_valid


def test_decompose_result_dry_run():
    from skill_graph.models import DecomposeResult
    result = DecomposeResult(
        graph_name="test-graph",
        nodes=[],
        validation_report=None,
        dry_run=True,
        batch_errors=[],
    )
    assert result.validation_report is None
