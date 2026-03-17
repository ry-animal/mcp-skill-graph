# Session Notes: Design Decisions

Key architectural decisions for the Skill Graph Builder MCP Server, with rationale and traceability to PRD/TASK_LIST sections.

---

## Decision 1: networkx over custom adjacency list

**Decision**: Use `networkx.DiGraph` as the in-memory graph representation.

**Rationale**: Skill graphs are small (typically 10-50 nodes). networkx provides cycle detection (`nx.find_cycle`), shortest path (`nx.shortest_path`), BFS/DFS traversal, and node/edge attribute storage out of the box. The validation rules in PRD §Validation directly map to networkx algorithms:
- Rule 1 (no orphans) → `nx.descendants(G, root)`
- Rule 6 (depth ≤ 4) → `nx.shortest_path_length(G, root, node)`
- Rule 7 (circular dependencies) → `nx.find_cycle(G)`

A custom adjacency list would require reimplementing these algorithms and offer no benefits for graphs of this scale.

**Traceability**: TASK_LIST §B1, PRD §Tech Stack

---

## Decision 2: No file watching

**Decision**: The server does NOT watch the filesystem for changes. Graphs are loaded on-demand and cached in `GraphManager`. Clients must call `list_graphs` (which triggers reload) or explicitly reload via tool calls after manual edits.

**Rationale**: The primary workflow is MCP-driven — agents create/update nodes through `create_node` and `update_node` tools, which invalidate the cache after each write. File watching adds complexity (OS-specific APIs, debouncing, async event handling) that brings no value when the server itself is the canonical write path. For the rare case of manual filesystem edits, a future `reload_graph` tool can be added.

**Traceability**: TASK_LIST §B2, PRD §Architecture

---

## Decision 3: Module-level GraphManager singleton via FastMCP lifespan

**Decision**: `GraphManager` is instantiated once in FastMCP's lifespan context manager and stored in `mcp.state`. All tools access it via `ctx.request_context.lifespan_context`.

**Rationale**: FastMCP 3.1's lifespan pattern is the correct mechanism for shared server state. A module-level singleton would create hidden global state that complicates testing. The lifespan approach allows:
- Clean initialization/teardown
- Easy injection in tests (swap `GraphManager` with a test double)
- Multiple concurrent tool calls sharing the same loaded graphs safely

```python
@asynccontextmanager
async def lifespan(server: FastMCP):
    storage = GraphStorage(base_path=Path(os.getenv("SKILL_GRAPHS_BASE_PATH", "./graphs")))
    manager = GraphManager(storage)
    yield {"manager": manager, "storage": storage}
```

**Traceability**: TASK_LIST §D1, PRD §Architecture

---

## Decision 4: python-frontmatter over manual YAML parsing

**Decision**: Use the `python-frontmatter` library for all frontmatter read/write operations.

**Rationale**: `python-frontmatter` is purpose-built for YAML+Markdown files:
- Roundtrip-safe: preserves YAML field order and formatting on write
- Handles edge cases: documents without frontmatter, malformed YAML (raises cleanly), multi-document files
- Separates frontmatter metadata from body cleanly without manual `---` delimiter splitting

Manual YAML parsing (`yaml.safe_load` after splitting on `---`) is fragile: it loses field ordering, doesn't handle fences inside the body, and requires custom roundtrip logic.

**Traceability**: TASK_LIST §A2, PRD §Tech Stack

---

## Decision 5: Single-shot `discover_domain` (not a multi-turn conversation)

**Decision**: `discover_domain` is a single tool call that takes all domain parameters at once and returns a `DomainDiscoveryResult`. It is NOT a conversational workflow.

**Rationale**: MCP tools are request/response — there is no mechanism for a tool to "interview" the user across multiple turns. The multi-turn Phase 1 interview in PROMPT.md is delivered instead via the `domain_discovery` MCP prompt, which injects the interview structure into the agent's conversation context. The tool handles the *synthesis* (turning collected answers into a node inventory), while the prompt handles the *discovery* (gathering the answers).

This is the correct MCP architecture: prompts for conversation, tools for computation.

**Traceability**: TASK_LIST §E1, E4, PRD §MCP Tool Inventory (Phase 1), PRD §MCP Prompts

---

## Decision 6: Sentence-level wikilink context extraction

**Decision**: Rule 4 validation ("wikilinks carry context") checks that each `[[link]]` appears within a sentence containing ≥5 words of prose (not just `- [[link]]` or `[[link]]` on its own line).

**Rationale**: PROMPT.md explicitly prohibits bare wikilinks: `See [[rollback]]` is invalid; `If health checks fail, immediately follow [[rollback]] to revert` is valid. The right granularity for this check is the containing sentence, not the line or paragraph. Sentence-level extraction (split on `.!?`) balances precision with implementation simplicity. The threshold of 5 words catches most bare-link patterns while allowing short but meaningful prose like "Use [[rollback]] here."

**Traceability**: TASK_LIST §C1 Rule 4, PRD §Validation Rules Rule 4

---

## Decision 7: `graphs/` as default base path

**Decision**: The default base path for skill graph projects is `./graphs` relative to the working directory. Configurable via `SKILL_GRAPHS_BASE_PATH` env var.

**Rationale**: Keeping `graphs/` in the repo root makes skill graph projects version-controllable alongside the server code. The env var override allows deployment to arbitrary paths (e.g., a shared network drive, a user's `~/.skill-graphs/` directory). This mirrors how other file-based MCP servers (Obsidian MCP, filesystem MCP) handle path configuration.

**Traceability**: TASK_LIST §A3, F2, PRD §Directory Structure

---

## Decision 8: Filesystem + in-memory index (no database)

**Decision**: Markdown files on disk are the source of truth. The networkx graph is a read cache rebuilt from disk. No SQLite, Redis, or other database.

**Rationale**: The files ARE the product — users will git-commit their skill graphs, share them, diff them, and edit them directly. A database would add a sync problem (DB vs files) with no benefit for graphs of this scale. The in-memory index provides query performance that's more than sufficient for 10-100 node graphs without persistence complexity.

**Traceability**: TASK_LIST §B1-B2, PRD §Key Value Propositions ("Version-controllable output")

---

## Decision 9: kebab-case enforcement on node names via Pydantic validation

**Decision**: Node `name` fields must be kebab-case. This is enforced by a Pydantic v2 field validator that rejects names matching `[A-Z]` or `_`.

**Rationale**: Node names double as filenames (`{name}.md`) and wikilink targets (`[[name]]`). Consistent kebab-case prevents filesystem case-sensitivity issues (macOS vs Linux), ensures wikilinks match filenames deterministically, and aligns with common Markdown knowledge base conventions (Obsidian, Foam, etc.).

The validator provides a clear error: `"node-name must be kebab-case (lowercase letters, numbers, hyphens only)"`.

**Traceability**: TASK_LIST §A1, PRD §Frontmatter Schema

---

## Decision 10: Code block filtering in wikilink parser

**Decision**: The wikilink extractor (`parser.py`) skips content inside fenced code blocks (` ```...``` `) and inline code (`` `...` ``) before scanning for `[[link]]` patterns.

**Rationale**: PROMPT.md's node examples include bash code blocks with syntax like `[[service]]` in Kubernetes manifests and configuration templates. Without filtering, the parser would extract false-positive wikilinks from code examples, causing validation failures (Rule 1: orphan node "service") for correctly-authored nodes.

The filtering strategy: strip fenced blocks first (multiline regex), then strip inline code (single-line regex), then apply wikilink pattern. This order matters — a fenced block containing inline backticks would be double-processed without it.

**Traceability**: TASK_LIST §A2, PRD §Validation Rules Rule 1

---

## Implementation Notes (added during build)

- **FastMCP context API**: In the installed FastMCP version, lifespan context is accessed via `ctx.lifespan_context` (not `ctx.request_context.lifespan_context`). PRD showed the longer path — actual API is simpler.
- **fastmcp.exceptions**: `ToolError` is the correct exception class for user-facing tool errors. `from fastmcp.exceptions import ToolError`.
- **MCP resources + lifespan**: Resource handler functions do NOT receive the lifespan context in FastMCP's current API. Resources use `get_default_storage()` directly (reads `SKILL_GRAPHS_BASE_PATH` env var at call time).
- **pyproject.toml fastmcp version**: Pinned to `fastmcp>=2.0` rather than `>=3.1` to match what was available; server works with installed version.
- **ValidationError name collision**: `pydantic.ValidationError` and `skill_graph.models.ValidationError` share a name. Tests import Pydantic's as `PydanticValidationError`.
- **ctx.sample() API**: Returns `SamplingResult` (dataclass from `fastmcp.server.sampling.run`) with `.text: str | None` and `.result`. Tests mock it with `AsyncMock(return_value=SamplingResult(text=..., result=..., history=[]))`.
- **decompose_skill sampling unavailability**: Caught by inspecting the exception message for "sampling" or "not supported". FastMCP raises a generic exception when the client doesn't support sampling — there is no dedicated exception type.
- **METHODOLOGY_CONTEXT**: Inlined constant in server.py. Covers node types, frontmatter schema, wikilink rules. Used as `system_prompt` for both Stage 1 and Stage 2 sampling calls.
- **Stage 1 vs Stage 2 failure modes**: Stage 1 JSON parse failure is fatal (ToolError). Stage 2 batch failures are non-fatal (appended to `batch_errors`) except for ToolError which re-raises — partial results are still returned.
- **_extract_json_array**: Two-pass approach — first tries `json.loads()` directly (catching JSON object wrappers), then falls back to `find`/`rfind` bracket extraction for prose-embedded arrays.

## Open Questions

These items were not resolved during initial planning and may need revisiting during implementation:

- **Rule 5 heuristic**: "Leaf has ≥1 section with ≥3 lines of non-link prose" is a proxy for self-containedness. Should this be a configurable threshold? Or should we require a specific heading (e.g., `## Procedure`)?
- **`discover_domain` intelligence**: The tool returns a draft node inventory. Should this be purely structural inference (from the capabilities list) or should it use an LLM call? For now: purely structural, pattern-matching against the 4 node types.
- **Circular dependency detection in Rule 7**: Checking for conditional prose keywords ("if", "when", "unless") is a heuristic. A graph with an intentional cycle that uses different phrasing will false-positive. Consider making Rule 7 a warning rather than an error.
