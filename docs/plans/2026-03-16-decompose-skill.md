# decompose_skill Tool Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a `decompose_skill` MCP tool that uses a 2-stage LLM sampling pipeline to decompose a monolithic Markdown skill file into a full, validated skill graph.

**Architecture:** Stage 1 samples the LLM once to produce a node inventory (names, types, links, descriptions) from the source file. Stage 2 groups nodes into batches of `batch_size` and samples once per batch to author each node's full Markdown body. Nodes are assembled into `NodeSpec` objects, optionally written to disk, and validated. Failures in Stage 2 batches are non-fatal and recorded in `batch_errors`.

**Tech Stack:** FastMCP `ctx.sample()` (`SamplingResult.text` for raw LLM text), `json` stdlib for parsing, existing `GraphStorage` / `GraphManager` / `Validator` chain, Pydantic v2 models.

---

## Context: Key Files

- `src/skill_graph/models.py` — Pydantic models; add `DecomposeResult` here
- `src/skill_graph/server.py` — all tools live here; add constant + helpers + tool
- `tests/unit/test_decompose.py` — new unit test file
- `tests/integration/test_server.py` — add one integration test at the bottom

## Context: Patterns to Follow

**Tool signature pattern** (from `read_node`):
```python
@mcp.tool()
async def my_tool(param: str, flag: bool = True, ctx: Context = None) -> dict:
    manager, storage, _ = _get_ctx_objects(ctx)
    ...
```

**ctx.sample() call** — returns `SamplingResult` with `.text: str | None`:
```python
result = await ctx.sample(user_message, system_prompt=SYSTEM_PROMPT, max_tokens=8192)
raw = result.text  # str
```

**SamplingResult import** (for test mocking):
```python
from fastmcp.server.sampling.run import SamplingResult
```

**Test mock pattern** (from `tests/integration/test_server.py`):
```python
from unittest.mock import AsyncMock, MagicMock
ctx = MagicMock()
ctx.lifespan_context = {"storage": storage, "manager": manager, "validator": validator}
ctx.sample = AsyncMock(return_value=SamplingResult(text='...', result='...', history=[]))
```

**ToolError** — `from fastmcp.exceptions import ToolError`

---

## Task 1: Add `DecomposeResult` model

**Files:**
- Modify: `src/skill_graph/models.py`
- Modify: `tests/unit/test_models.py`

### Step 1: Write the failing test

Add to the bottom of `tests/unit/test_models.py`:

```python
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
```

### Step 2: Run to confirm failure

```
uv run python -m pytest tests/unit/test_models.py::test_decompose_result_valid -v
```
Expected: `ImportError` or `AttributeError` — `DecomposeResult` not defined.

### Step 3: Add `DecomposeResult` to `models.py`

Add after the `TraversalNarrative` class (before the custom exceptions section):

```python
# ---------------------------------------------------------------------------
# DecomposeResult
# ---------------------------------------------------------------------------


class DecomposeResult(BaseModel):
    graph_name: str
    nodes: list["NodeSpec"]
    validation_report: "GraphValidationReport | None"
    dry_run: bool
    batch_errors: list[str] = []
```

### Step 4: Run tests

```
uv run python -m pytest tests/unit/test_models.py -v
```
Expected: all pass including the 2 new tests.

### Step 5: Commit

```bash
git add src/skill_graph/models.py tests/unit/test_models.py
git commit -m "feat: add DecomposeResult model"
```

---

## Task 2: Add `METHODOLOGY_CONTEXT` constant + JSON parsing helpers

**Files:**
- Modify: `src/skill_graph/server.py`
- Create: `tests/unit/test_decompose.py`

### Step 1: Write failing tests for helpers

Create `tests/unit/test_decompose.py`:

```python
"""Unit tests for decompose_skill helpers."""
from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# _extract_json_array
# ---------------------------------------------------------------------------


def test_extract_plain_json_array():
    from skill_graph.server import _extract_json_array
    text = '[{"name": "foo"}, {"name": "bar"}]'
    result = _extract_json_array(text)
    assert result == [{"name": "foo"}, {"name": "bar"}]


def test_extract_json_array_from_code_fence():
    from skill_graph.server import _extract_json_array
    text = '```json\n[{"name": "foo"}]\n```'
    result = _extract_json_array(text)
    assert result == [{"name": "foo"}]


def test_extract_json_array_with_surrounding_text():
    from skill_graph.server import _extract_json_array
    text = 'Here is the result:\n[{"name": "foo"}]\nDone.'
    result = _extract_json_array(text)
    assert result == [{"name": "foo"}]


def test_extract_json_array_raises_on_invalid():
    from skill_graph.server import _extract_json_array
    with pytest.raises(ValueError, match="not a JSON array"):
        _extract_json_array("this is not json at all")


def test_extract_json_array_raises_with_raw_text():
    from skill_graph.server import _extract_json_array
    bad = "oops no brackets here"
    with pytest.raises(ValueError) as exc_info:
        _extract_json_array(bad)
    assert bad in str(exc_info.value)


# ---------------------------------------------------------------------------
# _batch_items
# ---------------------------------------------------------------------------


def test_batch_items_even():
    from skill_graph.server import _batch_items
    items = list(range(8))
    batches = _batch_items(items, 4)
    assert batches == [[0, 1, 2, 3], [4, 5, 6, 7]]


def test_batch_items_uneven():
    from skill_graph.server import _batch_items
    items = list(range(9))
    batches = _batch_items(items, 4)
    assert len(batches) == 3
    assert batches[0] == [0, 1, 2, 3]
    assert batches[1] == [4, 5, 6, 7]
    assert batches[2] == [8]


def test_batch_items_smaller_than_batch():
    from skill_graph.server import _batch_items
    items = [1, 2]
    batches = _batch_items(items, 4)
    assert batches == [[1, 2]]


def test_batch_items_empty():
    from skill_graph.server import _batch_items
    assert _batch_items([], 4) == []
```

### Step 2: Run to confirm failure

```
uv run python -m pytest tests/unit/test_decompose.py -v
```
Expected: `ImportError` — `_extract_json_array` and `_batch_items` not defined.

### Step 3: Add `METHODOLOGY_CONTEXT` constant to `server.py`

Add this block right after the imports section (before the `Lifespan` section):

```python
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
```

### Step 4: Add `_extract_json_array` and `_batch_items` helpers to `server.py`

Add this block right after the `METHODOLOGY_CONTEXT` constant:

```python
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

    # Find outermost [ ... ]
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
```

### Step 5: Run tests

```
uv run python -m pytest tests/unit/test_decompose.py -v
```
Expected: all 10 tests pass.

### Step 6: Run full suite to confirm no regressions

```
uv run python -m pytest --tb=short -q
```
Expected: 73 + 10 = 83 passing.

### Step 7: Commit

```bash
git add src/skill_graph/server.py tests/unit/test_decompose.py
git commit -m "feat: add METHODOLOGY_CONTEXT and decompose helpers"
```

---

## Task 3: Add `decompose_skill` tool

**Files:**
- Modify: `src/skill_graph/server.py`
- Modify: `tests/unit/test_decompose.py`
- Modify: `tests/integration/test_server.py`

### Step 1: Write failing unit tests for the tool

Append to `tests/unit/test_decompose.py`:

```python
# ---------------------------------------------------------------------------
# decompose_skill tool unit tests
# ---------------------------------------------------------------------------

import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from fastmcp.server.sampling.run import SamplingResult

from skill_graph.storage import GraphStorage
from skill_graph.graph import GraphManager
from skill_graph.validator import Validator
from skill_graph.server import decompose_skill


def make_ctx(storage, manager, validator, sample_side_effect=None):
    ctx = MagicMock()
    ctx.lifespan_context = {
        "storage": storage,
        "manager": manager,
        "validator": validator,
    }
    if sample_side_effect is not None:
        ctx.sample = AsyncMock(side_effect=sample_side_effect)
    else:
        ctx.sample = AsyncMock()
    return ctx


@pytest.fixture
def storage(tmp_path):
    return GraphStorage(tmp_path / "graphs")


@pytest.fixture
def manager(storage):
    return GraphManager(storage)


@pytest.fixture
def validator():
    return Validator()


async def test_decompose_requires_content_or_filepath(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    with pytest.raises(Exception, match="content.*file_path|file_path.*content"):
        await decompose_skill(graph_name="my-graph", ctx=ctx)


async def test_decompose_graph_already_exists(storage, manager, validator, tmp_path):
    # Pre-create the graph so it already exists
    storage.scaffold_graph("existing-graph")
    ctx = make_ctx(storage, manager, validator)
    with pytest.raises(Exception, match="already exists"):
        await decompose_skill(
            graph_name="existing-graph",
            content="# Some skill\n\nSome content.",
            ctx=ctx,
        )


async def test_decompose_file_not_found(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    with pytest.raises(Exception, match="not found|does not exist"):
        await decompose_skill(
            graph_name="new-graph",
            file_path="/nonexistent/path/skill.md",
            ctx=ctx,
        )


async def test_decompose_stage1_json_failure_raises(storage, manager, validator):
    ctx = make_ctx(
        storage,
        manager,
        validator,
        sample_side_effect=[
            SamplingResult(text="This is not JSON at all.", result="", history=[]),
        ],
    )
    with pytest.raises(Exception, match="not a JSON array|Stage 1"):
        await decompose_skill(
            graph_name="new-graph",
            content="# My Skill\n\nSome content here.",
            ctx=ctx,
        )


async def test_decompose_dry_run_writes_nothing(storage, manager, validator):
    inventory_json = """
    [
      {"name": "skill", "type": "map-of-content", "description": "Entry point.",
       "source_heading": "", "links": ["do-thing"], "tags": []},
      {"name": "do-thing", "type": "leaf-skill", "description": "Does the thing.",
       "source_heading": "## Do The Thing", "links": [], "tags": []}
    ]
    """
    batch_json = """
    [
      {"name": "skill", "body": "# My Skill\\n\\nUse [[do-thing]] to do the thing."},
      {"name": "do-thing", "body": "## Do The Thing\\n\\nStep 1. Step 2. Step 3.\\nComplete."}
    ]
    """
    ctx = make_ctx(
        storage,
        manager,
        validator,
        sample_side_effect=[
            SamplingResult(text=inventory_json, result=inventory_json, history=[]),
            SamplingResult(text=batch_json, result=batch_json, history=[]),
        ],
    )
    result = await decompose_skill(
        graph_name="dry-graph",
        content="# My Skill\n\n## Do The Thing\n\nStep 1.",
        dry_run=True,
        ctx=ctx,
    )
    assert result["dry_run"] is True
    assert result["validation_report"] is None
    assert len(result["nodes"]) == 2
    # No files should have been written
    assert not storage.graph_exists("dry-graph")


async def test_decompose_batch_failure_recorded(storage, manager, validator):
    inventory_json = """
    [
      {"name": "skill", "type": "map-of-content", "description": "Entry.",
       "source_heading": "", "links": ["a", "b", "c", "d", "e"], "tags": []},
      {"name": "a", "type": "leaf-skill", "description": "A.", "source_heading": "## A", "links": [], "tags": []},
      {"name": "b", "type": "leaf-skill", "description": "B.", "source_heading": "## B", "links": [], "tags": []},
      {"name": "c", "type": "leaf-skill", "description": "C.", "source_heading": "## C", "links": [], "tags": []},
      {"name": "d", "type": "leaf-skill", "description": "D.", "source_heading": "## D", "links": [], "tags": []},
      {"name": "e", "type": "leaf-skill", "description": "E.", "source_heading": "## E", "links": [], "tags": []}
    ]
    """
    good_batch = '[{"name": "skill", "body": "# Skill\\n\\nUse [[a]] for A."}, {"name": "a", "body": "## A\\n\\nDo A. Step 1. Step 2. Complete."}, {"name": "b", "body": "## B\\n\\nDo B. Step 1. Step 2. Complete."}, {"name": "c", "body": "## C\\n\\nDo C. Step 1. Step 2. Complete."}]'
    bad_batch = "not json at all oops"

    ctx = make_ctx(
        storage,
        manager,
        validator,
        sample_side_effect=[
            SamplingResult(text=inventory_json, result=inventory_json, history=[]),
            SamplingResult(text=good_batch, result=good_batch, history=[]),
            SamplingResult(text=bad_batch, result=bad_batch, history=[]),
        ],
    )
    result = await decompose_skill(
        graph_name="partial-graph",
        content="# Source\n\n## A\n\n## B\n\n## C\n\n## D\n\n## E\n",
        dry_run=True,
        batch_size=4,
        ctx=ctx,
    )
    assert len(result["batch_errors"]) == 1
    assert "not a JSON array" in result["batch_errors"][0]
    # 4 nodes from good batch, 0 from bad batch
    assert len(result["nodes"]) == 4
```

### Step 2: Run to confirm failure

```
uv run python -m pytest tests/unit/test_decompose.py -v
```
Expected: the new tests fail with `ImportError` or `AttributeError`.

### Step 3: Implement `decompose_skill` tool in `server.py`

Add the following import at the top of `server.py` (in the models import block):

```python
from skill_graph.models import (
    ...
    DecomposeResult,  # add this
    ...
)
```

Then add the tool at the end of `server.py` (before the `if __name__ == "__main__"` block, or after the last existing tool):

```python
# ---------------------------------------------------------------------------
# decompose_skill: LLM-powered monolith decomposition
# ---------------------------------------------------------------------------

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
        raise ToolError("Provide either 'content' (raw Markdown) or 'file_path', not neither.")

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
        except (ValueError, Exception) as exc:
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
```

### Step 4: Add `DecomposeResult` to the imports in `server.py`

The import block at the top of `server.py` imports from `skill_graph.models`. Add `DecomposeResult` to that import:

```python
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
```

### Step 5: Run unit tests

```
uv run python -m pytest tests/unit/test_decompose.py -v
```
Expected: all tests pass.

### Step 6: Write integration test

Append to `tests/integration/test_server.py`:

First add to the imports at the top:
```python
from skill_graph.server import decompose_skill  # add to existing import block
from fastmcp.server.sampling.run import SamplingResult
```

Then add the test function:

```python
# ---------------------------------------------------------------------------
# Test 9: decompose_skill — end-to-end with mocked sampling
# ---------------------------------------------------------------------------


async def test_decompose_creates_valid_graph(storage, manager, validator, tmp_path):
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
    # Graph was written to disk
    assert storage.graph_exists("deploy-graph")
    # Nodes are readable
    node_names = {n["frontmatter"]["name"] for n in result["nodes"]}
    assert "skill" in node_names
    assert "deploy-service" in node_names
    assert "rollback" in node_names
```

### Step 7: Run integration test

```
uv run python -m pytest tests/integration/test_server.py::test_decompose_creates_valid_graph -v
```
Expected: passes.

### Step 8: Run full test suite

```
uv run python -m pytest --tb=short -q
```
Expected: 73 (existing) + 10 (unit helpers) + 6 (unit tool) + 1 (integration) = 90 passing.

### Step 9: Commit

```bash
git add src/skill_graph/server.py tests/unit/test_decompose.py tests/integration/test_server.py
git commit -m "feat: add decompose_skill LLM sampling tool"
```

---

## Task 4: Update TASK_LIST.md and SESSION.md

**Files:**
- Modify: `TASK_LIST.md`
- Modify: `SESSION.md`

### Step 1: Add Phase G section to `TASK_LIST.md`

Append the following section at the end of `TASK_LIST.md`:

```markdown
---

## Phase G – decompose_skill Tool

LLM-powered decomposition of monolithic Markdown skill files into full skill graphs.

### G1 — DecomposeResult model ✅
**File**: `src/skill_graph/models.py`
- [x] `DecomposeResult`: `graph_name`, `nodes: list[NodeSpec]`, `validation_report: GraphValidationReport | None`, `dry_run: bool`, `batch_errors: list[str]`

### G2 — Sampling helpers and METHODOLOGY_CONTEXT ✅
**File**: `src/skill_graph/server.py`
- [x] `METHODOLOGY_CONTEXT` constant — distilled node types, frontmatter schema, wikilink rules (~150 lines)
- [x] `_extract_json_array(text: str) -> list` — handles plain JSON, code fences, embedded arrays; raises `ValueError` with raw text on failure
- [x] `_batch_items(items: list, batch_size: int) -> list[list]` — splits into consecutive batches

### G3 — decompose_skill tool ✅
**File**: `src/skill_graph/server.py`
- [x] Stage 0: input validation (content or file_path required; fail fast if graph exists)
- [x] Stage 1: single LLM call returns node inventory JSON (name, type, description, source_heading, links, tags)
- [x] Stage 2: batch LLM calls author each node body (batches of `batch_size`, default 4)
- [x] Assembly: merge frontmatter + body into `NodeSpec` objects
- [x] Write to disk + run `validate_graph` (unless `dry_run=True`)
- [x] Returns `DecomposeResult.model_dump()`
- [x] Sampling unavailable → `ToolError` with clear message
- [x] Stage 1 JSON failure → fatal `ToolError` with raw response
- [x] Stage 2 batch failure → non-fatal, recorded in `batch_errors`

### G4 — Tests ✅
**Files**: `tests/unit/test_decompose.py`, `tests/integration/test_server.py`
- [x] 10 unit tests for helpers (`_extract_json_array`, `_batch_items`)
- [x] 6 unit tests for `decompose_skill` (missing args, graph exists, file not found, stage1 failure, dry_run, batch failure)
- [x] 1 integration test: end-to-end mocked sampling → valid graph on disk

**Result: 90/90 tests passing** ✅
```

### Step 2: Add implementation notes to `SESSION.md`

Append to the `## Implementation Notes` section of `SESSION.md`:

```markdown
- **ctx.sample() API**: Returns `SamplingResult` (dataclass from `fastmcp.server.sampling.run`) with `.text: str | None` and `.result`. Tests mock it with `AsyncMock(return_value=SamplingResult(text=..., result=..., history=[]))`.
- **decompose_skill sampling unavailability**: Caught by inspecting the exception message for "sampling" or "not supported". FastMCP raises a generic exception when the client doesn't support sampling — there is no dedicated exception type.
- **METHODOLOGY_CONTEXT**: Inlined constant in server.py (~150 lines). Covers node types, frontmatter schema, wikilink rules. Used as `system_prompt` for both Stage 1 and Stage 2 sampling calls.
- **Stage 1 vs Stage 2 failure modes**: Stage 1 JSON parse failure is fatal (ToolError). Stage 2 batch failures are non-fatal (appended to `batch_errors`) — partial results are still returned.
```

### Step 3: Commit

```bash
git add TASK_LIST.md SESSION.md
git commit -m "docs: update TASK_LIST and SESSION for Phase G (decompose_skill)"
```

### Step 4: Final verification

```
uv run python -m pytest --tb=short -q
```
Expected: 90 passing, 0 failed.
