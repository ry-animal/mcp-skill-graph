# Design: `decompose_skill` Tool

**Date**: 2026-03-16
**Status**: Approved

---

## Overview

Add a `decompose_skill` tool to the mcp-skill-graph FastMCP server. The tool takes a monolithic Markdown skill file and uses FastMCP's `ctx.sample()` LLM sampling capability to automatically decompose it into a full skill graph — writing properly-structured nodes with frontmatter, wikilinks in prose context, and valid node types.

---

## Tool Signature

```python
decompose_skill(
    graph_name: str,           # target graph name (kebab-case)
    content: str | None,       # raw markdown — at least one of content/file_path required
    file_path: str | None,     # OR path to a .md file to read
    dry_run: bool = False,     # if True, preview only — no files written
    batch_size: int = 4,       # nodes per batch authoring call (default 4)
) -> DecomposeResult
```

### New Model: `DecomposeResult`

```python
class DecomposeResult(BaseModel):
    graph_name: str
    nodes: list[NodeSpec]                        # all decomposed nodes
    validation_report: GraphValidationReport | None  # None if dry_run
    dry_run: bool
    batch_errors: list[str]                      # per-batch failures with details
```

---

## Pipeline Architecture

### Stage 0 — Input Validation
- Require exactly one of `content` or `file_path`; if both provided, use `content`
- Read file if `file_path` given; fail with `ToolError` if path doesn't exist
- Fail fast if `graphs/{graph_name}/` already has nodes
- `ctx.sample()` unavailability caught on first call (Stage 1) and surfaced as `ToolError`

### Stage 1 — Inventory Call (1 LLM call)

Prompt includes:
- `METHODOLOGY_CONTEXT` — a ~200-line constant inlined in `server.py`, distilled from PROMPT.md: node types + constraints, frontmatter schema, wikilink rules
- The full source markdown
- Instruction to return a JSON array of inventory items:

```json
[
  {
    "name": "deploy-api",
    "type": "leaf-skill",
    "description": "Step-by-step guide for deploying the API to AWS",
    "source_heading": "## Deploy to AWS",
    "links": ["rollback", "health-check"],
    "tags": ["aws", "deployment"]
  }
]
```

Stage 1 failure (unparseable JSON) is **fatal** — raises `ToolError` with raw LLM response for debugging.

### Stage 2 — Batch Authoring (ceil(N / batch_size) LLM calls)

For each batch of `batch_size` nodes:
- Prompt includes: full inventory (all node names + types, for wikilink awareness) + source sections for nodes in this batch + node-type-specific authoring rules
- Returns JSON array of `{"name": "...", "body": "..."}` — body is complete Markdown with proper wikilinks embedded in prose context
- **Failures are non-fatal**: unparseable batch JSON is recorded in `batch_errors`; other batches continue

### Stage 3 — Assembly + Optional Write
- Merge inventory frontmatter + authored bodies into `NodeSpec` objects
- If `dry_run=False`: write files via `storage.write_node()`, load graph, run `validate_graph()`
- Return `DecomposeResult`

---

## Error Handling

| Scenario | Behavior |
|---|---|
| Neither `content` nor `file_path` | `ToolError` immediately |
| Both provided | Use `content`, ignore `file_path` |
| `file_path` doesn't exist | `ToolError` with path |
| Graph already exists | `ToolError("Graph '{name}' already exists. Delete it first or choose a new name.")` |
| `ctx.sample()` not supported | `ToolError` with clear message about client capability requirement |
| Stage 1 JSON unparseable | `ToolError` with raw LLM response |
| Stage 2 batch JSON unparseable | Record in `batch_errors`, skip batch, continue |
| `dry_run=True` | No writes, no validation, `validation_report=None` |

---

## Key Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Sampling strategy | Multi-call pipeline (inventory + batched authoring) | Balances call count vs. prompt size; partial failures recoverable |
| Node body authoring | Full LLM rewrite per node | Ensures graph-idiomatic output (proper wikilinks, frontmatter, structure) |
| Graph conflict | Fail fast | Prevents accidental overwrites; clear UX |
| Sampling unavailable | Fail with clear error | No degraded heuristic path; honest about capability requirement |
| Methodology context | Inlined `METHODOLOGY_CONTEXT` constant | Avoids packaging PROMPT.md as a data file; stays focused |
| Batch size default | 4 nodes per call | Works well for typical 6-15 node graphs (3-4 LLM calls total) |

---

## Testing Plan

### Unit tests (`tests/unit/test_decompose.py`)
- `test_requires_content_or_filepath` — both None raises ToolError
- `test_graph_already_exists_fails` — pre-existing graph raises ToolError
- `test_inventory_parse_failure_raises` — unparseable Stage 1 JSON raises ToolError with raw response
- `test_batch_parse_failure_recorded` — bad Stage 2 batch populates `batch_errors`, other batches succeed
- `test_dry_run_writes_nothing` — no files written, `validation_report=None`
- `test_batch_grouping` — 9 nodes + `batch_size=4` → 3 batch calls (4+4+1)
- `test_full_pipeline` — fixture markdown → mocked two-stage sampling → correct `NodeSpec` objects

### Integration tests (`tests/integration/test_server.py`)
- `test_decompose_creates_valid_graph` — end-to-end with mocked `ctx.sample()`, assert `validate_graph` passes on result
