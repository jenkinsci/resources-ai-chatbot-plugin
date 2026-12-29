"""Tests for merge_shards evaluation runner."""

import json

import pytest

from tests.eval.runners.merge_shards import collect_shard_outputs


@pytest.mark.parametrize("invalid_entry", [42, "invalid", None, []])
def test_collect_shard_outputs_skips_non_object_entries(
    tmp_path, invalid_entry
):
    """Invalid JSON entries should be reported without crashing."""
    response_file = tmp_path / "shard-0" / "responses.json"
    response_file.parent.mkdir()

    response_file.write_text(
        json.dumps([
            {
                "id": "Q1",
                "actual_output": "Test answer",
                "retrieval_context": ["Test context"],
            },
            invalid_entry,
        ]),
        encoding="utf-8",
    )

    outputs, errors = collect_shard_outputs([response_file])

    assert outputs == {"Q1": "Test answer"}
    assert any("not a JSON object" in error for error in errors)


@pytest.mark.parametrize("invalid_id", [[], {}])
def test_collect_shard_outputs_skips_unhashable_ids(
    tmp_path, invalid_id
):
    """Invalid response IDs should be reported without crashing."""
    response_file = tmp_path / "shard-0" / "responses.json"
    response_file.parent.mkdir()

    response_file.write_text(
        json.dumps([
            {
                "id": "Q1",
                "actual_output": "Test answer",
                "retrieval_context": ["Test context"],
            },
            {
                "id": invalid_id,
                "actual_output": "Invalid answer",
                "retrieval_context": ["Test context"],
            },
        ]),
        encoding="utf-8",
    )

    outputs, errors = collect_shard_outputs([response_file])

    assert outputs == {"Q1": "Test answer"}
    assert any("has no valid id" in error for error in errors)
