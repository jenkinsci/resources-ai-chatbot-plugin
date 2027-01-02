"""The index builder and online queries must share the configured embedding space."""
import importlib
import json
import logging

import pytest
from sentence_transformers import SentenceTransformer, models

from api.config.loader import CONFIG
from rag.retriever import retriever_utils
from rag.retriever.retrieve import get_relevant_documents
from rag.vectorstore import store_embeddings

embedding_module = importlib.import_module("rag.embedding.embed_chunks")


@pytest.mark.parametrize("source", ["plugins", "docs", "discourse"])
def test_index_uses_configured_embedding_model(monkeypatch, tmp_path, source):
    """Build a real FAISS index with two local embedding models of different sizes."""
    logger = logging.getLogger(__name__)
    default_model = SentenceTransformer(
        modules=[models.BoW(["pipeline", "build", "archive"])], device="cpu"
    )
    configured_model = SentenceTransformer(
        modules=[models.BoW(["pipeline", "build", "archive", "stages", "checkout"])],
        device="cpu",
    )
    configured_name = "local-configured-model"
    monkeypatch.setitem(CONFIG["retrieval"], "embedding_model_name", configured_name)
    # Keep the real encoding and FAISS operations; replace only model acquisition
    # to ensure the regression test cannot make network requests.
    monkeypatch.setattr(
        embedding_module, "load_embedding_model",
        lambda name, _logger: configured_model if name == configured_name else default_model,
    )
    monkeypatch.setattr(embedding_module, "PROCESSED_DIR", str(tmp_path))
    monkeypatch.setattr(store_embeddings, "VECTOR_STORE_DIR", str(tmp_path))
    monkeypatch.setattr(retriever_utils, "VECTOR_STORE_DIR", str(tmp_path))
    chunks = [
        {"id": "pipeline", "metadata": {"title": "Pipeline"},
         "chunk_text": "pipeline stages", "code_blocks": []},
        {"id": "archive", "metadata": {"title": "Archive"},
         "chunk_text": "archive build", "code_blocks": []},
        {"id": "checkout", "metadata": {"title": "Checkout"},
         "chunk_text": "checkout", "code_blocks": []},
    ]
    (tmp_path / embedding_module.SOURCE_CHUNK_FILES[source]).write_text(
        json.dumps(chunks), encoding="utf-8"
    )

    store_embeddings.run_indexing(1, 1, logger, source)
    index, _ = retriever_utils.load_vector_index(logger, source)
    assert index.d == configured_model.get_sentence_embedding_dimension()
    results, scores = get_relevant_documents(
        "pipeline stages", configured_model, logger, source, top_k=1
    )
    assert [result["id"] for result in results] == ["pipeline"]
    assert scores == [0.0]
