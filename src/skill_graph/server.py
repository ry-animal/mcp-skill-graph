"""FastMCP server for the Skill Graph Builder — Phase D + E."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ValidationError as PydanticValidationError

from skill_graph.graph import GraphManager, SkillGraph
from skill_graph.models import (
    DeleteResult,
    DecomposeResult,
    DomainDiscoveryResult,
    GraphNotFoundError,
    GraphSummary,
    GraphValidationReport,
    NodeContent,
    NodeExistsError,
    NodeFrontmatter,
    NodeNotFoundError,
    NodeResult,
    NodeSpec,
    NodeType,
    ScaffoldResult,
    SearchResult,
    TopologyDesign,
    TraversalNarrative,
    ValidationError,
)
from skill_graph.storage import GraphStorage, get_default_storage
from skill_graph.validator import Validator

# ---------------------------------------------------------------------------
# Methodology context for LLM sampling
# ---------------------------------------------------------------------------

METHODOLOGY_CONTEXT = """
You are a Skill Graph Architect. You decompose monolithic Markdown skill files into
graph-structured skill systems: networks of small, composable Markdown nodes connected
through wikilinks.

## Node Types

**map-of-content**: Entry/routing nodes. Short descriptions + wikilinks. The agent reads
these to decide where to go next. Never contain full procedural instructions. Max 80 lines.
Must link to ≥1 other node.

**leaf-skill**: Terminal nodes with full, standalone procedural instructions. An agent
reading only this node can execute the entire task. Must include at least one section with
≥3 lines of non-link prose.

**shared-concept**: Reusable knowledge referenced by multiple skills (e.g., rollback
procedures, auth patterns, error handling). Must be referenced by ≥2 nodes. If only one
node needs it, inline it instead.

**reference**: Static data loaded on demand (API schemas, config templates, checklists).
Never navigated *through* — always a terminal destination.

## Frontmatter Schema

Every node MUST start with YAML frontmatter:

```yaml
---
name: kebab-case-identifier   # lowercase letters, numbers, hyphens only
description: >                # When the agent should load this node (1-2 sentences)
  Concise trigger description
type: map-of-content          # One of: map-of-content, leaf-skill, shared-concept, reference
links:                        # Explicit link declarations (supplements wikilinks in body)
  - other-node-name
tags:                         # Optional labels for search/filtering
  - deployment
---
```

Rules:
- `name` must be kebab-case and unique across the graph
- `description` is what the agent reads BEFORE deciding whether to load this node
- `links` lists must only contain valid kebab-case names of other nodes in the graph

## Wikilink Rules

Wikilinks use `[[node-name]]` syntax. They MUST appear in prose context that explains
when/why to follow them. Bare wikilinks are invalid.

BAD (bare wikilink): `- [[rollback]]`
GOOD (wikilink in prose): `If health checks fail, immediately follow [[rollback]] to revert.`
GOOD (wikilink in prose): `Confirm flag state using [[feature-flags]] before enabling traffic.`

## Graph Structure Rules

- The root node must be named `skill` (type: map-of-content) — this is the entry point
- Every node must be reachable from the root `skill` node
- Depth from root ≤ 4 hops
- Circular links are allowed only if the prose contains a conditional escape ("if", "when",
  "unless", "only if")
""".strip()

# ---------------------------------------------------------------------------
# decompose_skill helpers
# ---------------------------------------------------------------------------


def _extract_json_array(text: str) -> list:
    """Extract and parse a JSON array from an LLM response string.

    Handles plain JSON, markdown code fences, and arrays embedded in prose.
    Raises ValueError with the raw text on failure.
    """
    # Strip code fences
    fenced = re.sub(r"```(?:json)?\s*", "", text).strip()

    # First pass: try direct parse (catches JSON objects wrapping arrays)
    try:
        parsed = json.loads(fenced)
        if not isinstance(parsed, list):
            raise ValueError(
                f"LLM response is not a JSON array. Raw response:\n{text}"
            )
        return parsed
    except json.JSONDecodeError:
        pass  # Fall through to embedded extraction

    # Second pass: find outermost [ ... ] for prose-embedded arrays
    start = fenced.find("[")
    end = fenced.rfind("]")
    if start == -1 or end == -1:
        raise ValueError(f"LLM response is not a JSON array. Raw response:\n{text}")

    candidate = fenced[start : end + 1]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"LLM response is not a JSON array. Raw response:\n{text}"
        ) from exc

    if not isinstance(parsed, list):
        raise ValueError(
            f"LLM response is not a JSON array. Raw response:\n{text}"
        )
    return parsed


def _batch_items(items: list, batch_size: int) -> list[list]:
    """Split *items* into consecutive batches of *batch_size*."""
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


_STAGE1_SYSTEM = METHODOLOGY_CONTEXT + """

## Your Task

Analyze the monolithic Markdown skill file provided. Return a JSON array where each item
represents one node in the decomposed skill graph. Include a root node named "skill" of
type "map-of-content" as the entry point.

Return ONLY a valid JSON array with no other text. Each item must have these fields:
- "name": kebab-case identifier (unique, will become the filename)
- "type": one of "map-of-content", "leaf-skill", "shared-concept", "reference"
- "description": 1-2 sentence description of when an agent should load this node
- "source_heading": the heading from the source file this node corresponds to (empty string for root)
- "links": list of other node names this node links to (kebab-case)
- "tags": list of tag strings (can be empty)

Example output:
[
  {"name": "skill", "type": "map-of-content", "description": "Entry point for deployment workflows.", "source_heading": "", "links": ["deploy-aws", "rollback"], "tags": ["deployment"]},
  {"name": "deploy-aws", "type": "leaf-skill", "description": "Step-by-step AWS ECS deployment procedure.", "source_heading": "## Deploy to AWS", "links": ["rollback"], "tags": ["aws"]}
]
"""

_STAGE2_SYSTEM = METHODOLOGY_CONTEXT + """

## Your Task

You are authoring node bodies for a skill graph being decomposed from a monolithic source file.

You will be given:
1. FULL INVENTORY: all node names and types in the graph (for wikilink awareness)
2. SOURCE CONTENT: the original monolithic Markdown file
3. BATCH: the specific nodes you must author in this call

For each node in the BATCH, write a complete Markdown body following these rules:
- Map-of-content nodes: short routing descriptions + wikilinks in prose (each link has 1-2 sentences explaining when/why to follow it). Keep under 80 lines.
- Leaf-skill nodes: full standalone procedural content. Include Prerequisites, Procedure, and at least one wikilink in context (e.g., "if this fails, follow [[rollback]]").
- Shared-concept nodes: organized by concept, not by caller. Include platform/variant sections as appropriate.
- Reference nodes: structured data or reference material only.

Wikilink rule: ALWAYS embed wikilinks in prose. Bad: `- [[rollback]]`. Good: `If deployment fails, follow [[rollback]] to revert.`

Return ONLY a valid JSON array. Each item must have:
- "name": the node name (exactly as given in the BATCH)
- "body": the complete Markdown body (no frontmatter — that is added separately)
"""


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(server: FastMCP):
    base_path = Path(os.getenv("SKILL_GRAPHS_BASE_PATH", "./graphs"))
    storage = GraphStorage(base_path)
    manager = GraphManager(storage)
    validator = Validator()
    yield {"manager": manager, "storage": storage, "validator": validator}


mcp = FastMCP("skill-graph-builder", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_ctx_objects(ctx: Context) -> tuple[GraphManager, GraphStorage, Validator]:
    lc = ctx.lifespan_context
    return lc["manager"], lc["storage"], lc["validator"]


async def _ensure_graph(manager: GraphManager, storage: GraphStorage, graph_name: str) -> SkillGraph:
    """Ensure graph exists on disk and is loaded; raise ToolError otherwise."""
    if not storage.graph_exists(graph_name):
        raise ToolError(
            f"Graph '{graph_name}' not found. Use scaffold_project to create it."
        )
    return await manager.ensure_graph(graph_name)


# ---------------------------------------------------------------------------
# D2: Traversal tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def list_graphs(ctx: Context) -> list[dict]:
    """List all skill graph projects managed by this server."""
    manager, storage, _ = _get_ctx_objects(ctx)
    result: list[dict] = []
    for name in storage.list_graphs():
        try:
            graph = await manager.ensure_graph(name)
            node_count = len(graph._nodes)
            is_loaded = True
        except Exception:
            node_count = 0
            is_loaded = False
        summary = GraphSummary(
            name=name,
            node_count=node_count,
            is_loaded=is_loaded,
            base_path=str(storage.base_path / name),
        )
        result.append(summary.model_dump())
    return result


@mcp.tool()
async def graph_stats(graph_name: str, ctx: Context) -> dict:
    """Get statistics for a skill graph."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc
    return graph.stats().model_dump()


@mcp.tool()
async def read_node(
    graph_name: str,
    node_name: str,
    include_body: bool = True,
    ctx: Context = None,
) -> dict:
    """Read a node from a skill graph. Set include_body=False to get description only."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    try:
        node_spec = graph.get_node(node_name)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    fm = node_spec.frontmatter
    content = NodeContent(
        name=fm.name,
        description=fm.description,
        type=fm.type,
        links=list(fm.links),
        tags=list(fm.tags),
        body=node_spec.body if include_body else None,
    )
    return content.model_dump()


@mcp.tool()
async def follow_link(
    graph_name: str,
    from_node: str,
    to_node: str,
    ctx: Context = None,
) -> dict:
    """Follow a wikilink from one node to another. Validates the link exists in the source node."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    # Validate from_node exists
    try:
        graph.get_node(from_node)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    # Validate the link exists
    neighbors = graph.get_neighbors(from_node)
    if to_node not in neighbors:
        raise ToolError(
            f"No link from '{from_node}' to '{to_node}' in graph '{graph_name}'. "
            f"Available links: {neighbors}"
        )

    # Return target node content
    try:
        target_spec = graph.get_node(to_node)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    fm = target_spec.frontmatter
    content = NodeContent(
        name=fm.name,
        description=fm.description,
        type=fm.type,
        links=list(fm.links),
        tags=list(fm.tags),
        body=target_spec.body,
    )
    return content.model_dump()


@mcp.tool()
async def search_graph(
    graph_name: str,
    query: str,
    search_in: Literal["descriptions", "body", "tags", "all"] = "all",
    node_type: str | None = None,
    ctx: Context = None,
) -> list[dict]:
    """Search nodes in a skill graph by query string."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    query_lower = query.lower()
    results: list[dict] = []

    for node_name, node_spec in graph._nodes.items():
        fm = node_spec.frontmatter

        # Filter by node_type if provided
        if node_type is not None and fm.type.value != node_type:
            continue

        matched = False
        excerpt = ""
        match_location: Literal["description", "body", "tags"] = "description"

        # Search descriptions
        if search_in in ("descriptions", "all"):
            if query_lower in fm.description.lower():
                matched = True
                excerpt = fm.description
                match_location = "description"

        # Search body
        if not matched and search_in in ("body", "all"):
            body = node_spec.body or ""
            if query_lower in body.lower():
                matched = True
                # Find the line containing the match for excerpt
                for line in body.splitlines():
                    if query_lower in line.lower():
                        excerpt = line.strip()
                        break
                match_location = "body"

        # Search tags
        if not matched and search_in in ("tags", "all"):
            for tag in fm.tags:
                if query_lower in tag.lower():
                    matched = True
                    excerpt = tag
                    match_location = "tags"
                    break

        if matched:
            sr = SearchResult(
                node_name=node_name,
                node_type=fm.type,
                description=fm.description,
                excerpt=excerpt,
                match_location=match_location,
            )
            results.append(sr.model_dump())

    return results


# ---------------------------------------------------------------------------
# D3: Authoring tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def create_node(
    graph_name: str,
    name: str,
    type: str,
    description: str,
    body: str,
    links: list[str] = [],
    tags: list[str] = [],
    ctx: Context = None,
) -> dict:
    """Create a new node in a skill graph."""
    manager, storage, validator = _get_ctx_objects(ctx)

    # Validate frontmatter
    try:
        fm = NodeFrontmatter(
            name=name,
            description=description,
            type=type,
            links=links,
            tags=tags,
        )
    except PydanticValidationError as exc:
        raise ToolError(f"Invalid node frontmatter: {exc}") from exc

    # Check node doesn't already exist
    node_path = storage.get_node_path(graph_name, name)
    if node_path.exists():
        raise ToolError(
            f"Node '{name}' already exists in graph '{graph_name}'. "
            "Use update_node to modify it."
        )

    # Ensure graph directory exists
    if not storage.graph_exists(graph_name):
        raise ToolError(
            f"Graph '{graph_name}' not found. Use scaffold_project to create it."
        )

    node_spec = NodeSpec(frontmatter=fm, body=body, file_path=node_path)
    storage.write_node(graph_name, node_spec)

    # Invalidate and reload graph cache
    await manager.invalidate_graph(graph_name)
    graph = manager.get_graph(graph_name)

    # Run single-node validation
    warnings = validator.validate_single(graph, name)

    node_result = NodeResult(
        graph_name=graph_name,
        node_name=name,
        file_path=str(node_path),
        warnings=warnings,
    )
    return node_result.model_dump()


@mcp.tool()
async def update_node(
    graph_name: str,
    name: str,
    description: str | None = None,
    body: str | None = None,
    links: list[str] | None = None,
    tags: list[str] | None = None,
    ctx: Context = None,
) -> dict:
    """Partially update an existing node. Only supplied fields are changed."""
    manager, storage, validator = _get_ctx_objects(ctx)

    # Read existing node
    try:
        existing = storage.read_node(graph_name, name)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc
    except GraphNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    fm = existing.frontmatter

    # Apply non-None fields
    new_description = description if description is not None else fm.description
    new_body = body if body is not None else existing.body
    new_links = links if links is not None else list(fm.links)
    new_tags = tags if tags is not None else list(fm.tags)

    try:
        new_fm = NodeFrontmatter(
            name=fm.name,
            description=new_description,
            type=fm.type,
            links=new_links,
            tags=new_tags,
        )
    except PydanticValidationError as exc:
        raise ToolError(f"Invalid frontmatter update: {exc}") from exc

    node_path = storage.get_node_path(graph_name, name)
    updated_spec = NodeSpec(frontmatter=new_fm, body=new_body, file_path=node_path)
    storage.write_node(graph_name, updated_spec)

    # Invalidate graph cache
    await manager.invalidate_graph(graph_name)
    graph = manager.get_graph(graph_name)

    warnings = validator.validate_single(graph, name)

    node_result = NodeResult(
        graph_name=graph_name,
        node_name=name,
        file_path=str(node_path),
        warnings=warnings,
    )
    return node_result.model_dump()


@mcp.tool()
async def delete_node(
    graph_name: str,
    node_name: str,
    force: bool = False,
    ctx: Context = None,
) -> dict:
    """Delete a node. By default refuses if other nodes link to it."""
    manager, storage, _ = _get_ctx_objects(ctx)

    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    # Validate the node exists in the graph
    try:
        graph.get_node(node_name)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    referrers = graph.get_referrers(node_name)
    if referrers and not force:
        raise ToolError(
            f"Cannot delete '{node_name}': it is linked to by {referrers}. "
            "Use force=True to delete anyway (those links will become dead links)."
        )

    try:
        storage.delete_node(graph_name, node_name)
    except NodeNotFoundError as exc:
        raise ToolError(str(exc)) from exc

    # Invalidate graph cache
    manager.unload_graph(graph_name)

    result = DeleteResult(
        graph_name=graph_name,
        node_name=node_name,
        affected_nodes=referrers,
    )
    return result.model_dump()


# ---------------------------------------------------------------------------
# D4: Validation tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def validate_frontmatter(
    graph_name: str,
    node_name: str,
    ctx: Context = None,
) -> dict:
    """Validate the frontmatter of a single node."""
    _, storage, _ = _get_ctx_objects(ctx)

    errors: list[str] = []
    valid = True

    try:
        node_spec = storage.read_node(graph_name, node_name)
        # Re-validate through NodeFrontmatter (should always pass if parse succeeded,
        # but validates kebab-case and required fields)
        fm = node_spec.frontmatter
        NodeFrontmatter(
            name=fm.name,
            description=fm.description,
            type=fm.type,
            links=list(fm.links),
            tags=list(fm.tags),
        )
    except NodeNotFoundError as exc:
        valid = False
        errors.append(f"Node not found: {exc}")
    except GraphNotFoundError as exc:
        valid = False
        errors.append(f"Graph not found: {exc}")
    except (ValueError, PydanticValidationError) as exc:
        valid = False
        errors.append(str(exc))

    return {
        "node_name": node_name,
        "graph_name": graph_name,
        "valid": valid,
        "errors": errors,
    }


@mcp.tool()
async def validate_graph(
    graph_name: str,
    rules: list[int] | None = None,
    ctx: Context = None,
) -> dict:
    """Run validation rules against a skill graph. rules=None runs all 7."""
    manager, storage, validator = _get_ctx_objects(ctx)

    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    if rules is None:
        report = validator.validate(graph)
    else:
        # Run only the requested rules by filtering the full report
        full_report = validator.validate(graph)
        filtered_errors = [e for e in full_report.errors if e.rule_id in rules]
        filtered_warnings = [w for w in full_report.warnings if w.rule_id in rules]
        passed = [r for r in rules if r in full_report.passed_rules]
        failed = [r for r in rules if r in full_report.failed_rules]
        report = GraphValidationReport(
            graph_name=graph_name,
            errors=filtered_errors,
            warnings=filtered_warnings,
            passed_rules=passed,
            failed_rules=failed,
        )

    result = report.model_dump()
    result["is_valid"] = report.is_valid
    return result


# ---------------------------------------------------------------------------
# D5: Structure tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def scaffold_project(
    graph_name: str,
    base_path: str | None = None,
    ctx: Context = None,
) -> dict:
    """Create the directory structure for a new skill graph project."""
    _, server_storage, _ = _get_ctx_objects(ctx)

    if base_path is not None:
        target_storage = GraphStorage(Path(base_path))
    else:
        target_storage = server_storage

    try:
        created_paths = target_storage.scaffold_graph(graph_name)
    except NodeExistsError as exc:
        raise ToolError(str(exc)) from exc
    except Exception as exc:
        raise ToolError(f"Failed to scaffold graph: {exc}") from exc

    result = ScaffoldResult(
        graph_name=graph_name,
        created_paths=created_paths,
        base_path=str(target_storage.base_path),
    )
    return result.model_dump()


@mcp.tool()
async def export_graph(
    graph_name: str,
    format: Literal["json", "mermaid", "node-inventory"] = "json",
    ctx: Context = None,
) -> str:
    """Export a skill graph in the specified format."""
    manager, storage, _ = _get_ctx_objects(ctx)

    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    if format == "json":
        return json.dumps(graph.to_json(), indent=2)
    elif format == "mermaid":
        return graph.to_mermaid()
    elif format == "node-inventory":
        lines = [
            "| Name | Type | Description | Tags |",
            "|------|------|-------------|------|",
        ]
        for node_name, node_spec in sorted(graph._nodes.items()):
            fm = node_spec.frontmatter
            tags_str = ", ".join(fm.tags) if fm.tags else ""
            lines.append(
                f"| {fm.name} | {fm.type.value} | {fm.description} | {tags_str} |"
            )
        return "\n".join(lines)
    else:
        raise ToolError(f"Unknown export format: '{format}'")


# ---------------------------------------------------------------------------
# E1: Domain Discovery
# ---------------------------------------------------------------------------

# Common stop-words excluded from recurring-concept detection
_STOP_WORDS = {
    "the", "a", "an", "to", "of", "in", "on", "at", "for", "with",
    "and", "or", "by", "as", "is", "it", "be", "this", "that", "from",
    "into", "via", "per", "up", "do",
}

_NON_KEBAB_RE = re.compile(r"[^a-z0-9\s-]")


def _to_kebab(name: str) -> str:
    """Convert a capability name to a kebab-case node name."""
    lower = name.lower().strip()
    # Remove special chars (keep letters, numbers, spaces, hyphens)
    cleaned = _NON_KEBAB_RE.sub("", lower)
    # Collapse spaces/hyphens
    return re.sub(r"[\s-]+", "-", cleaned).strip("-")


def _is_broad_capability(name: str) -> bool:
    """Return True if the capability name suggests it needs a sub-MoC."""
    words = name.split()
    if len(words) > 3:
        return True
    lower = name.lower()
    if any(kw in lower for kw in ("and", " or ", "management", "operations")):
        return True
    return False


@mcp.tool()
async def discover_domain(
    graph_name: str,
    domain: str,
    capabilities: list[str],
    audience: str,
    entry_point: str = "single entry via SKILL.md",
    existing_docs: list[str] = [],
    ctx: Context = None,
) -> dict:
    """Analyze a domain and generate a draft node inventory with recommended topology."""
    warnings: list[str] = []

    # ── Anti-pattern checks ──────────────────────────────────────────────────
    if len(capabilities) > 10:
        warnings.append(
            "Consider splitting into sub-domains (>10 capabilities suggests a very large MoC)"
        )
    if len(capabilities) < 3:
        warnings.append("Very few capabilities — graph may be over-granular")
    for cap in capabilities:
        if len(cap.split()) > 8:
            warnings.append(
                f"Capability '{cap}' is too broad — consider breaking it down"
            )

    # ── Root MoC ─────────────────────────────────────────────────────────────
    root_node: dict = {
        "name": "skill",
        "type": "map-of-content",
        "purpose": f"Root entry point for the {graph_name} skill graph.",
        "links_to": [],
    }
    inventory: list[dict] = [root_node]

    # ── Capability nodes ─────────────────────────────────────────────────────
    cap_node_names: list[str] = []
    for cap in capabilities:
        node_name = _to_kebab(cap)
        node_type = "map-of-content" if _is_broad_capability(cap) else "leaf-skill"
        inventory.append(
            {
                "name": node_name,
                "type": node_type,
                "purpose": f"Handles the '{cap}' capability for {audience}.",
                "links_to": [],
            }
        )
        root_node["links_to"].append(node_name)
        cap_node_names.append(node_name)

    # ── Recurring concept detection ───────────────────────────────────────────
    # Collect all words (excluding stop-words) from capability names
    all_words: list[str] = []
    for cap in capabilities:
        for word in cap.lower().split():
            word_clean = _NON_KEBAB_RE.sub("", word).strip("-")
            if word_clean and word_clean not in _STOP_WORDS and len(word_clean) > 2:
                all_words.append(word_clean)

    word_counts = Counter(all_words)
    recurring = [word for word, count in word_counts.items() if count >= 2]

    for concept in recurring:
        concept_node_name = _to_kebab(concept)
        # Don't add if it's already in the inventory
        if any(n["name"] == concept_node_name for n in inventory):
            continue
        inventory.append(
            {
                "name": concept_node_name,
                "type": "shared-concept",
                "purpose": f"Shared concept '{concept}' referenced across multiple capabilities.",
                "links_to": [],
            }
        )

    result = DomainDiscoveryResult(
        graph_name=graph_name,
        domain=domain,
        node_inventory=inventory,
        anti_pattern_warnings=warnings,
    )
    return result.model_dump()


# ---------------------------------------------------------------------------
# E2: Topology tools
# ---------------------------------------------------------------------------


def _generate_mermaid_from_inventory(node_inventory: list[dict]) -> str:
    """Build a Mermaid diagram string from a node inventory list."""
    lines = ["graph TD"]
    for node in node_inventory:
        name = node.get("name", "unknown")
        ntype = node.get("type", "")
        lines.append(f'    {name}["{name}\\n({ntype})"]')
    for node in node_inventory:
        name = node.get("name", "unknown")
        for target in node.get("links_to", []):
            lines.append(f"    {name} --> {target}")
    return "\n".join(lines)


def _longest_path_from(
    start: str,
    adjacency: dict[str, list[str]],
    visited: set[str] | None = None,
) -> int:
    """Return the longest simple path length from *start* in the adjacency dict."""
    if visited is None:
        visited = set()
    visited = visited | {start}
    neighbors = [n for n in adjacency.get(start, []) if n not in visited]
    if not neighbors:
        return 0
    return 1 + max(_longest_path_from(n, adjacency, visited) for n in neighbors)


@mcp.tool()
async def design_topology(
    graph_name: str,
    node_inventory: list[dict],
    ctx: Context = None,
) -> dict:
    """Validate and finalize a node topology design, returning a TopologyDesign with Mermaid diagram."""
    val_warnings: list[str] = []

    # Build set of all node names for fast lookup
    all_names: set[str] = {n.get("name", "") for n in node_inventory}
    adjacency: dict[str, list[str]] = {}

    for node in node_inventory:
        name = node.get("name", "")
        ntype = node.get("type", "")
        links = node.get("links_to", [])
        adjacency[name] = links

        # MoC with no outbound links
        if ntype == "map-of-content" and not links:
            val_warnings.append(f"MoC '{name}' has no outbound links")

        # Links to targets not in inventory
        for target in links:
            if target not in all_names:
                val_warnings.append(
                    f"Link target '{target}' not in inventory"
                )

    # Depth check from root
    root = "skill" if "skill" in all_names else (next(iter(all_names), None))
    if root:
        longest = _longest_path_from(root, adjacency)
        if longest > 4:
            val_warnings.append(
                f"Longest path from root is {longest} hops — max recommended depth is 4"
            )

    mermaid = _generate_mermaid_from_inventory(node_inventory)

    result = TopologyDesign(
        graph_name=graph_name,
        node_inventory=node_inventory,
        mermaid_diagram=mermaid,
        validation_warnings=val_warnings,
    )
    return result.model_dump()


@mcp.tool()
async def visualize_graph(
    graph_name: str,
    format: Literal["mermaid", "ascii"] = "mermaid",
    ctx: Context = None,
) -> str:
    """Generate a visual diagram of an existing skill graph."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    if format == "mermaid":
        return graph.to_mermaid()

    # ascii: BFS from root, indented tree
    root = graph._find_root()
    if root is None:
        # Fall back to first node
        if graph._nodes:
            root = next(iter(graph._nodes))
        else:
            return "(empty graph)"

    lines: list[str] = []

    def _ascii_subtree(node: str, prefix: str, visited: set[str]) -> None:
        visited = visited | {node}
        nm = graph._nodes.get(node)
        ntype = nm.frontmatter.type.value if nm else "?"
        lines.append(f"{node} ({ntype})")
        children = [c for c in graph.get_neighbors(node) if c not in visited]
        for i, child in enumerate(children):
            is_last = i == len(children) - 1
            connector = "└── " if is_last else "├── "
            child_prefix = prefix + ("    " if is_last else "│   ")
            lines.append(prefix + connector)
            _ascii_subtree(child, child_prefix, visited)

    _ascii_subtree(root, "", set())
    return "\n".join(lines)


@mcp.tool()
async def add_traversal_narrative(
    graph_name: str,
    scenario: str,
    ctx: Context = None,
) -> dict:
    """Given a scenario description, trace the likely agent traversal path through the graph."""
    manager, storage, _ = _get_ctx_objects(ctx)
    try:
        graph = await _ensure_graph(manager, storage, graph_name)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(str(exc)) from exc

    scenario_words = set(
        w.lower().strip(".,!?;:") for w in scenario.split() if len(w) > 2
    ) - _STOP_WORDS

    def _overlap(node_name: str) -> int:
        nm = graph._nodes.get(node_name)
        if nm is None:
            return 0
        desc = nm.frontmatter.description.lower()
        body = (nm.body or "").lower()
        text = desc + " " + body
        return sum(1 for w in scenario_words if w in text)

    # Find best starting node
    if not graph._nodes:
        return TraversalNarrative(
            graph_name=graph_name,
            scenario=scenario,
            steps=["No nodes in graph."],
            path=[],
        ).model_dump()

    # Prefer root if it exists, but override if another node is a much better match
    root_candidate = graph._find_root()
    if root_candidate and root_candidate in graph._nodes:
        start = root_candidate
    else:
        start = max(graph._nodes.keys(), key=_overlap)

    # Greedy traversal
    path: list[str] = [start]
    steps: list[str] = []
    visited: set[str] = {start}

    nm = graph._nodes.get(start)
    start_type = nm.frontmatter.type.value if nm else "?"
    steps.append(
        f"Step 1: Start at '{start}' ({start_type}) — entry point for {graph_name}"
    )

    for step_num in range(2, 8):  # max 6 more steps (total 7)
        current = path[-1]
        current_spec = graph._nodes.get(current)
        if current_spec and current_spec.frontmatter.type == NodeType.LEAF_SKILL:
            steps.append(
                f"Step {step_num}: Reached leaf-skill '{current}' — execute instructions here."
            )
            break

        neighbors = [n for n in graph.get_neighbors(current) if n not in visited]
        if not neighbors:
            steps.append(f"Step {step_num}: No further links from '{current}' — traversal complete.")
            break

        # Pick neighbor with most scenario word overlap
        best = max(neighbors, key=_overlap)
        best_spec = graph._nodes.get(best)
        best_type = best_spec.frontmatter.type.value if best_spec else "?"

        visited.add(best)
        path.append(best)
        steps.append(
            f"Step {step_num}: Follow link to '{best}' ({best_type}) — "
            f"{best_spec.frontmatter.description if best_spec else ''}"
        )

        if best_spec and best_spec.frontmatter.type == NodeType.LEAF_SKILL:
            break

    result = TraversalNarrative(
        graph_name=graph_name,
        scenario=scenario,
        steps=steps,
        path=path,
    )
    return result.model_dump()


# ---------------------------------------------------------------------------
# E3: MCP Resources
# ---------------------------------------------------------------------------


@mcp.resource("graph://{name}/node/{node}")
async def get_node_resource(name: str, node: str) -> str:
    """Raw Markdown content of a skill graph node (frontmatter + body)."""
    storage = get_default_storage()
    try:
        node_spec = storage.read_node(name, node)
    except (GraphNotFoundError, NodeNotFoundError) as exc:
        return f"Error: {exc}"
    # Re-render frontmatter + body as Markdown
    fm = node_spec.frontmatter
    lines = [
        "---",
        f"name: {fm.name}",
        f"description: {fm.description}",
        f"type: {fm.type.value}",
    ]
    if fm.links:
        lines.append("links:")
        for link in fm.links:
            lines.append(f"  - {link}")
    if fm.tags:
        lines.append("tags:")
        for tag in fm.tags:
            lines.append(f"  - {tag}")
    lines.append("---")
    lines.append("")
    lines.append(node_spec.body or "")
    return "\n".join(lines)


@mcp.resource("graph://{name}/topology")
async def get_topology_resource(name: str) -> str:
    """JSON node inventory for a skill graph."""
    storage = get_default_storage()
    from skill_graph.graph import SkillGraph
    try:
        graph = SkillGraph.load(storage, name)
    except (GraphNotFoundError, Exception) as exc:
        return json.dumps({"error": str(exc)})
    return json.dumps(graph.to_json(), indent=2)


@mcp.resource("graph://{name}/mermaid")
async def get_mermaid_resource(name: str) -> str:
    """Mermaid diagram of a skill graph."""
    storage = get_default_storage()
    from skill_graph.graph import SkillGraph
    try:
        graph = SkillGraph.load(storage, name)
    except (GraphNotFoundError, Exception) as exc:
        return f"Error: {exc}"
    return graph.to_mermaid()


# ---------------------------------------------------------------------------
# E4: MCP Prompts
# ---------------------------------------------------------------------------


@mcp.prompt()
async def domain_discovery(graph_name: str, domain: str) -> str:
    """Phase 1 interview prompt for discovering skill graph structure."""
    return f"""You are a Skill Graph Architect helping to design a graph-structured skill system.

You are building a skill graph named **{graph_name}** for the domain: **{domain}**.

Your task is to conduct a Phase 1 domain discovery interview with the user. Ask the following 6 questions and gather their answers:

1. **What domain(s) does this cover?**
   (e.g., "our company's deployment process", "algorithmic trading", "legal contract review")
   — You already know this is about: {domain}. Confirm scope and ask about sub-domains.

2. **Who is the agent serving?**
   (developer, analyst, end-user, mixed audience)
   — Understand the target audience to calibrate complexity and tone of the skill nodes.

3. **What are the top-level capabilities?**
   List 5–10 things the agent should be able to do in this domain.
   — These become the top-level nodes in the graph.

4. **What concepts recur across capabilities?**
   (e.g., authentication, error handling, notifications)
   — These become shared-concept nodes referenced by multiple leaf skills.

5. **What's the expected entry point?**
   Does the agent always start from one place (single SKILL.md root), or are there multiple valid starting contexts?

6. **What existing documentation, SOPs, or skill files exist?**
   Offer to decompose any existing monolithic skill files into a graph structure.

---

Once you have gathered answers to all 6 questions, call the `discover_domain` tool with:
- `graph_name`: "{graph_name}"
- `domain`: the confirmed domain description
- `capabilities`: list of 5–10 top-level capabilities from question 3
- `audience`: who the agent serves from question 2
- `entry_point`: entry point strategy from question 5
- `existing_docs`: any relevant doc snippets from question 6

The tool will return a draft node inventory and recommended topology for you to review with the user.
"""


@mcp.prompt()
async def node_authoring_guide(node_type: str) -> str:
    """Authoring guidance for a specific skill graph node type."""
    guides = {
        "map-of-content": """\
# Map of Content (MoC) Authoring Guide

A Map of Content is a routing node — it helps the agent decide *where to go*, not *what to do*.

## Key Principles

- **Wikilinks are embedded in prose**: Every `[[link]]` must have 1–2 sentences of surrounding prose explaining *when and why* to follow it. Never write a bare `- [[link]]` bullet.
- **Keep under 50 lines**: If your MoC exceeds 50 lines, split it into sub-MoCs.
- **Routing logic lives here**: The agent should be able to make a routing decision from this node alone, without loading any linked files.
- **Never include full instructions**: MoCs describe *what* each path handles, not *how* to execute it.

## Template

```markdown
---
name: my-domain
description: Routes to the correct procedure based on <context clue>.
type: map-of-content
---

# My Domain

Brief description of what this domain covers.

## By <Dimension>

- **[[sub-capability-a]]**: Use when <condition A>. Handles <scenario>.
- **[[sub-capability-b]]**: Use when <condition B>. Handles <scenario>.

## Cross-Cutting Concerns

- **[[shared-concept]]**: Follow this whenever <triggering condition>.
```

## Anti-Patterns to Avoid

- Flat link dumps (a list of links with no prose)
- MoCs over 80 lines (split into sub-MoCs)
- Vague descriptions that don't help the agent route
""",
        "leaf-skill": """\
# Leaf Skill Authoring Guide

A leaf skill is a terminal node containing full procedural instructions. The agent reads this to *execute* a task.

## Key Principles

- **Standalone and complete**: An agent reading only this file can execute the task. Never assume the agent has read other nodes.
- **Wikilinks appear in context**: Place `[[links]]` where the agent would naturally need them — after a step, in error handling, or in a "Related" section.
- **Include a clear procedure**: The body must have at least one section with step-by-step instructions (≥3 lines of non-link prose).
- **Frontmatter description is critical**: Write it as a trigger condition — when should the agent load this node?

## Template

```markdown
---
name: my-skill
description: Step-by-step procedure for <specific task> when <condition>.
type: leaf-skill
tags:
  - relevant-tag
---

# My Skill

## Prerequisites
- Requirement one
- Requirement two

## Procedure

1. Step one with details.
2. Step two: run `command`.
3. Step three: verify outcome.

## Error Handling

If step 2 fails, follow [[rollback]] to revert.

## Related

- [[monitoring]] — set up post-task monitoring
```

## Anti-Patterns to Avoid

- Relying entirely on a shared concept for critical steps
- Missing prerequisites section
- Wikilinks without surrounding prose context
""",
        "shared-concept": """\
# Shared Concept Authoring Guide

A shared concept is reusable knowledge referenced by multiple skills. It must be linked from ≥2 other nodes.

## Key Principles

- **Never duplicate**: If two leaf skills contain the same procedure, extract it here.
- **Organized by concept, not caller**: Structure content around the concept itself, not the nodes that use it.
- **Platform/variant sections**: When the concept has platform-specific variants, use sub-headings.
- **If only one node links to it**: Inline the content into that node instead.

## Template

```markdown
---
name: shared-concept-name
description: <Concept> procedures referenced across multiple skills when <condition>.
type: shared-concept
---

# Shared Concept Name

Brief description of the concept and when it applies.

## Universal Principles

1. Principle one
2. Principle two

## Variant A

Steps for variant A.

## Variant B

Steps for variant B.
```

## Anti-Patterns to Avoid

- Shared concepts referenced by only one node (inline it instead)
- Duplicating content from leaf skills into the shared concept
""",
        "reference": """\
# Reference Node Authoring Guide

A reference node contains static data the agent may need: schemas, templates, checklists, config examples.

## Key Principles

- **Never navigated *through***: The agent loads a reference node to retrieve data, then returns to the calling skill.
- **Static and stable**: Reference nodes rarely change. If the content changes frequently, consider a leaf skill instead.
- **No wikilinks required**: Reference nodes are data, not procedures. Wikilinks are optional.

## Use Cases

- API schemas or response formats
- Configuration templates
- Checklists or approval criteria
- Glossaries or domain terminology

## Template

```markdown
---
name: my-reference
description: <What data this reference contains> for use when <condition>.
type: reference
tags:
  - reference
  - schema
---

# My Reference

<Static data content here — tables, JSON, YAML, checklists, etc.>
```
""",
    }

    guide = guides.get(node_type)
    if guide is None:
        valid_types = ", ".join(guides.keys())
        return (
            f"Unknown node type: '{node_type}'. "
            f"Valid types are: {valid_types}."
        )
    return guide


@mcp.prompt()
async def validation_report(graph_name: str) -> str:
    """Prompt that instructs the LLM to run validate_graph and format results."""
    return f"""You are reviewing a skill graph named **{graph_name}** for quality and correctness.

## Step 1: Run Validation

Call the `validate_graph` tool with:
- `graph_name`: "{graph_name}"
- `rules`: null (run all 7 rules)

## Step 2: Format the Report

Present the results as a structured report with the following sections:

### Validation Summary
- Overall status: PASSED or FAILED
- Total errors: N
- Total warnings: N
- Rules passed: list the rule IDs
- Rules failed: list the rule IDs

### Errors (must fix before deploying)
Group by rule ID. For each error:
- **Rule N**: <rule description>
  - Node: `<node-name>`
  - Issue: <error message>
  - Suggested fix: <actionable suggestion>

### Warnings (should review)
Group by rule ID. For each warning:
- **Rule N**: <rule description>
  - Node: `<node-name>`
  - Issue: <warning message>
  - Suggested fix: <actionable suggestion>

### Common Fix Suggestions

For common rule failures, suggest these fixes:
- **Rule 1 (orphan nodes)**: Add a wikilink from an existing MoC to the orphaned node.
- **Rule 2 (dead-end MoC)**: Add at least one outbound link from the MoC to a leaf skill or sub-MoC.
- **Rule 3 (shared concept)**: If a shared-concept is only referenced by one node, inline its content into that node and delete the shared-concept node.
- **Rule 4 (wikilink context)**: Add 1–2 sentences of prose around each bare `[[link]]` explaining when/why to follow it.
- **Rule 5 (leaf self-contained)**: Ensure each leaf skill has a Procedure section with ≥3 lines of non-link instructions.
- **Rule 6 (depth)**: Insert an intermediate MoC to reduce the path length from root to deep leaf nodes.
- **Rule 7 (circular dependency)**: Add conditional prose ("if", "when", "unless") around at least one link in each cycle.

## Step 3: Next Actions

List the highest-priority actions needed to make the graph valid, in order of importance.
"""


# ---------------------------------------------------------------------------
# decompose_skill: LLM-powered monolith decomposition
# ---------------------------------------------------------------------------


@mcp.tool()
async def decompose_skill(
    graph_name: str,
    content: str | None = None,
    file_path: str | None = None,
    dry_run: bool = False,
    batch_size: int = 4,
    ctx: Context = None,
) -> dict:
    """Decompose a monolithic Markdown skill file into a full skill graph using LLM sampling.

    Requires LLM sampling support from the MCP client (ctx.sample()).
    Uses a 2-stage pipeline: Stage 1 produces a node inventory; Stage 2 authors each node
    body in batches. Runs validate_graph automatically unless dry_run=True.
    """
    manager, storage, validator = _get_ctx_objects(ctx)

    # --- Stage 0: Input validation ---
    if content is None and file_path is None:
        raise ToolError("Provide either content or file_path, not neither.")

    if content is None:
        path = Path(file_path)
        if not path.exists():
            raise ToolError(f"file_path '{file_path}' not found or does not exist.")
        content = path.read_text(encoding="utf-8")

    if storage.graph_exists(graph_name):
        raise ToolError(
            f"Graph '{graph_name}' already exists. "
            "Delete it first or choose a new name."
        )

    if batch_size < 1:
        raise ToolError("batch_size must be at least 1.")

    # --- Stage 1: Node inventory ---
    stage1_prompt = (
        f"Here is the monolithic Markdown skill file to decompose:\n\n"
        f"---\n{content}\n---\n\n"
        "Return the node inventory JSON array now."
    )
    try:
        stage1_result = await ctx.sample(
            stage1_prompt,
            system_prompt=_STAGE1_SYSTEM,
            max_tokens=4096,
        )
    except Exception as exc:
        if "sampling" in str(exc).lower() or "not supported" in str(exc).lower():
            raise ToolError(
                "decompose_skill requires LLM sampling support. "
                "Your MCP client does not support ctx.sample()."
            ) from exc
        raise ToolError(f"Stage 1 sampling failed: {exc}") from exc

    try:
        inventory = _extract_json_array(stage1_result.text or "")
    except ValueError as exc:
        raise ToolError(f"Stage 1 failed — {exc}") from exc

    # --- Stage 2: Batch node authoring ---
    inventory_summary = json.dumps(
        [{"name": n.get("name"), "type": n.get("type")} for n in inventory],
        indent=2,
    )
    batches = _batch_items(inventory, batch_size)
    authored: dict[str, str] = {}  # name -> body
    batch_errors: list[str] = []

    for batch in batches:
        batch_names = [n.get("name", "?") for n in batch]
        stage2_prompt = (
            f"FULL INVENTORY (all nodes in this graph):\n{inventory_summary}\n\n"
            f"SOURCE CONTENT:\n---\n{content}\n---\n\n"
            f"BATCH (author these nodes): {json.dumps(batch_names)}\n\n"
            "Return the JSON array of authored node bodies now."
        )
        try:
            stage2_result = await ctx.sample(
                stage2_prompt,
                system_prompt=_STAGE2_SYSTEM,
                max_tokens=8192,
            )
            batch_nodes = _extract_json_array(stage2_result.text or "")
            for node_body in batch_nodes:
                if isinstance(node_body, dict) and "name" in node_body and "body" in node_body:
                    authored[node_body["name"]] = node_body["body"]
        except ToolError:
            raise
        except Exception as exc:
            batch_errors.append(
                f"Batch {batch_names}: {exc}"
            )

    # --- Assembly: merge inventory + authored bodies into NodeSpec objects ---
    nodes: list[NodeSpec] = []
    for item in inventory:
        name = item.get("name", "")
        node_type = item.get("type", "leaf-skill")
        description = item.get("description", "")
        links = item.get("links", [])
        tags = item.get("tags", [])
        body = authored.get(name, "")

        if not name or not body:
            continue  # skip items with missing name or body (batch may have failed)

        try:
            fm = NodeFrontmatter(
                name=name,
                description=description,
                type=NodeType(node_type),
                links=[lnk for lnk in links if isinstance(lnk, str)],
                tags=[t for t in tags if isinstance(t, str)],
            )
        except PydanticValidationError:
            batch_errors.append(f"Node '{name}': invalid frontmatter, skipped.")
            continue

        file_path_resolved = storage.get_node_path(graph_name, name)
        nodes.append(NodeSpec(frontmatter=fm, body=body, file_path=file_path_resolved))

    # --- Stage 3: Write + validate (unless dry_run) ---
    validation_report = None
    if not dry_run:
        storage.scaffold_graph(graph_name)
        for node in nodes:
            storage.write_node(graph_name, node)
        graph = await manager.ensure_graph(graph_name)
        validation_report = validator.validate(graph)

    result = DecomposeResult(
        graph_name=graph_name,
        nodes=nodes,
        validation_report=validation_report,
        dry_run=dry_run,
        batch_errors=batch_errors,
    )
    return result.model_dump()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main():
    mcp.run()


if __name__ == "__main__":
    main()
