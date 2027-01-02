# Retriever

The default [retrieval settings](../../../chatbot-core/api/config/config.yml) keep
semantic matches with squared L2 distance at most 1.5 and keyword matches with
a BM25 score of at least 2. The two cutoffs apply independently.

The retriever module enables querying the FAISS vector index to find the most semantically relevant document chunks based on a natural language input. This phase is responsible for fetching context-rich results from the indexed embedding space, which are then used to inform the chatbot’s responses.

For supported plugin dependency and conflict questions, the runtime can also append GraphRAG relationship context to the semantic results. See the [GraphRAG plugin dependency graph guide](graph.md) for the graph sources, query planning, evidence, and fallback behavior.

All related scripts are located under: `chatbot-core/rag/retriever/`

## Script: `retrieve.py`

### Purpose

Given a query string, this script:
- Loads the same SentenceTransformer model used during indexing
- Loads the FAISS vector index and associated metadata
- Embeds the query into a vector
- Searches the index to retrieve the top `k` most relevant chunks
- Returns the matched results and their squared L2 distances (lower is closer)

> **Note**: This script is not meant to be executed directly, but rather imported and called from another module

## Script: `retriever_utils.py`

### Purpose

Provides helper functions for:
- Loading the FAISS index and associated metadata from disk
- Performing vector search using a query embedding

## Script: `retriever_bm25.py`

### Purpose

Provides the keyword-based (BM25) side of hybrid search. Given a query and a source name, it:
- Loads the BM25 index for that source and the associated metadata
- Searches the index for the top `k` chunks
- Keeps only the results whose score reaches the configured keyword threshold
