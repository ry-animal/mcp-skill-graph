"""Unit tests for skill_graph.parser."""

import pytest
from pathlib import Path

from skill_graph.parser import (
    parse_node_file,
    write_node_file,
    extract_wikilinks,
    get_wikilink_context,
)
from skill_graph.models import NodeSpec, NodeFrontmatter, NodeType

# ---------------------------------------------------------------------------
# Sample content helpers
# ---------------------------------------------------------------------------

_VALID_NODE_CONTENT = """\
---
name: deploy-aws
description: Step-by-step deployment to AWS ECS.
type: leaf-skill
links:
  - rollback
  - health-checks
tags:
  - aws
  - deployment
---

# AWS Deployment

Follow [[rollback]] if health checks fail.
"""


def _write_valid_file(tmp_path: Path) -> Path:
    p = tmp_path / "deploy-aws.md"
    p.write_text(_VALID_NODE_CONTENT, encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# 1. Parse a valid node file
# ---------------------------------------------------------------------------


def test_parse_valid_node_file(tmp_path):
    path = _write_valid_file(tmp_path)
    spec = parse_node_file(path)

    assert spec.frontmatter.name == "deploy-aws"
    assert spec.frontmatter.description == "Step-by-step deployment to AWS ECS."
    assert spec.frontmatter.type == NodeType.LEAF_SKILL
    assert "rollback" in spec.frontmatter.links
    assert "health-checks" in spec.frontmatter.links
    assert "aws" in spec.frontmatter.tags
    assert spec.file_path == path


# ---------------------------------------------------------------------------
# 2. Roundtrip: parse → write → parse produces identical fields
# ---------------------------------------------------------------------------


def test_roundtrip(tmp_path):
    original_path = _write_valid_file(tmp_path)
    spec1 = parse_node_file(original_path)

    out_path = tmp_path / "output" / "deploy-aws.md"
    write_node_file(out_path, spec1)
    spec2 = parse_node_file(out_path)

    assert spec2.frontmatter.name == spec1.frontmatter.name
    assert spec2.frontmatter.description == spec1.frontmatter.description
    assert spec2.frontmatter.type == spec1.frontmatter.type
    assert sorted(spec2.frontmatter.links) == sorted(spec1.frontmatter.links)
    assert sorted(spec2.frontmatter.tags) == sorted(spec1.frontmatter.tags)
    assert spec2.body.strip() == spec1.body.strip()


# ---------------------------------------------------------------------------
# 3. Missing required field raises ValueError
# ---------------------------------------------------------------------------


def test_parse_missing_required_field_raises(tmp_path):
    content = """\
---
name: no-description
type: leaf-skill
---

Body content.
"""
    p = tmp_path / "no-description.md"
    p.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match="description"):
        parse_node_file(p)


# ---------------------------------------------------------------------------
# 4. extract_wikilinks from prose
# ---------------------------------------------------------------------------


def test_extract_wikilinks_prose():
    body = "Follow [[rollback]] when checks fail."
    links = extract_wikilinks(body)

    assert len(links) == 1
    assert links[0].target == "rollback"


# ---------------------------------------------------------------------------
# 5. extract_wikilinks captures context sentence
# ---------------------------------------------------------------------------


def test_extract_wikilinks_context():
    body = "Follow [[rollback]] when checks fail."
    links = extract_wikilinks(body)

    assert links[0].context is not None
    assert "rollback" in links[0].context


# ---------------------------------------------------------------------------
# 6. extract_wikilinks skips fenced code blocks
# ---------------------------------------------------------------------------


def test_extract_wikilinks_skips_fenced_code():
    body = "Some prose.\n\n```\n[[not-a-link]]\n```\n\nMore prose."
    links = extract_wikilinks(body)
    targets = [lnk.target for lnk in links]
    assert "not-a-link" not in targets


# ---------------------------------------------------------------------------
# 7. extract_wikilinks skips inline code
# ---------------------------------------------------------------------------


def test_extract_wikilinks_skips_inline_code():
    body = "Use `[[not-a-link]]` as an example."
    links = extract_wikilinks(body)
    assert len(links) == 0


# ---------------------------------------------------------------------------
# 8. extract_wikilinks returns multiple links
# ---------------------------------------------------------------------------


def test_extract_wikilinks_multiple():
    body = (
        "First see [[rollback]].\n"
        "Then check [[health-checks]].\n"
        "Finally run [[deploy-aws]].\n"
    )
    links = extract_wikilinks(body)
    targets = {lnk.target for lnk in links}

    assert len(links) == 3
    assert targets == {"rollback", "health-checks", "deploy-aws"}


# ---------------------------------------------------------------------------
# 9. get_wikilink_context returns correct sentence
# ---------------------------------------------------------------------------


def test_get_wikilink_context_found():
    body = "First do setup. Follow [[rollback]] if checks fail. Then verify."
    ctx = get_wikilink_context(body, "rollback")

    assert ctx is not None
    assert "[[rollback]]" in ctx
    assert "checks fail" in ctx


# ---------------------------------------------------------------------------
# 10. get_wikilink_context returns None for absent target
# ---------------------------------------------------------------------------


def test_get_wikilink_context_not_found():
    body = "Follow [[rollback]] if checks fail."
    ctx = get_wikilink_context(body, "nonexistent")
    assert ctx is None
