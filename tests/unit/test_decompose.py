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
