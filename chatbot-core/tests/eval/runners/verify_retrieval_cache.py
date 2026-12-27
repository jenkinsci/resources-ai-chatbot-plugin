"""Verify that every retrieval source has FAISS and BM25 indexes that match its metadata."""

import logging
import os
import sys
from importlib import import_module
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[3]
SOURCES = ("docs", "plugins", "discourse")

if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

# Use test configuration to avoid local LLM initialization.
os.environ.setdefault("PYTEST_VERSION", "eval-runner")

logger = logging.getLogger("eval-verify-retrieval-cache")


def find_cache_errors() -> list[str]:
    """
    Load each source through the production retrievers and check they match.

    Returns:
        list[str]: One message per unusable source, or an empty list.
    """
    load_vector_index = import_module("rag.retriever.retriever_utils").load_vector_index
    bm25_indexer = import_module("rag.embedding.bm25_indexer").indexer

    errors: list[str] = []
    for source in SOURCES:
        try:
            index, metadata = load_vector_index(logger, source)
        except RuntimeError as exc:  # FAISS raises this for missing or corrupt indexes.
            errors.append(f"{source}: index could not be loaded: {exc}")
            continue
        if index is None or metadata is None:
            errors.append(f"{source}: index or metadata could not be loaded")
        elif not isinstance(metadata, list) or not metadata:
            errors.append(f"{source}: metadata is not a non-empty list")
        elif index.ntotal != len(metadata):
            errors.append(
                f"{source}: index has {index.ntotal} vectors "
                f"but metadata has {len(metadata)} entries"
            )
        else:
            bm25_index = bm25_indexer.get(source)
            if bm25_index is None:
                errors.append(f"{source}: BM25 index could not be loaded")
            elif bm25_index.doc_count != len(metadata):
                errors.append(
                    f"{source}: BM25 index has {bm25_index.doc_count} chunks "
                    f"but metadata has {len(metadata)} entries"
                )
    return errors


def main() -> int:
    """
    Verify the retrieval cache from the command line.

    Returns:
        int: Zero when every source is usable, otherwise one.
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    errors = find_cache_errors()
    if errors:
        print("Retrieval cache verification failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"Retrieval cache verified for: {', '.join(SOURCES)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
