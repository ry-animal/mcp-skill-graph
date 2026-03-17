"""Parser utilities for Skill Graph node files (Markdown + YAML frontmatter)."""

from __future__ import annotations

import re
from pathlib import Path

import frontmatter

from skill_graph.models import NodeFrontmatter, NodeSpec, WikiLink

# ---------------------------------------------------------------------------
# Regex constants
# ---------------------------------------------------------------------------

# Matches fenced code blocks: ``` ... ``` (possibly with a language tag)
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)

# Matches inline code spans: `...`
_INLINE_CODE_RE = re.compile(r"`[^`]+`")

# Matches wikilinks: [[target]]
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")

# Sentence boundary: split on . ! ? followed by whitespace or end-of-string
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?])(?:\s+|$)")


# ---------------------------------------------------------------------------
# parse_node_file
# ---------------------------------------------------------------------------


def parse_node_file(path: Path) -> NodeSpec:
    """Read a Markdown node file and return a NodeSpec.

    Raises:
        ValueError: If required frontmatter fields are missing or invalid.
        FileNotFoundError: If *path* does not exist.
    """
    post = frontmatter.load(str(path))
    metadata = post.metadata

    required_fields = ("name", "description", "type")
    missing = [f for f in required_fields if f not in metadata]
    if missing:
        raise ValueError(
            f"Node file '{path}' is missing required frontmatter fields: "
            + ", ".join(missing)
        )

    try:
        fm = NodeFrontmatter(
            name=metadata["name"],
            description=metadata["description"],
            type=metadata["type"],
            links=metadata.get("links", []),
            tags=metadata.get("tags", []),
        )
    except Exception as exc:
        raise ValueError(
            f"Node file '{path}' has invalid frontmatter: {exc}"
        ) from exc

    return NodeSpec(frontmatter=fm, body=post.content, file_path=path)


# ---------------------------------------------------------------------------
# write_node_file
# ---------------------------------------------------------------------------


def write_node_file(path: Path, node: NodeSpec) -> None:
    """Write a NodeSpec to *path* as a Markdown file with YAML frontmatter.

    Creates parent directories if needed. Roundtrip-safe: parse→write→parse
    produces identical frontmatter.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    post = frontmatter.Post(node.body)
    fm = node.frontmatter

    post["name"] = fm.name
    post["description"] = fm.description
    post["type"] = fm.type.value  # store the string value, not the Enum object
    post["links"] = list(fm.links)
    post["tags"] = list(fm.tags)

    path.write_text(frontmatter.dumps(post), encoding="utf-8")


# ---------------------------------------------------------------------------
# extract_wikilinks
# ---------------------------------------------------------------------------


def extract_wikilinks(body: str) -> list[WikiLink]:
    """Extract all wikilinks from *body*, skipping code blocks.

    Fenced code blocks (```...```) and inline code (``...``) are stripped
    before scanning so that code examples do not produce false-positive links.
    Context is retrieved from the original *body* text.
    """
    # Strip fenced code blocks first (may contain inline backticks)
    stripped = _FENCED_CODE_RE.sub("", body)
    # Then strip inline code spans
    stripped = _INLINE_CODE_RE.sub("", stripped)

    links: list[WikiLink] = []
    for match in _WIKILINK_RE.finditer(stripped):
        target = match.group(1)
        context = get_wikilink_context(body, target)
        links.append(WikiLink(target=target, context=context))

    return links


# ---------------------------------------------------------------------------
# get_wikilink_context
# ---------------------------------------------------------------------------


def get_wikilink_context(body: str, target: str) -> str | None:
    """Return the sentence in *body* that contains ``[[target]]``.

    Splits on sentence boundaries (.!? followed by whitespace or end-of-string).
    Returns the sentence stripped of leading/trailing whitespace, or ``None``
    if the wikilink is not found in *body*.
    """
    needle = f"[[{target}]]"

    # Split body into sentences; keep delimiters by splitting on boundaries
    sentences = _SENTENCE_BOUNDARY_RE.split(body)

    for sentence in sentences:
        if needle in sentence:
            return sentence.strip()

    return None
