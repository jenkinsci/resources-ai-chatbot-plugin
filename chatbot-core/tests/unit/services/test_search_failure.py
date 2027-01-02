"""Unit tests for chat answers when a search source or the plugin graph fails."""

import json
import logging
import faiss
import numpy as np
import pytest
from api.config.loader import CONFIG
from api.services.chat_service import retrieve_context
from rag.graph.runtime_context import load_graph_runtime_context


@pytest.fixture(name="search_data")
def fixture_search_data(tmp_path, mocker):
    """Write a small real FAISS index and its metadata for every source."""
    mocker.patch("rag.retriever.retriever_utils.VECTOR_STORE_DIR", str(tmp_path))
    mocker.patch(
        "rag.retriever.retrieve.embed_documents",
        return_value=[np.zeros(4, dtype="float32")],
    )
    mocker.patch(
        "api.services.chat_service.build_graph_runtime_context", return_value="Graph context")
    for source_name in CONFIG["tool_names"].values():
        write_index(tmp_path / f"{source_name}_index.idx", dimension=4)
        (tmp_path / f"{source_name}_metadata.json").write_text(
            json.dumps([{"id": "1", "chunk_text": f"{source_name} text", "code_blocks": []}]),
            encoding="utf-8",
        )
    return tmp_path


def write_index(path, dimension):
    """Save a FAISS index that holds one vector."""
    index = faiss.IndexFlatL2(dimension)
    index.add(np.zeros((1, dimension), dtype="float32"))  # pylint: disable=no-value-for-parameter
    faiss.write_index(index, str(path))


def truncate_index(search_data):
    """Leave half of the docs index, as an interrupted copy does."""
    path = search_data / "docs_index.idx"
    content = path.read_bytes()
    path.write_bytes(content[:len(content) // 2])


def empty_index(search_data):
    """Leave a docs index of zero bytes."""
    (search_data / "docs_index.idx").write_bytes(b"")


def overwrite_index(search_data):
    """Fill the docs index with bytes that are not an index."""
    (search_data / "docs_index.idx").write_bytes(b"x" * 500)


def change_index_dimension(search_data):
    """Replace the docs index with one built by another embedding model."""
    write_index(search_data / "docs_index.idx", dimension=8)


def change_metadata_shape(search_data):
    """Replace the docs metadata with valid JSON of another shape."""
    (search_data / "docs_metadata.json").write_text('["text"]', encoding="utf-8")


@pytest.fixture(name="api_log")
def fixture_api_log(caplog, monkeypatch):
    """Capture the errors of the "API" logger, which does not propagate by default."""
    monkeypatch.setattr(logging.getLogger("API"), "propagate", True)
    caplog.set_level(logging.ERROR)
    return caplog


@pytest.mark.parametrize("damage, error", [
    (truncate_index, "RuntimeError"),
    (empty_index, "RuntimeError"),
    (overwrite_index, "RuntimeError"),
    (change_index_dimension, "AssertionError"),
    (change_metadata_shape, "AttributeError"),
])
def test_retrieve_context_skips_damaged_source(search_data, damage, error, api_log):
    """Test that one damaged source is logged and the others are still used."""
    damage(search_data)

    result = retrieve_context("How do I configure a webhook?")

    assert result == (
        "[Source: plugins]\nplugins text\n\n"
        "[Source: discourse]\ndiscourse text\n\n"
        "Graph context"
    )
    assert f"Search in source 'docs' failed ({error})" in api_log.text


@pytest.mark.usefixtures("search_data")
def test_retrieve_context_survives_damaged_graph(tmp_path, mocker, api_log):
    """Test that documents are still used when the graph file has the wrong shape."""
    graph_path = tmp_path / "plugin_graph.json"
    graph_path.write_text("[]", encoding="utf-8")
    mocker.patch(
        "api.services.chat_service.build_graph_runtime_context",
        side_effect=lambda query, logger: load_graph_runtime_context(
            logger, graph_path=graph_path),
    )

    result = retrieve_context("What does git depend on?")

    assert result == "\n\n".join(
        f"[Source: {name}]\n{name} text" for name in CONFIG["tool_names"].values())
    assert "GraphRAG lookup failed (AttributeError)" in api_log.text


def test_retrieve_context_all_sources_fail(mock_get_relevant_documents, mocker, api_log):
    """Test that a total failure is logged, without repeating the user's message."""
    def fail(query, *_args, **_kwargs):
        raise ValueError(f"cannot process {query}")

    mock_get_relevant_documents.side_effect = fail
    mocker.patch("api.services.chat_service.build_graph_runtime_context", side_effect=fail)

    result = retrieve_context("Why does my token hunter2 fail?")

    assert result == CONFIG["retrieval"]["empty_context_message"]
    assert "failed searches: plugins, docs, discourse, plugin graph" in api_log.text
    assert "hunter2" not in api_log.text


def test_retrieve_context_reports_broken_config(mock_get_relevant_documents, monkeypatch):
    """Test that a missing setting is raised before any search runs."""
    mock_get_relevant_documents.return_value = ([], [])
    monkeypatch.delitem(CONFIG["retrieval"], "top_k_docs")

    with pytest.raises(KeyError, match="top_k_docs"):
        retrieve_context("Any question")

    mock_get_relevant_documents.assert_not_called()
