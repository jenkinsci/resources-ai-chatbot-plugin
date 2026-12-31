"""Tests for merge_shards evaluation runner."""

import json

import pytest

from tests.eval.runners.merge_shards import collect_shard_outputs, merge_shards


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


@pytest.mark.parametrize(
    ("invalid_entry", "expected_error"),
    [
        (42, "not a JSON object"),
        ({"id": []}, "has no valid id"),
        ({"id": {}}, "has no valid id"),
    ],
)
def test_merge_shards_handles_malformed_source_entries(
    tmp_path, invalid_entry, expected_error
):
    """Malformed source entries should report validation errors without crashing."""
    source_file = tmp_path / "source.json"
    shards_dir = tmp_path / "shards"
    response_file = shards_dir / "shard-0" / "responses.json"
    output_file = tmp_path / "merged.json"
    response_file.parent.mkdir(parents=True)

    valid_entry = {
        "id": "Q1",
        "retrieval_context": ["Test context"],
    }

    source_file.write_text(
        json.dumps([valid_entry, invalid_entry]),
        encoding="utf-8",
    )

    response_file.write_text(
        json.dumps([{**valid_entry, "actual_output": "Test answer"}]),
        encoding="utf-8",
    )

    errors = merge_shards(
        source_file=source_file,
        shards_dir=shards_dir,
        output_file=output_file,
        question_count=2,
        expected_shards=1,
    )

    assert any(expected_error in error for error in errors)
    merged = json.loads(output_file.read_text(encoding="utf-8"))
    assert merged[0]["actual_output"] == "Test answer"


@pytest.mark.parametrize("invalid_source", [{"id": "Q1"}, "invalid"])
def test_merge_shards_rejects_non_array_source(tmp_path, invalid_source):
    """Non-array sources should return a validation error before merging."""
    source_file = tmp_path / "source.json"
    shards_dir = tmp_path / "shards"
    output_file = tmp_path / "merged.json"

    source_file.write_text(
        json.dumps(invalid_source),
        encoding="utf-8",
    )

    errors = merge_shards(
        source_file=source_file,
        shards_dir=shards_dir,
        output_file=output_file,
        question_count=1,
        expected_shards=0,
    )

    assert errors == ["Response file must contain a JSON array."]
    assert not output_file.exists()
