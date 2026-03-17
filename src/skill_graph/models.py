"""Pydantic v2 models for the Skill Graph Builder MCP Server."""

from __future__ import annotations

import re
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, field_validator

# ---------------------------------------------------------------------------
# NodeType
# ---------------------------------------------------------------------------

_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class NodeType(str, Enum):
    MAP_OF_CONTENT = "map-of-content"
    LEAF_SKILL = "leaf-skill"
    SHARED_CONCEPT = "shared-concept"
    REFERENCE = "reference"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _validate_kebab(value: str, field_label: str = "name") -> str:
    """Raise ValueError if *value* is not kebab-case."""
    if not _KEBAB_RE.match(value):
        raise ValueError(
            f"{field_label} must be kebab-case (lowercase letters, numbers, hyphens only)"
        )
    return value


# ---------------------------------------------------------------------------
# NodeFrontmatter
# ---------------------------------------------------------------------------


class NodeFrontmatter(BaseModel):
    name: str
    description: str
    type: NodeType
    links: list[str] = []
    tags: list[str] = []

    @field_validator("name")
    @classmethod
    def name_must_be_kebab(cls, v: str) -> str:
        return _validate_kebab(v, "name")

    @field_validator("description")
    @classmethod
    def description_must_be_nonempty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("description must be non-empty")
        return v

    @field_validator("links", mode="before")
    @classmethod
    def links_must_be_kebab(cls, v: list) -> list:
        validated = []
        for item in v:
            _validate_kebab(str(item), f"link '{item}'")
            validated.append(item)
        return validated


# ---------------------------------------------------------------------------
# WikiLink
# ---------------------------------------------------------------------------


class WikiLink(BaseModel):
    target: str
    context: str | None = None

    @field_validator("target")
    @classmethod
    def target_must_be_kebab(cls, v: str) -> str:
        return _validate_kebab(v, "target")


# ---------------------------------------------------------------------------
# NodeSpec
# ---------------------------------------------------------------------------


class NodeSpec(BaseModel):
    frontmatter: NodeFrontmatter
    body: str
    file_path: Path

    @property
    def name(self) -> str:
        return self.frontmatter.name


# ---------------------------------------------------------------------------
# NodeContent
# ---------------------------------------------------------------------------


class NodeContent(BaseModel):
    name: str
    description: str
    type: NodeType
    links: list[str]
    tags: list[str]
    body: str | None = None


# ---------------------------------------------------------------------------
# ValidationError
# ---------------------------------------------------------------------------


class ValidationError(BaseModel):
    rule_id: int
    node_name: str
    message: str
    severity: Literal["error", "warning"]


# ---------------------------------------------------------------------------
# GraphStats
# ---------------------------------------------------------------------------


class GraphStats(BaseModel):
    graph_name: str
    node_count: int
    counts_by_type: dict[str, int]
    max_depth: int
    link_count: int
    orphan_count: int


# ---------------------------------------------------------------------------
# GraphSummary
# ---------------------------------------------------------------------------


class GraphSummary(BaseModel):
    name: str
    node_count: int
    is_loaded: bool
    base_path: str


# ---------------------------------------------------------------------------
# NodeResult
# ---------------------------------------------------------------------------


class NodeResult(BaseModel):
    graph_name: str
    node_name: str
    file_path: str
    warnings: list[ValidationError] = []


# ---------------------------------------------------------------------------
# DeleteResult
# ---------------------------------------------------------------------------


class DeleteResult(BaseModel):
    graph_name: str
    node_name: str
    affected_nodes: list[str]


# ---------------------------------------------------------------------------
# ScaffoldResult
# ---------------------------------------------------------------------------


class ScaffoldResult(BaseModel):
    graph_name: str
    created_paths: list[str]
    base_path: str


# ---------------------------------------------------------------------------
# GraphValidationReport
# ---------------------------------------------------------------------------


class GraphValidationReport(BaseModel):
    graph_name: str
    errors: list[ValidationError]
    warnings: list[ValidationError]
    passed_rules: list[int]
    failed_rules: list[int]

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


# ---------------------------------------------------------------------------
# SearchResult
# ---------------------------------------------------------------------------


class SearchResult(BaseModel):
    node_name: str
    node_type: NodeType
    description: str
    excerpt: str
    match_location: Literal["description", "body", "tags"]


# ---------------------------------------------------------------------------
# DomainDiscoveryResult
# ---------------------------------------------------------------------------


class DomainDiscoveryResult(BaseModel):
    graph_name: str
    domain: str
    node_inventory: list[dict]
    anti_pattern_warnings: list[str]


# ---------------------------------------------------------------------------
# TopologyDesign
# ---------------------------------------------------------------------------


class TopologyDesign(BaseModel):
    graph_name: str
    node_inventory: list[dict]
    mermaid_diagram: str
    validation_warnings: list[str]


# ---------------------------------------------------------------------------
# TraversalNarrative
# ---------------------------------------------------------------------------


class TraversalNarrative(BaseModel):
    graph_name: str
    scenario: str
    steps: list[str]
    path: list[str]


# ---------------------------------------------------------------------------
# DecomposeResult
# ---------------------------------------------------------------------------


class DecomposeResult(BaseModel):
    graph_name: str
    nodes: list["NodeSpec"]
    validation_report: "GraphValidationReport | None"
    dry_run: bool
    batch_errors: list[str] = []


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class GraphNotFoundError(Exception):
    pass


class NodeNotFoundError(Exception):
    pass


class NodeExistsError(Exception):
    pass
