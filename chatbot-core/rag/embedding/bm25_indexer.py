"""
Module for the Sparse Retriever Class.
"""

import argparse
import os
import warnings

try:
    from retriv import SparseRetriever, set_base_path
except Exception as e:  # pylint: disable=broad-exception-caught
    SparseRetriever = None  # pylint: disable=invalid-name
    warnings.warn(f"retriv is not available. BM25Indexer will be unavailable. Error: {e}")

from api.config.loader import CONFIG
from rag.vectorstore.vectorstore_utils import VECTOR_STORE_DIR, load_metadata
from utils import LoggerFactory

if SparseRetriever is not None:
    # Keep the indexes next to the FAISS ones instead of in ~/.retriv.
    set_base_path(os.path.join(VECTOR_STORE_DIR, "bm25"))

# pylint: disable=too-few-public-methods
class BM25Indexer:
    """
    Class that represents the indexer for the bm25 Sparse Retriever.
    """
    def __init__(self, index_configs, logger):
        """
        Initialize with a list of index configurations.
        Each config should be a dict with keys: 'index_name' and 'file_path'.
        """
        self.logger = logger
        self.index_configs = index_configs
        self.retrievers = {}

    def build(self):
        """
        Builds and stores retrievers by indexing the provided files.
        """
        for config in self.index_configs:
            retriever = self._index_config(config)
            if retriever:
                self.retrievers[config["index_name"]] = retriever

    def _index_config(self, config):
        """
        Indexes the chunks of one metadata file and returns a SparseRetriever object.
        """
        if SparseRetriever is None:
            return None

        index_name = config["index_name"]

        # This metadata is saved with the FAISS index, so both indexes always
        # describe the same chunks and the retriever finds every id it gets.
        chunks = load_metadata(config["file_path"], self.logger)
        if not chunks:
            self.logger.error("No chunks to index for %s.", index_name)
            return None

        sr = SparseRetriever(
            index_name=index_name,
            model="bm25",
            min_df=1,
            tokenizer="whitespace",
            stemmer="english",
            stopwords="english",
            do_lowercasing=True,
            do_ampersand_normalization=True,
            do_special_chars_normalization=True,
            do_acronyms_normalization=True,
            do_punctuation_removal=True
        )
        try:
            sr = sr.index(
                collection=chunks,
                show_progress=True,
                callback=lambda doc: {
                    "id": doc["id"],
                    "text": doc["chunk_text"],
                }
            )

            return sr
        except Exception as e: # pylint: disable=broad-exception-caught
            self.logger.error("Error in creating the index for %s. Error: %s",
                                index_name, str(e))
            return None

    def get(self, index_name: str):
        """
        Loads a SparseRetriever for the given index name.
        If it's already created in this session, returns the cached one.
        Otherwise, loads it from disk.
        """
        if SparseRetriever is None:
            return None

        if index_name in self.retrievers:
            return self.retrievers[index_name]

        try:
            sr = SparseRetriever.load(index_name)
            self.retrievers[index_name] = sr
            return sr
        except Exception as e: # pylint: disable=broad-exception-caught
            self.logger.warning("Index '%s' not found or failed to load: %s", index_name, str(e))
            return None

indexer = BM25Indexer(
        index_configs=[
            {
                "index_name": source,
                "file_path": os.path.join(VECTOR_STORE_DIR, f"{source}_metadata.json"),
            }
            for source in ("plugins", "docs", "discourse")
        ],
        logger= LoggerFactory.instance().get_logger("bm25indexer")
    )

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the BM25 indexes used by hybrid search.")
    parser.add_argument(
        "--source",
        choices=[config["index_name"] for config in indexer.index_configs],
        help="Source to index. If omitted, indexes every source.",
    )
    selected_source = parser.parse_args().source
    if selected_source:
        indexer.index_configs = [
            config for config in indexer.index_configs
            if config["index_name"] == selected_source
        ]
    if not CONFIG["is_test_mode"]:
        indexer.build()
