"""Unit tests for Validator — Phase C validation engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from skill_graph.graph import SkillGraph
from skill_graph.models import NodeFrontmatter, NodeSpec, NodeType
from skill_graph.storage import GraphStorage
from skill_graph.validator import Validator

# ---------------------------------------------------------------------------
# Fixture path for the existing sample graph
# ---------------------------------------------------------------------------

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures"
SAMPLE_GRAPH_NAME = "sample-graph"


@pytest.fixture
def sample_graph() -> SkillGraph:
    storage = GraphStorage(FIXTURE_PATH)
    return SkillGraph.load(storage, SAMPLE_GRAPH_NAME)


@pytest.fixture
def validator() -> Validator:
    return Validator()


# ---------------------------------------------------------------------------
# Helper: build an in-memory graph from a list of node dicts
# ---------------------------------------------------------------------------


def _make_node_spec(node: dict, tmp_path: Path) -> NodeSpec:
    """Build a NodeSpec from a dict, writing a stub file under tmp_path."""
    name = node["name"]
    node_type = node["type"]
    description = node.get("description", f"Description for {name}")
    body = node.get("body", "")
    links = node.get("links", [])
    tags = node.get("tags", [])

    fm = NodeFrontmatter(
        name=name,
        description=description,
        type=node_type,
        links=links,
        tags=tags,
    )
    # Determine file path (mimic storage layout)
    if name == "skill":
        file_path = tmp_path / "SKILL.md"
    else:
        file_path = tmp_path / "nodes" / f"{name}.md"

    return NodeSpec(frontmatter=fm, body=body, file_path=file_path)


def make_graph(tmp_path: Path, nodes: list[dict]) -> SkillGraph:
    """Build an in-memory SkillGraph from a list of node dicts.

    Each dict may contain: name, type, description, body, links, tags.
    Writes node files to tmp_path so that GraphStorage can load them.
    """
    graph_dir = tmp_path / "test"
    (graph_dir / "nodes").mkdir(parents=True)

    for node in nodes:
        name = node["name"]
        node_type = node["type"]
        description = node.get("description", f"Description for {name}")
        body = node.get("body", "")
        links = node.get("links", [])
        tags = node.get("tags", [])

        # Build YAML frontmatter manually (avoid pydantic export quirks)
        links_yaml = "\n".join(f"  - {lnk}" for lnk in links)
        links_section = f"links:\n{links_yaml}" if links else "links: []"
        content = (
            f"---\n"
            f"name: {name}\n"
            f"description: {description}\n"
            f"type: {node_type}\n"
            f"{links_section}\n"
            f"---\n"
            f"\n"
            f"{body}\n"
        )

        if name == "skill":
            file_path = graph_dir / "SKILL.md"
        else:
            file_path = graph_dir / "nodes" / f"{name}.md"
        file_path.write_text(content, encoding="utf-8")

    storage = GraphStorage(tmp_path)
    return SkillGraph.load(storage, "test")


# ===========================================================================
# Rule 1 — No orphan nodes
# ===========================================================================


def test_rule1_pass(tmp_path: Path, validator: Validator) -> None:
    """All nodes reachable from root → zero Rule 1 errors."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "A leaf",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 1]
    assert errors == []


def test_rule1_fail(tmp_path: Path, validator: Validator) -> None:
    """Orphan node (no path from root) → exactly 1 Rule 1 error."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "A leaf",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
            {
                "name": "orphan-node",
                "type": "leaf-skill",
                "description": "Orphan with no inbound links",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 1]
    assert len(errors) == 1
    assert errors[0].node_name == "orphan-node"


# ===========================================================================
# Rule 2 — No dead-end MoCs
# ===========================================================================


def test_rule2_pass(tmp_path: Path, validator: Validator) -> None:
    """All MoCs have outbound links → zero Rule 2 errors."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "A leaf",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 2]
    assert errors == []


def test_rule2_fail(tmp_path: Path, validator: Validator) -> None:
    """MoC with no outbound links → exactly 1 Rule 2 error."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[sub-moc]] for tasks.",
                "links": ["sub-moc"],
            },
            {
                "name": "sub-moc",
                "type": "map-of-content",
                "description": "A sub-MoC with no links",
                "body": "This MoC has no outbound links.",
                "links": [],
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 2]
    assert len(errors) == 1
    assert errors[0].node_name == "sub-moc"


# ===========================================================================
# Rule 3 — Shared concepts are actually shared
# ===========================================================================


def test_rule3_pass(tmp_path: Path, validator: Validator) -> None:
    """Shared concept referenced by 2 nodes → zero Rule 3 warnings."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks and [[leaf-b]] for more.",
                "links": ["leaf-a", "leaf-b"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "Leaf A",
                "body": "## Procedure\nWhen service is down, consult [[shared-x]] for recovery steps.\n",
                "links": ["shared-x"],
            },
            {
                "name": "leaf-b",
                "type": "leaf-skill",
                "description": "Leaf B",
                "body": "## Procedure\nIf alert fires, see [[shared-x]] for the runbook.\n",
                "links": ["shared-x"],
            },
            {
                "name": "shared-x",
                "type": "shared-concept",
                "description": "A shared concept",
                "body": "Shared concept body.\n",
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 3]
    assert warnings == []


def test_rule3_fail(tmp_path: Path, validator: Validator) -> None:
    """Shared concept referenced by only 1 node → exactly 1 Rule 3 warning."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "Leaf A",
                "body": "## Procedure\nWhen service is down, consult [[lone-concept]] for help.\n",
                "links": ["lone-concept"],
            },
            {
                "name": "lone-concept",
                "type": "shared-concept",
                "description": "Only referenced by one node",
                "body": "Shared concept body.\n",
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 3]
    assert len(warnings) == 1
    assert warnings[0].node_name == "lone-concept"


# ===========================================================================
# Rule 4 — Wikilinks carry context
# ===========================================================================


def test_rule4_pass(tmp_path: Path, validator: Validator) -> None:
    """Wikilink with ≥5 word context → zero Rule 4 warnings."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "If health checks fail, follow [[rollback]] immediately.",
                "links": ["rollback"],
            },
            {
                "name": "rollback",
                "type": "leaf-skill",
                "description": "Rollback procedure",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 4]
    assert warnings == []


def test_rule4_fail_bare(tmp_path: Path, validator: Validator) -> None:
    """Bare bullet wikilink (no context) → exactly 1 Rule 4 warning."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "- [[rollback]]",
                "links": ["rollback"],
            },
            {
                "name": "rollback",
                "type": "leaf-skill",
                "description": "Rollback procedure",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 4]
    assert len(warnings) == 1
    assert "rollback" in warnings[0].message


# ===========================================================================
# Rule 5 — Leaf skills are self-contained
# ===========================================================================


def test_rule5_pass(tmp_path: Path, validator: Validator) -> None:
    """Leaf with ## Procedure section and prose lines → zero Rule 5 warnings."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[well-documented]] for tasks.",
                "links": ["well-documented"],
            },
            {
                "name": "well-documented",
                "type": "leaf-skill",
                "description": "A self-contained leaf",
                "body": (
                    "## Procedure\n"
                    "1. Open the dashboard.\n"
                    "2. Click Deploy.\n"
                    "3. Monitor the rollout progress.\n"
                    "4. Confirm healthy status.\n"
                    "5. Notify the team.\n"
                ),
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 5]
    assert warnings == []


def test_rule5_fail(tmp_path: Path, validator: Validator) -> None:
    """Leaf with only wikilinks and no section header → 1 Rule 5 warning."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[thin-leaf]] for tasks.",
                "links": ["thin-leaf"],
            },
            {
                "name": "thin-leaf",
                "type": "leaf-skill",
                "description": "A thin leaf with only wikilinks",
                # Two wikilink-only lines (no prose header, < 3 prose lines)
                "body": "- [[some-concept]]\n- [[other-concept]]\n",
                "links": [],
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 5]
    assert len(warnings) == 1
    assert warnings[0].node_name == "thin-leaf"


# ===========================================================================
# Rule 6 — Depth ≤ 4
# ===========================================================================


def test_rule6_pass(tmp_path: Path, validator: Validator) -> None:
    """All nodes within 4 hops → zero Rule 6 errors."""
    # depth: skill(0) → a(1) → b(2) → c(3) → d(4)
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[node-a]] for tasks.",
                "links": ["node-a"],
            },
            {
                "name": "node-a",
                "type": "map-of-content",
                "description": "Level 1",
                "body": "Navigate to [[node-b]] for tasks.",
                "links": ["node-b"],
            },
            {
                "name": "node-b",
                "type": "map-of-content",
                "description": "Level 2",
                "body": "Navigate to [[node-c]] for tasks.",
                "links": ["node-c"],
            },
            {
                "name": "node-c",
                "type": "map-of-content",
                "description": "Level 3",
                "body": "Navigate to [[node-d]] for tasks.",
                "links": ["node-d"],
            },
            {
                "name": "node-d",
                "type": "leaf-skill",
                "description": "Level 4",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 6]
    assert errors == []


def test_rule6_fail(tmp_path: Path, validator: Validator) -> None:
    """Chain 5 hops deep → Rule 6 error for the deepest node."""
    # depth: skill(0) → a(1) → b(2) → c(3) → d(4) → e(5)
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[node-a]] for tasks.",
                "links": ["node-a"],
            },
            {
                "name": "node-a",
                "type": "map-of-content",
                "description": "Level 1",
                "body": "Navigate to [[node-b]] for tasks.",
                "links": ["node-b"],
            },
            {
                "name": "node-b",
                "type": "map-of-content",
                "description": "Level 2",
                "body": "Navigate to [[node-c]] for tasks.",
                "links": ["node-c"],
            },
            {
                "name": "node-c",
                "type": "map-of-content",
                "description": "Level 3",
                "body": "Navigate to [[node-d]] for tasks.",
                "links": ["node-d"],
            },
            {
                "name": "node-d",
                "type": "map-of-content",
                "description": "Level 4",
                "body": "Navigate to [[node-e]] for tasks.",
                "links": ["node-e"],
            },
            {
                "name": "node-e",
                "type": "leaf-skill",
                "description": "Level 5 — too deep",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    errors = [e for e in validator.validate(graph).errors if e.rule_id == 6]
    assert len(errors) == 1
    assert errors[0].node_name == "node-e"
    assert errors[0].message == '"node-e" is 5 hops from index — max depth is 4'


# ===========================================================================
# Rule 7 — Circular dependencies without escape
# ===========================================================================


def test_rule7_pass(tmp_path: Path, validator: Validator) -> None:
    """Cycle with conditional prose → zero Rule 7 warnings."""
    # a → b, b → a; a's link to b has "if" keyword
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[node-a]] for tasks.",
                "links": ["node-a"],
            },
            {
                "name": "node-a",
                "type": "leaf-skill",
                "description": "Node A",
                "body": "## Procedure\nIf X fails, follow [[node-b]] to recover.\n",
                "links": ["node-b"],
            },
            {
                "name": "node-b",
                "type": "leaf-skill",
                "description": "Node B",
                "body": "## Procedure\nSee [[node-a]] for the primary flow.\n",
                "links": ["node-a"],
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 7]
    assert warnings == []


def test_rule7_fail(tmp_path: Path, validator: Validator) -> None:
    """A→B→A with no conditional prose → 1 Rule 7 warning."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[node-a]] for tasks.",
                "links": ["node-a"],
            },
            {
                "name": "node-a",
                "type": "leaf-skill",
                "description": "Node A",
                "body": "## Procedure\nSee [[node-b]] for details.\n",
                "links": ["node-b"],
            },
            {
                "name": "node-b",
                "type": "leaf-skill",
                "description": "Node B",
                "body": "## Procedure\nSee [[node-a]] for details.\n",
                "links": ["node-a"],
            },
        ],
    )
    warnings = [w for w in validator.validate(graph).warnings if w.rule_id == 7]
    assert len(warnings) == 1
    assert "circular link" in warnings[0].message


# ===========================================================================
# Full validation tests
# ===========================================================================


def test_validate_returns_report(sample_graph: SkillGraph, validator: Validator) -> None:
    """validate() returns a GraphValidationReport with an is_valid property."""
    report = validator.validate(sample_graph)
    # Just verify the structure is present and is_valid is accessible
    assert hasattr(report, "is_valid")
    assert isinstance(report.errors, list)
    assert isinstance(report.warnings, list)
    assert isinstance(report.passed_rules, list)
    assert isinstance(report.failed_rules, list)


def test_validate_clean_graph_is_valid(
    sample_graph: SkillGraph, validator: Validator
) -> None:
    """The sample-graph fixture has no errors (is_valid == True)."""
    report = validator.validate(sample_graph)
    assert report.is_valid, (
        f"Expected sample-graph to be valid, but got errors: {report.errors}"
    )


# ===========================================================================
# validate_single tests
# ===========================================================================


def test_validate_single_returns_only_target_node(
    tmp_path: Path, validator: Validator
) -> None:
    """validate_single returns only errors for the requested node."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "Leaf A",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
            {
                "name": "orphan-node",
                "type": "leaf-skill",
                "description": "Orphan",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    # Only orphan-node should have rule-1 error
    errors = validator.validate_single(graph, "orphan-node", rules=[1])
    assert len(errors) == 1
    assert errors[0].rule_id == 1
    assert errors[0].node_name == "orphan-node"

    # leaf-a has no rule-1 error
    errors_for_leaf = validator.validate_single(graph, "leaf-a", rules=[1])
    assert errors_for_leaf == []


def test_validate_single_all_rules_when_none(
    tmp_path: Path, validator: Validator
) -> None:
    """validate_single with rules=None runs all rules for the given node."""
    graph = make_graph(
        tmp_path,
        [
            {
                "name": "skill",
                "type": "map-of-content",
                "description": "Root",
                "body": "Navigate to [[leaf-a]] for tasks.",
                "links": ["leaf-a"],
            },
            {
                "name": "leaf-a",
                "type": "leaf-skill",
                "description": "Leaf A",
                "body": "## Procedure\nStep 1.\nStep 2.\nStep 3.\n",
            },
        ],
    )
    # Should run all rules without error
    result = validator.validate_single(graph, "leaf-a", rules=None)
    assert isinstance(result, list)
