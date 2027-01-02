# Vector Store

The vector store module is responsible for building, saving, and loading a **FAISS index** along with associated metadata for later retrieval. All logic related to persistent vector storage lives in: `chatbot-core/rag/vectorstore/`

This phase follows the **embedding** step and precedes the **retrieval** phase. It stores the document embeddings in a FAISS **IVF (Inverted File) index** to allow fast approximate nearest-neighbor search. Indeed, it trades off some accuracy for faster retrieval.

## Index Type

- **FAISS Index**: `IndexIVFFlat` with `L2` distance
- **Clusters (`nlist`)**: 256
- **Clusters probed per search (`nprobe`)**: 20

## Script: `store_embeddings.py`

### Purpose

Builds a separate FAISS index and metadata file for each selected source.

### To Run

After chunking, run `make run-data-storage` from the repository root to index all three sources.
For just one source, run a target such as `make run-data-storage-docs` or use the script directly.

```bash
cd chatbot-core
. venv/bin/activate
PYTHONPATH=. python rag/vectorstore/store_embeddings.py --source docs
```

Choose `docs`, `plugins` or `discourse` for `--source`. Omit the option to process all three.
For each selected source the script performs these steps.

- Load the processed chunk file for that source
- Compute embeddings using the `all-MiniLM-L6-v2` SentenceTransformer model
- Build a FAISS IVF index (with `nlist=256`, `nprobe=20`)
- Save:
  - `{source}_index.idx` to `data/embeddings/`
  - `{source}_metadata.json` to `data/embeddings/`

> **Upgrading**: Older versions stored metadata in `{source}_metadata.pkl`. Those files are no longer read, so rebuild the embeddings with the command above and delete the old `.pkl` files.

## Script: `vectorstore_utils.py`

### Purpose

Provides utility functions for **saving and loading**:
- FAISS index files
- Metadata associated with each vector
