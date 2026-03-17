# Task List: Skill Graph Builder MCP Server

Implementation plan across 6 phases. Each phase builds on the previous. All tasks include file paths and acceptance criteria.

---

## Phase A – Foundation: Models, Parser, Storage

Core data structures and filesystem I/O. No graph logic yet.

### A1 — Define Pydantic models ✅
**File**: `src/skill_graph/models.py`

- [x] `NodeType` enum: `map-of-content`, `leaf-skill`, `shared-concept`, `reference`
- [x] `NodeFrontmatter`: `name` (kebab-case validated), `description`, `type`, `links`, `tags`
- [x] `NodeSpec`: frontmatter + `body: str` + `file_path: Path`
- [x] `NodeContent`: returned by traversal tools — frontmatter + optional body
- [x] `ValidationError`: `rule_id`, `node_name`, `message`, `severity`
- [x] `GraphStats`: `node_count`, `counts_by_type`, `max_depth`, `link_count`, `orphan_count`
- [x] `DomainDiscoveryResult`, `TopologyDesign`, `TraversalNarrative`, `SearchResult`, `GraphSummary`
- [x] `NodeResult`, `DeleteResult`, `ScaffoldResult`, `GraphValidationReport`

**Acceptance**: All models instantiate correctly; kebab-case validator rejects `CamelCase` and `snake_case`. ✅

### A2 — Implement frontmatter parser ✅
**File**: `src/skill_graph/parser.py`

- [x] `parse_node_file(path: Path) -> NodeSpec` — reads file, parses YAML frontmatter via `python-frontmatter`, returns `NodeSpec`
- [x] `write_node_file(path: Path, node: NodeSpec)` — roundtrip-safe write preserving YAML structure
- [x] `extract_wikilinks(body: str) -> list[WikiLink]` — regex `\[\[([^\]]+)\]\]`, returns list of `(target, context_sentence)`
- [x] `extract_wikilinks` skips code blocks (fenced ` ``` ` and inline `` ` `` )
- [x] `get_wikilink_context(body: str, target: str) -> str | None` — returns the sentence containing `[[target]]`

**Acceptance**: Round-trip parse→write→parse produces identical frontmatter. Wikilinks in code blocks are not extracted. ✅

### A3 — Implement filesystem storage ✅
**File**: `src/skill_graph/storage.py`

- [x] `GraphStorage(base_path: Path)` class
- [x] `list_graphs() -> list[str]` — scans subdirectories of `base_path`
- [x] `graph_exists(name: str) -> bool`
- [x] `list_nodes(graph_name: str) -> list[Path]` — all `.md` files in graph dir
- [x] `get_node_path(graph_name: str, node_name: str) -> Path` — resolves to `nodes/{name}.md` or `SKILL.md`
- [x] `read_node(graph_name: str, node_name: str) -> NodeSpec`
- [x] `write_node(graph_name: str, node: NodeSpec)`
- [x] `delete_node(graph_name: str, node_name: str)`
- [x] `scaffold_graph(graph_name: str)` — creates `graphs/{name}/nodes/` and `references/` dirs + empty `SKILL.md`
- [x] `base_path` defaults to `SKILL_GRAPHS_BASE_PATH` env var, then `./graphs`

**Acceptance**: All CRUD operations produce correct files. `list_nodes` returns only `.md` files. Missing graph raises `GraphNotFoundError`. ✅

### A4 — Unit tests for Phase A ✅
**Files**: `tests/unit/test_models.py`, `tests/unit/test_parser.py`, `tests/unit/test_storage.py`

- [x] Model validation tests (valid + invalid inputs for each model)
- [x] Parser round-trip test
- [x] Parser wikilink extraction (prose, code block, nested, edge cases)
- [x] Storage CRUD tests using `tmp_path` pytest fixture

**Result: 32/32 tests passing** ✅

---

## Phase B – Graph Engine

In-memory networkx graph built from filesystem nodes.

### B1 — Implement SkillGraph ✅
**File**: `src/skill_graph/graph.py`

- [x] `SkillGraph` class wrapping `networkx.DiGraph`
- [x] `load(storage: GraphStorage, graph_name: str) -> SkillGraph` — reads all nodes, builds directed graph with edges from wikilinks + `links` field
- [x] `get_node(name: str) -> NodeSpec`
- [x] `get_neighbors(name: str) -> list[str]` — outbound links
- [x] `get_referrers(name: str) -> list[str]` — inbound links
- [x] `shortest_path(source: str, target: str) -> list[str]`
- [x] `depth_from_root(node_name: str) -> int` — BFS from `SKILL.md` (name: `skill` or `index`)
- [x] `find_cycles() -> list[list[str]]`
- [x] `to_mermaid() -> str` — produces Mermaid `graph TD` diagram
- [x] `to_json() -> dict` — serializable node inventory

### B2 — Implement GraphManager ✅
**File**: `src/skill_graph/graph.py` (same file)

- [x] `GraphManager` class — manages multiple `SkillGraph` instances
- [x] `load_graph(name: str)` — loads or reloads from disk
- [x] `get_graph(name: str) -> SkillGraph` — raises `GraphNotFoundError` if not loaded
- [x] `unload_graph(name: str)`
- [x] `loaded_graphs() -> list[str]`
- [x] Thread-safe: use `asyncio.Lock` per graph for mutations

### B3 — Unit tests for Phase B ✅
**File**: `tests/unit/test_graph.py`

- [x] Graph loads correctly from fixture files
- [x] Edges created from both wikilinks and explicit `links` field
- [x] `depth_from_root` returns correct values for 3-hop graph
- [x] `find_cycles` detects A→B→A
- [x] `to_mermaid` output is valid Mermaid syntax
- [x] `GraphManager.get_graph` raises for unloaded graph

**Result: 47/47 tests passing** ✅

---

## Phase C – Validation Engine

All 7 rules from PROMPT.md Phase 5.

### C1 — Implement validator ✅
**File**: `src/skill_graph/validator.py`

- [x] `Validator` class with `validate(graph: SkillGraph) -> GraphValidationReport`
- [x] Rule 1: No orphan nodes — BFS from root MoC, flag unreachable nodes
- [x] Rule 2: No dead-end MoCs — `map-of-content` nodes with 0 outbound links
- [x] Rule 3: Shared concepts actually shared — `shared-concept` with <2 inbound links
- [x] Rule 4: Wikilinks carry context — parse each `[[link]]`, verify non-empty context sentence
- [x] Rule 5: Leaf skills self-contained — leaf nodes must have ≥1 section with ≥3 lines of non-link prose
- [x] Rule 6: Depth ≤ 4 — flag any node with `depth_from_root > 4`
- [x] Rule 7: Circular dependencies have escape — for each cycle, verify at least one link in the cycle has conditional prose (contains "if", "when", "unless", "only if")
- [x] `validate_single(graph: SkillGraph, node_name: str, rules: list[int]) -> list[ValidationError]`
- [x] Each rule returns list of `ValidationError` with `severity: Literal["error", "warning"]`

### C2 — Test matrix for all 7 rules ✅
**File**: `tests/unit/test_validator.py`

- [x] Each rule: passing fixture (no error) + failing fixture (triggers error)
- [x] Rule 4: test bare `[[link]]` fails; prose-embedded `[[link]]` passes
- [x] Rule 7: A→B→A without conditional prose fails; A→B→A with "if X, follow [[B]]" passes
- [x] `validate` returns empty report for fully valid graph

**Result: 65/65 tests passing** ✅

---

## Phase D – MCP Server + Core Tools

FastMCP server with traversal, authoring, and validation tools.

### D1 — Server skeleton ✅
**File**: `src/skill_graph/server.py`

- [x] `FastMCP("skill-graph-builder")` app instantiation
- [x] Lifespan context manager: initializes `GraphManager` + `GraphStorage` as app state
- [x] `SKILL_GRAPHS_BASE_PATH` env var wired to `GraphStorage`
- [x] Error handling: `GraphNotFoundError` → ToolError; `ValidationError` → structured error

### D2 — Traversal tools ✅
**File**: `src/skill_graph/server.py`

- [x] `list_graphs` tool
- [x] `graph_stats` tool
- [x] `read_node` tool (with `include_body` flag)
- [x] `follow_link` tool (validates link exists in source node before following)
- [x] `search_graph` tool (searches descriptions, body, tags; supports `node_type` filter)

### D3 — Authoring tools ✅
**File**: `src/skill_graph/server.py`

- [x] `create_node` tool (writes file, invalidates graph cache, returns validation warnings)
- [x] `update_node` tool (partial update; only supplied fields are changed)
- [x] `delete_node` tool (with `force` flag; by default refuses if node has inbound links)

### D4 — Validation tools ✅
**File**: `src/skill_graph/server.py`

- [x] `validate_frontmatter` tool (single-node frontmatter check via Pydantic)
- [x] `validate_graph` tool (runs full 7-rule validation; supports `rules` subset)

### D5 — Structure tools ✅
**File**: `src/skill_graph/server.py`

- [x] `scaffold_project` tool (creates directory structure + stub `SKILL.md`)
- [x] `export_graph` tool (json / mermaid / node-inventory formats)

### D6 — Integration tests ✅
**File**: `tests/integration/test_server.py`

- [x] Tool call round-trip: `scaffold_project` → `create_node` → `read_node` → `validate_graph`
- [x] `delete_node` without `force` refuses when inbound links exist
- [x] `follow_link` returns error for non-existent wikilink target
- [x] `search_graph` returns correct results for description and body queries
- [x] Validation errors surfaced correctly in tool response

**Result: 73/73 tests passing** ✅

---

## Phase E – Design & Discovery Tools + Resources + Prompts

Higher-order tools and MCP resources/prompts.

### E1 — Discovery tool ✅
**File**: `src/skill_graph/server.py`

- [x] `discover_domain` tool — takes domain + capabilities, returns `DomainDiscoveryResult` with:
  - Draft node inventory (name, type, purpose for each inferred node)
  - Recommended topology (which nodes link to which)
  - Anti-pattern warnings if capabilities suggest problematic structure

### E2 — Topology tools ✅
**File**: `src/skill_graph/server.py`

- [x] `design_topology` tool — takes `list[NodeSpec]`, validates topology, returns `TopologyDesign` with Mermaid diagram
- [x] `visualize_graph` tool — generates Mermaid or ASCII diagram for an existing graph
- [x] `add_traversal_narrative` tool — given a scenario string, traces likely agent path through graph and returns narrative

### E3 — MCP resources ✅
**File**: `src/skill_graph/server.py`

- [x] `graph://{name}/node/{node}` resource — returns raw Markdown of node
- [x] `graph://{name}/topology` resource — returns JSON node inventory
- [x] `graph://{name}/mermaid` resource — returns Mermaid diagram string

### E4 — MCP prompts ✅
**File**: `src/skill_graph/server.py`

- [x] `domain_discovery` prompt — injects Phase 1 interview structure; args: `graph_name`, `domain`
- [x] `node_authoring_guide` prompt — node-type-specific authoring checklist; arg: `node_type`
- [x] `validation_report` prompt — formats `GraphValidationReport` for human review; arg: `graph_name`

**Result: 73/73 tests passing, 16 tools + 3 resources + 3 prompts registered** ✅

---

## Phase F – Polish, Packaging, Documentation

### F1 — Package configuration ✅
**File**: `pyproject.toml`

- [x] `[project]` metadata: name, version, description, requires-python = ">=3.11"
- [x] Dependencies: `fastmcp>=2.0`, `networkx`, `python-frontmatter`, `pydantic>=2.0`
- [x] Dev dependencies: `pytest`, `pytest-asyncio`, `pytest-cov`
- [x] `[project.scripts]`: `skill-graph-server = "skill_graph.server:main"`

### F2 — FastMCP configuration ✅
**File**: `fastmcp.json`

- [x] Server name, description, version
- [x] Entry point: `src/skill_graph/server.py`
- [x] Environment variable declarations: `SKILL_GRAPHS_BASE_PATH`

### F3 — README + Example Graph ✅
**Files**: `README.md`, `graphs/example/`

- [x] Installation instructions
- [x] MCP client configuration (Claude Code `settings.json` snippet)
- [x] Tool quick-reference table (all 16 tools with one-line descriptions)
- [x] Example: build a graph from scratch end-to-end
- [x] Environment variables reference
- [x] `graphs/example/` — 6-node deployment graph demonstrating all 4 node types

### F4 — Final validation ✅
- [x] All unit tests pass: 65/65
- [x] All integration tests pass: 8/8
- [x] Total: 73/73 tests passing
- [x] `validate_graph` passes on `graphs/example/` — 0 errors, 0 warnings
- [x] Server imports cleanly, 16 tools confirmed registered

**Result: All 73 tests passing, example graph valid, server ready** ✅

---

## Phase G – decompose_skill Tool

LLM-powered decomposition of monolithic Markdown skill files into full skill graphs.

### G1 — DecomposeResult model ✅
**File**: `src/skill_graph/models.py`
- [x] `DecomposeResult`: `graph_name`, `nodes: list[NodeSpec]`, `validation_report: GraphValidationReport | None`, `dry_run: bool`, `batch_errors: list[str]`

### G2 — Sampling helpers and METHODOLOGY_CONTEXT ✅
**File**: `src/skill_graph/server.py`
- [x] `METHODOLOGY_CONTEXT` constant — distilled node types, frontmatter schema, wikilink rules
- [x] `_extract_json_array(text: str) -> list` — handles plain JSON, code fences, embedded arrays, JSON object wrappers; raises `ValueError` with raw text on failure
- [x] `_batch_items(items: list, batch_size: int) -> list[list]` — splits into consecutive batches

### G3 — decompose_skill tool ✅
**File**: `src/skill_graph/server.py`
- [x] Stage 0: input validation (content or file_path required; fail fast if graph exists; batch_size ≥ 1)
- [x] Stage 1: single LLM call returns node inventory JSON (name, type, description, source_heading, links, tags)
- [x] Stage 2: batch LLM calls author each node body (batches of `batch_size`, default 4); `ToolError` re-raised, other failures non-fatal
- [x] Assembly: merge frontmatter + body into `NodeSpec` objects; skips nodes with no body or invalid frontmatter
- [x] Write to disk + run `validate_graph` (unless `dry_run=True`)
- [x] Returns `DecomposeResult.model_dump()`
- [x] Sampling unavailable → `ToolError` with clear message
- [x] Stage 1 JSON failure → fatal `ToolError` with raw response
- [x] Stage 2 batch failure → non-fatal, recorded in `batch_errors` (except ToolError which re-raises)

### G4 — Tests ✅
**Files**: `tests/unit/test_decompose.py`, `tests/integration/test_server.py`
- [x] 10 unit tests for helpers (`_extract_json_array` incl. object-wrapper case, `_batch_items`)
- [x] 6 unit tests for `decompose_skill` (missing args, graph exists, file not found, stage1 failure, dry_run, batch failure)
- [x] 1 integration test: end-to-end mocked sampling → valid graph on disk

**Result: 92/92 tests passing** ✅
