"""
Query interface for retrieving the most relevant embedded text chunks using a FAISS vector index.
"""

from rag.embedding.embedding_utils import embed_documents
from rag.retriever.retriever_utils import load_vector_index, search_index
from api.config.loader import CONFIG


def embed_query(query, model, logger):
    """Encode one query for semantic search."""
    return embed_documents([query], model, logger)[0]


# pylint: disable-next=too-many-arguments
def get_relevant_documents(query, model, logger, source_name, top_k=5, *, encode=embed_query):
    """
    Retrieve the top-k most relevant chunks for a given natural language query.

    Args:
        query (str): The input query string.
        model (SentenceTransformer): A loaded SentenceTransformer model.
        logger (logging.Logger): Logger for warnings and file-level updates.
        source_name (str): The source name that we want to consider.
        top_k (int): Number of top results to retrieve. Defaults to 5.
        encode (callable): Query encoder, called only when the source is available.

    Returns:
        tuple[list[dict], list[float]]: Metadata and squared L2 distances (lower is closer).
    """
    if not query.strip():
        logger.warning("Empty query received.")
        return [], []

    index, metadata = load_vector_index(logger, source_name)

    if not index or not metadata:
        return [], []

    query_vector = encode(query, model, logger)
    data, scores = search_index(query_vector, index, metadata, logger, top_k)

    filtered = [(d, s) for d, s in zip(data, scores)
                if s <= CONFIG["retrieval"]["semantic_threshold"]]
    filtered_data, filtered_scores = zip(*filtered) if filtered else ([], [])

    return list(filtered_data), list(filtered_scores)
