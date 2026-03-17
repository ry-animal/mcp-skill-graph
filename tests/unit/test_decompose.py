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


def test_extract_json_array_raises_on_object_wrapper():
    from skill_graph.server import _extract_json_array
    with pytest.raises(ValueError, match="not a JSON array"):
        _extract_json_array('{"nodes": [{"name": "foo"}]}')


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


# ---------------------------------------------------------------------------
# decompose_skill tool unit tests
# ---------------------------------------------------------------------------

import json as _json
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
    with pytest.raises(Exception, match="content|file_path"):
        await decompose_skill(graph_name="my-graph", ctx=ctx)


async def test_decompose_graph_already_exists(storage, manager, validator):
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
    inventory_json = _json.dumps([
        {"name": "skill", "type": "map-of-content", "description": "Entry point.",
         "source_heading": "", "links": ["do-thing"], "tags": []},
        {"name": "do-thing", "type": "leaf-skill", "description": "Does the thing.",
         "source_heading": "## Do The Thing", "links": [], "tags": []},
    ])
    batch_json = _json.dumps([
        {"name": "skill", "body": "# My Skill\n\nUse [[do-thing]] to do the thing."},
        {"name": "do-thing", "body": "## Do The Thing\n\nStep 1. Step 2. Step 3.\nComplete."},
    ])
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
    assert not storage.graph_exists("dry-graph")


async def test_decompose_batch_failure_recorded(storage, manager, validator):
    inventory_json = _json.dumps([
        {"name": "skill", "type": "map-of-content", "description": "Entry.",
         "source_heading": "", "links": ["a", "b", "c", "d", "e"], "tags": []},
        {"name": "a", "type": "leaf-skill", "description": "A.", "source_heading": "## A", "links": [], "tags": []},
        {"name": "b", "type": "leaf-skill", "description": "B.", "source_heading": "## B", "links": [], "tags": []},
        {"name": "c", "type": "leaf-skill", "description": "C.", "source_heading": "## C", "links": [], "tags": []},
        {"name": "d", "type": "leaf-skill", "description": "D.", "source_heading": "## D", "links": [], "tags": []},
        {"name": "e", "type": "leaf-skill", "description": "E.", "source_heading": "## E", "links": [], "tags": []},
    ])
    good_batch = _json.dumps([
        {"name": "skill", "body": "# Skill\n\nUse [[a]] for A."},
        {"name": "a", "body": "## A\n\nDo A. Step 1. Step 2. Complete."},
        {"name": "b", "body": "## B\n\nDo B. Step 1. Step 2. Complete."},
        {"name": "c", "body": "## C\n\nDo C. Step 1. Step 2. Complete."},
    ])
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
    assert len(result["nodes"]) == 4


async def test_decompose_invalid_batch_size(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    with pytest.raises(Exception, match="batch_size"):
        await decompose_skill(
            graph_name="my-graph",
            content="# Some skill\n\nContent.",
            batch_size=0,
            ctx=ctx,
        )


async def test_decompose_sampling_unavailable(storage, manager, validator):
    ctx = make_ctx(storage, manager, validator)
    ctx.sample = AsyncMock(side_effect=RuntimeError("sampling not supported by this client"))
    with pytest.raises(Exception, match="sampling|ctx.sample"):
        await decompose_skill(
            graph_name="my-graph",
            content="# Some skill\n\nContent.",
            ctx=ctx,
        )
