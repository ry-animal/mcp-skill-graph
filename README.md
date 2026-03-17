# Skill Graph Builder MCP Server

An MCP server for building, validating, and traversing **graph-structured agent skill systems** — networks of composable Markdown files connected through wikilinks.

Skills are organized as a navigable graph where each node is a standalone Markdown file and edges are semantic wikilinks.

## Installation

```bash
pip install -e ".[dev]"
```

## MCP Client Configuration

Add to your Claude Code `settings.json`:

```json
{
  "mcpServers": {
    "skill-graph-builder": {
      "command": "python",
      "args": ["-m", "skill_graph.server"],
      "env": {
        "SKILL_GRAPHS_BASE_PATH": "/path/to/your/graphs"
      }
    }
  }
}
```

Or using `fastmcp run`:

```json
{
  "mcpServers": {
    "skill-graph-builder": {
      "command": "fastmcp",
      "args": ["run", "src/skill_graph/server.py"],
      "env": {
        "SKILL_GRAPHS_BASE_PATH": "./graphs"
      }
    }
  }
}
```

## Quick Start: Build a Graph from Scratch

```
1. scaffold_project(graph_name="my-domain")
2. discover_domain(graph_name="my-domain", domain="...", capabilities=[...], audience="...")
3. create_node(...) for each node in the inventory
4. validate_graph(graph_name="my-domain")
5. read_node / follow_link / search_graph to traverse
```

## Tool Reference

### Traversal
| Tool | Description |
|------|-------------|
| `list_graphs` | List all managed skill graph projects |
| `graph_stats` | Node counts, depth, link density |
| `read_node` | Read a node (frontmatter + body) |
| `follow_link` | Follow a validated wikilink to another node |
| `search_graph` | Search nodes by query (descriptions, body, tags) |

### Authoring
| Tool | Description |
|------|-------------|
| `create_node` | Create a new node with frontmatter validation |
| `update_node` | Partially update an existing node |
| `delete_node` | Delete a node (refuses if inbound links exist) |

### Validation
| Tool | Description |
|------|-------------|
| `validate_frontmatter` | Validate a single node's frontmatter |
| `validate_graph` | Run all 7 graph integrity rules |

### Structure
| Tool | Description |
|------|-------------|
| `scaffold_project` | Create directory structure for a new graph |
| `export_graph` | Export as JSON, Mermaid, or node inventory table |

### Design & Discovery
| Tool | Description |
|------|-------------|
| `discover_domain` | Generate draft node inventory from domain + capabilities |
| `design_topology` | Validate and diagram a node inventory |
| `visualize_graph` | Generate Mermaid or ASCII diagram of an existing graph |
| `add_traversal_narrative` | Trace agent path through the graph for a scenario |

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SKILL_GRAPHS_BASE_PATH` | `./graphs` | Base directory for skill graph projects |

## Running Tests

```bash
python -m pytest tests/unit/ -v         # Unit tests
python -m pytest tests/integration/ -v  # Integration tests
python -m pytest --cov=skill_graph      # With coverage
```
