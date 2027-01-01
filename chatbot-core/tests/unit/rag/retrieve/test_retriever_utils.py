"""Unit Tests for retrieve_utils module."""

import os
import faiss
import numpy as np
import pytest
from rag.retriever.retriever_utils import load_vector_index, search_index, VECTOR_STORE_DIR

def test_load_vector_index_returns_index_and_metadata(mocker):
    """Test load_vector_index loads index and metadata correctly."""
    mock_logger = mocker.Mock()
    mock_index = mocker.Mock()
    mock_metadata = [{"id": 1}]
    mock_load_index = mocker.patch(
        "rag.retriever.retriever_utils.load_faiss_index",
        return_value=mock_index
    )
    mock_load_metadata = mocker.patch(
        "rag.retriever.retriever_utils.load_metadata",
        return_value=mock_metadata
    )
    source_name = "plugins"

    index, metadata = load_vector_index(mock_logger, source_name)

    expected_index_path = os.path.join(VECTOR_STORE_DIR, f"{source_name}_index.idx")
    expected_metadata_path = os.path.join(VECTOR_STORE_DIR, f"{source_name}_metadata.json")

    mock_load_index.assert_called_once_with(expected_index_path, mock_logger)
    mock_load_metadata.assert_called_once_with(expected_metadata_path, mock_logger)
    assert index == mock_index
    assert metadata == mock_metadata


def test_search_index_invalid_query_vector(mocker):
    """Test search_index returns empty if query vector is invalid."""
    mock_logger = mocker.Mock()
    index = mocker.Mock()
    metadata = [{"id": 1}]
    data, scores = search_index(
        query_vector=None,
        index=index,
        metadata=metadata,
        logger=mock_logger,
        top_k=5
    )
    mock_logger.error.assert_called_once_with("Invalid query vector received.")
    assert not data
    assert not scores


def test_search_index_empty_index(mocker):
    """Test search_index returns empty if index has no vectors."""
    mock_logger = mocker.Mock()
    index = mocker.Mock()
    index.ntotal = 0
    metadata = [{"id": 1}]
    query_vector = np.array([0.1, 0.2], dtype=np.float32)
    data, scores = search_index(
        query_vector=query_vector,
        index=index,
        metadata=metadata,
        logger=mock_logger,
        top_k=3
    )
    mock_logger.warning.assert_called_once_with(
        "FAISS index is empty. No search will be performed."
    )
    assert not data
    assert not scores


def test_search_index_successful(mocker):
    """Test search_index returns top-k results correctly."""
    mock_logger = mocker.Mock()
    index = mocker.Mock()
    index.ntotal = 2
    index.search.return_value = (
        np.array([[0.01, 0.02]], dtype=np.float32),
        np.array([[0, 1]])
    )
    metadata = [{"id": "doc1"}, {"id": "doc2"}]
    query_vector = np.array([0.1, 0.2], dtype=np.float32)

    data, scores = search_index(
        query_vector=query_vector,
        index=index,
        metadata=metadata,
        logger=mock_logger,
        top_k=2
    )

    index.search.assert_called_once()
    assert data == [{"id": "doc1"}, {"id": "doc2"}]
    assert scores == pytest.approx([0.01, 0.02])


def test_search_index_out_of_bounds_index(mocker):
    """Test search_index logs error if FAISS returns invalid index."""
    mock_logger = mocker.Mock()
    index = mocker.Mock()
    index.ntotal = 2
    index.search.return_value = (
        np.array([[0.1, 0.2]]),
        np.array([[0, 5]])
    )
    metadata = [{"id": "doc1"}]
    query_vector = np.array([0.1, 0.2], dtype=np.float32)

    data, scores = search_index(
        query_vector=query_vector,
        index=index,
        metadata=metadata,
        logger=mock_logger,
        top_k=2
    )

    mock_logger.error.assert_called_once()
    assert "out of range" in mock_logger.error.call_args[0][0]
    assert data == [{"id": "doc1"}]
    assert scores == pytest.approx([0.1])


def test_search_index_warns_when_metadata_longer_than_index(mocker):
    """Test search_index warns if metadata has more entries than index.ntotal."""
    mock_logger = mocker.Mock()
    index = mocker.Mock()
    index.ntotal = 1
    index.search.return_value = (
        np.array([[0.1]]),
        np.array([[0]])
    )
    metadata = [{"id": "doc1"}, {"id": "extra_doc"}]
    query_vector = np.array([0.1, 0.2], dtype=np.float32)

    data, scores = search_index(
        query_vector=query_vector,
        index=index,
        metadata=metadata,
        logger=mock_logger,
        top_k=1
    )

    mock_logger.warning.assert_any_call(
        "Index contains %d vectors but metadata has %d entries." \
        " Some results may be missing or inconsistent.",
        1,
        2
    )

    mock_logger.error.assert_not_called()
    assert data == [{"id": "doc1"}]
    assert scores == pytest.approx([0.1])


def test_search_index_ignores_missing_neighbors(mocker):
    """FAISS pads a search with -1 when top_k exceeds the corpus size."""
    index = mocker.Mock(ntotal=1)
    index.search.return_value = (
        np.array([[0.8, -np.inf]]), np.array([[0, -1]])
    )
    metadata = [{"id": 7}]
    data, scores = search_index(np.array([0.1]), index, metadata, mocker.Mock(), 2)
    assert data == metadata
    assert scores == [0.8]


@pytest.mark.parametrize("source_name", ["plugins", "docs", "discourse"])
def test_loaded_index_searches_all_clusters(source_name, mocker, tmp_path):
    """The saved index searches 1 of its 10 clusters, the loaded one searches all 10."""
    vectors = np.random.default_rng(0).random((400, 4), dtype=np.float32)
    saved_index = faiss.index_factory(4, "IVF10,Flat")
    saved_index.train(vectors)
    saved_index.add(vectors)
    faiss.write_index(saved_index, str(tmp_path / f"{source_name}_index.idx"))
    mocker.patch("rag.retriever.retriever_utils.VECTOR_STORE_DIR", str(tmp_path))

    index, _ = load_vector_index(mocker.Mock(), source_name)

    assert saved_index.nprobe == 1
    assert index.nprobe == index.nlist == 10
