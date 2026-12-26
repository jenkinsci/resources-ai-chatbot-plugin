"""Regression tests for the Stack Exchange CSV export."""

import json

from data.collection.collection_utils import convert_stack_threads as converter


def test_missing_answers_remain_empty_and_literal_na_is_preserved(tmp_path, monkeypatch):
    """Missing cells should not become the literal text nan in the corpus."""
    source = tmp_path / "threads.csv"
    output = tmp_path / "threads.json"
    source.write_text(
        "Question ID,Question Body,Answer Body\n1,Build failed,\n2,Meaning of NA,NA\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(converter, "THREADS_CSV_PATH", source)
    monkeypatch.setattr(converter, "OUTPUT_JSON_PATH", output)
    converter.convert_stack_threads()
    rows = json.loads(output.read_text(encoding="utf-8"))
    assert [row["Answer Body"] for row in rows] == ["", "NA"]
    assert rows[0]["Question ID"] == 1
