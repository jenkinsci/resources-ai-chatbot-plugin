"""Unit tests for rag.embedding.bm25_indexer.BM25Indexer."""

import json
import os

import pytest

from rag.embedding import bm25_indexer
from rag.embedding.bm25_indexer import BM25Indexer
from rag.vectorstore.vectorstore_utils import VECTOR_STORE_DIR

SPARSE_RETRIEVER = "rag.embedding.bm25_indexer.SparseRetriever"

BM25_SETTINGS = {
    "model": "bm25",
    "min_df": 1,
    "tokenizer": "whitespace",
    "stemmer": "english",
    "stopwords": "english",
    "do_lowercasing": True,
    "do_ampersand_normalization": True,
    "do_special_chars_normalization": True,
    "do_acronyms_normalization": True,
    "do_punctuation_removal": True,
}


CHUNKS = [{"id": "chunk-1", "chunk_text": "Jenkins agent", "metadata": {}, "code_blocks": []}]


@pytest.fixture(name="metadata_file")
def saved_metadata(tmp_path):
    """Write the metadata file that is saved together with a FAISS index."""
    path = tmp_path / "docs_metadata.json"
    path.write_text(json.dumps(CHUNKS), encoding="utf-8")
    return str(path)


def _config(index_name="plugins", file_path="data/plugins_metadata.json"):
    """Build one indexer config mapping a name to a metadata file."""
    return {"index_name": index_name, "file_path": file_path}


def _make_indexer(mocker, configs=None):
    """Create an indexer with a mock logger and the given configs."""
    return BM25Indexer([] if configs is None else configs, mocker.Mock())


def test_init_stores_configs_logger_and_empty_cache(mocker):
    """__init__ keeps the supplied configs and logger and starts with no retrievers."""
    logger = mocker.Mock()
    configs = [_config("plugins"), _config("docs", "docs_metadata.json")]

    indexer = BM25Indexer(configs, logger)

    assert indexer.index_configs == configs
    assert indexer.logger is logger
    assert not indexer.retrievers


def test_init_accepts_empty_config_list(mocker):
    """An empty config list is valid and does not invent retrievers."""
    indexer = _make_indexer(mocker, [])

    assert indexer.index_configs == []
    assert not indexer.retrievers


def test_build_stores_retriever_returned_by_index_config(mocker):
    """build() stores the retriever _index_config returns, keyed by index name."""
    indexer = _make_indexer(mocker, [_config()])
    retriever = mocker.Mock()
    mocker.patch.object(indexer, "_index_config", return_value=retriever)

    indexer.build()

    assert indexer.retrievers == {"plugins": retriever}


def test_build_skips_config_when_index_config_returns_none(mocker):
    """build() does not store a config when indexing returns None."""
    indexer = _make_indexer(mocker, [_config()])
    mocker.patch.object(indexer, "_index_config", return_value=None)

    indexer.build()

    assert not indexer.retrievers


def test_build_keeps_successful_indexes_when_another_returns_none(mocker):
    """A failed config does not drop indexes that were built successfully."""
    configs = [_config("plugins"), _config("docs", "docs_metadata.json")]
    indexer = _make_indexer(mocker, configs)
    plugins = mocker.Mock()
    mocker.patch.object(indexer, "_index_config", side_effect=[plugins, None])

    indexer.build()

    assert indexer.retrievers == {"plugins": plugins}


def test_build_with_empty_configs_does_not_touch_sparse_retriever(mocker):
    """build() with no configs leaves the cache empty and never constructs a retriever."""
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    indexer = _make_indexer(mocker, [])

    indexer.build()

    assert not indexer.retrievers
    sparse_cls.assert_not_called()


def test_build_overwrites_duplicate_index_names(mocker):
    """Later configs with the same index name replace the retriever stored earlier."""
    configs = [_config("plugins", "first.json"), _config("plugins", "second.json")]
    indexer = _make_indexer(mocker, configs)
    first = mocker.Mock()
    second = mocker.Mock()
    mocker.patch.object(indexer, "_index_config", side_effect=[first, second])

    indexer.build()

    assert indexer.retrievers == {"plugins": second}


def test_index_config_returns_none_when_sparse_retriever_unavailable(mocker):
    """_index_config returns None and does not log when SparseRetriever is missing."""
    mocker.patch(SPARSE_RETRIEVER, None)
    indexer = _make_indexer(mocker)

    result = indexer._index_config(_config())  # pylint: disable=protected-access

    assert result is None
    indexer.logger.error.assert_not_called()


def test_index_config_logs_and_returns_none_when_indexing_fails(mocker, metadata_file):
    """Indexing errors are logged and turned into a None retriever."""
    indexer = _make_indexer(mocker)
    instance = mocker.Mock()
    instance.index.side_effect = OSError("disk full")
    sparse_cls = mocker.patch(SPARSE_RETRIEVER, return_value=instance)
    config = _config("docs", metadata_file)

    result = indexer._index_config(config)  # pylint: disable=protected-access

    assert result is None
    sparse_cls.assert_called_once_with(index_name="docs", **BM25_SETTINGS)
    indexer.logger.error.assert_called_once_with(
        "Error in creating the index for %s. Error: %s",
        "docs",
        "disk full",
    )


@pytest.mark.parametrize("content", [None, "[]", "{broken"])
def test_index_config_skips_missing_or_empty_metadata(mocker, tmp_path, content):
    """Without chunks no index is built, so an older one is not overwritten."""
    path = tmp_path / "docs_metadata.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    indexer = _make_indexer(mocker)

    result = indexer._index_config(  # pylint: disable=protected-access
        _config("docs", str(path))
    )

    assert result is None
    sparse_cls.assert_not_called()
    indexer.logger.error.assert_called_with("No chunks to index for %s.", "docs")


def test_index_config_returns_indexed_retriever(mocker, metadata_file):
    """A successful index result is the retriever _index_config returns."""
    indexer = _make_indexer(mocker)
    constructed = mocker.Mock()
    indexed = mocker.Mock()
    constructed.index.return_value = indexed
    mocker.patch(SPARSE_RETRIEVER, return_value=constructed)
    config = _config("docs", metadata_file)

    result = indexer._index_config(config)  # pylint: disable=protected-access

    assert result is indexed


def test_index_config_passes_bm25_settings_and_document_callback(mocker, metadata_file):
    """Indexing uses BM25 settings and maps each chunk id and text into the index."""
    indexer = _make_indexer(mocker)
    constructed = mocker.Mock()
    indexed = mocker.Mock()
    captured = {}

    def index(collection, show_progress, callback):
        captured["show_progress"] = show_progress
        captured["documents"] = [callback(chunk) for chunk in collection]
        return indexed

    constructed.index.side_effect = index
    sparse_cls = mocker.patch(SPARSE_RETRIEVER, return_value=constructed)
    config = _config("docs", metadata_file)

    result = indexer._index_config(config)  # pylint: disable=protected-access

    assert result is indexed
    sparse_cls.assert_called_once_with(index_name="docs", **BM25_SETTINGS)
    assert captured == {
        "show_progress": True,
        "documents": [{"id": "chunk-1", "text": "Jenkins agent"}],
    }


def test_index_config_propagates_constructor_errors(mocker, metadata_file):
    """SparseRetriever construction sits outside the indexing try block."""
    mocker.patch(SPARSE_RETRIEVER, side_effect=RuntimeError("retriever init failed"))
    indexer = _make_indexer(mocker)

    with pytest.raises(RuntimeError, match="retriever init failed"):
        indexer._index_config(  # pylint: disable=protected-access
            _config("docs", metadata_file)
        )

    indexer.logger.error.assert_not_called()


def test_get_returns_none_when_sparse_retriever_unavailable(mocker):
    """get() returns None without reading the cache when SparseRetriever is missing."""
    mocker.patch(SPARSE_RETRIEVER, None)
    indexer = _make_indexer(mocker)
    indexer.retrievers["plugins"] = mocker.Mock()

    assert indexer.get("plugins") is None
    indexer.logger.warning.assert_not_called()


def test_get_returns_cached_retriever_without_loading(mocker):
    """An in-memory retriever is returned and SparseRetriever.load is not called."""
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    indexer = _make_indexer(mocker)
    cached = mocker.Mock()
    indexer.retrievers["plugins"] = cached

    assert indexer.get("plugins") is cached
    sparse_cls.load.assert_not_called()


def test_get_loads_missing_index_from_disk_and_caches_it(mocker):
    """get() loads an uncached index from disk and stores it for later calls."""
    loaded = mocker.Mock()
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    sparse_cls.load.return_value = loaded
    indexer = _make_indexer(mocker)

    first = indexer.get("plugins")  # cache miss: loads from disk
    second = indexer.get("plugins")  # cache hit: must not load again

    assert first is loaded
    assert second is loaded

    sparse_cls.load.assert_called_once_with("plugins")
    assert indexer.retrievers["plugins"] is loaded


def test_get_returns_none_and_warns_when_load_fails(mocker):
    """A missing or unreadable index becomes None and a warning."""
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    sparse_cls.load.side_effect = FileNotFoundError("index not found")
    indexer = _make_indexer(mocker)

    assert indexer.get("missing") is None
    indexer.logger.warning.assert_called_once_with(
        "Index '%s' not found or failed to load: %s",
        "missing",
        "index not found",
    )


def test_get_does_not_cache_failed_load(mocker):
    """A failed load is not cached, so a later get() tries the disk again."""
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    sparse_cls.load.side_effect = FileNotFoundError("index not found")
    indexer = _make_indexer(mocker)

    first = indexer.get("plugins")  # load fails
    second = indexer.get("plugins")  # failure was not cached, so load is retried

    assert first is None
    assert second is None
    assert sparse_cls.load.call_count == 2
    assert "plugins" not in indexer.retrievers


def test_get_empty_index_name_is_forwarded_to_load(mocker):
    """An empty index name is not special-cased; load receives it unchanged."""
    loaded = mocker.Mock()
    sparse_cls = mocker.patch(SPARSE_RETRIEVER)
    sparse_cls.load.return_value = loaded
    indexer = _make_indexer(mocker)

    assert indexer.get("") is loaded
    sparse_cls.load.assert_called_once_with("")
    assert indexer.retrievers[""] is loaded


def test_module_indexer_registers_default_sources():
    """The module indexer reads the metadata saved with each source's FAISS index."""
    configs = bm25_indexer.indexer.index_configs

    assert [config["index_name"] for config in configs] == [
        "plugins",
        "docs",
        "discourse",
    ]
    assert [config["file_path"] for config in configs] == [
        os.path.join(VECTOR_STORE_DIR, "plugins_metadata.json"),
        os.path.join(VECTOR_STORE_DIR, "docs_metadata.json"),
        os.path.join(VECTOR_STORE_DIR, "discourse_metadata.json"),
    ]


@pytest.mark.skipif(bm25_indexer.SparseRetriever is None, reason="retriv is not installed")
def test_indexes_are_stored_next_to_the_faiss_ones():
    """retriv must not use ~/.retriv, which the retrieval cache does not keep."""
    assert os.environ["RETRIV_BASE_PATH"] == os.path.join(VECTOR_STORE_DIR, "bm25")
