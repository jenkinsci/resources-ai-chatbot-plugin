# Embedding

The embedding-related scripts are located in: `chatbot-core/rag/embedding/`

This phase converts preprocessed and chunked text documents into dense vector representations using a transformer-based model. These embeddings are later stored in a vector database to support semantic search and retrieval for the chatbot.

> **Note**: These scripts are not standalone entry points and are used as utility modules by downstream indexing and retrieval components.

---

## Model Used

- **Model**: `sentence-transformers/all-MiniLM-L6-v2`  
  This lightweight embedding model offers a good trade-off between speed and semantic performance. The vector's output dimension is 384.

---

## Script: `embed_chunks.py`

### Purpose

`embed_chunks(logger, chunk_files=None)` reads the selected files in `chatbot-core/data/processed/`.
By default it uses the files mapped in `SOURCE_CHUNK_FILES` for plugins, documentation and Discourse.
The [indexing script](vectorstore.md#to-run) passes one source at a time. It returns two values.

- A list of embedding vectors
- The corresponding metadata (including code blocks)

## Script: `embedding_utils.py`

### Purpose

Provides utility functions for loading and using SentenceTransformer models.

#### Key Functions

- **`load_embedding_model(model_name, logger)`**  
  Loads a SentenceTransformer model by name.

- **`embed_documents(texts, model, logger, batch_size=32)`**  
  Encodes a list of text strings into dense vectors. Supports batching and shows a progress bar during embedding.

## Script: `bm25_indexer.py`

### Purpose

Builds and loads the keyword-based (BM25) indexes used by hybrid search, using the `SparseRetriever` from the `retriv` library.

#### Key Methods

- **`BM25Indexer.build()`**  
  Indexes each configured chunk file and caches the resulting retrievers by index name.

- **`BM25Indexer.get(index_name)`**  
  Returns the cached retriever for an index, or loads it from disk if it was built earlier.

If `retriv` is not installed, the indexer is disabled and keyword search returns no results.
