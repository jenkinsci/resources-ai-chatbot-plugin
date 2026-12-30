"""
Utilities for loading the FAISS vector index and performing similarity search
to retrieve relevant document chunks based on a query vector.
"""

import os
from threading import Lock
import numpy as np
from rag.vectorstore.vectorstore_utils import load_faiss_index, load_metadata

VECTOR_STORE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "embeddings")

# index path --> (file change times, index, metadata)
_loaded_indexes = {}
_load_lock = Lock()

def load_vector_index(logger, source_name):
    """
    Load the FAISS index and associated metadata from disk.
    They stay in memory and are read again only after one of the files changes.

    Args:
        logger (logging.Logger): Logger for status and error messages.
        source_name (str): The source name that we want to consider.

    Returns:
        Tuple[faiss.Index, list]: The FAISS index and corresponding metadata list.
    """
    if not source_name.strip():
        logger.warning("No source name provided. Returning empty results.")
        return [], []
    index_path = os.path.join(VECTOR_STORE_DIR, f"{source_name}_index.idx")
    metadata_path = os.path.join(VECTOR_STORE_DIR, f"{source_name}_metadata.json")

    with _load_lock:
        changed_at = [
            os.path.exists(path) and os.path.getmtime(path)
            for path in (index_path, metadata_path)
        ]
        loaded = _loaded_indexes.get(index_path)
        if loaded and loaded[0] == changed_at:
            return loaded[1], loaded[2]

        index = load_faiss_index(index_path, logger)
        metadata = load_metadata(metadata_path, logger)
        if index is not None and metadata is not None:
            _loaded_indexes[index_path] = (changed_at, index, metadata)

    return index, metadata

def search_index(query_vector, index, metadata, logger, top_k):
    """
    Search the FAISS index with a query vector and return the top-k closest metadata results.

    Args:
        query_vector (np.ndarray): A single embedding vector.
        index (faiss.Index): A trained and populated FAISS index.
        metadata (List[dict]): Metadata entries associated with each stored vector.
        top_k (int): Number of nearest neighbors to retrieve.

    Returns:
        List[dict]: A list of metadata entries with squared L2 distances (lower is closer).
    """
    if query_vector is None or not isinstance(query_vector, np.ndarray):
        logger.error("Invalid query vector received.")
        return [], []

    if index.ntotal == 0:
        logger.warning("FAISS index is empty. No search will be performed.")
        return [], []

    if index.ntotal != len(metadata):
        logger.warning(
            "Index contains %d vectors but metadata has %d entries." \
            " Some results may be missing or inconsistent.",
            index.ntotal,
            len(metadata)
        )

    query_vector = np.array(query_vector).astype("float32").reshape(1, -1)
    distances, indices = index.search(query_vector, top_k)
    results = []

    for i in range(len(indices[0])):
        idx = indices[0][i]
        if idx == -1:
            # FAISS pads the result when fewer than top_k neighbors exist.
            continue
        if 0 <= idx < len(metadata):
            results.append({
                "metadata": metadata[idx],
                "score": float(distances[0][i])
            })
        else:
            logger.error("FAISS returned index %d out of range (metadata size: %d)",
                idx,
                len(metadata)
            )

    data = []
    scores = []
    for result in results:
        data.append(result["metadata"])
        scores.append(result["score"])

    return data, scores
