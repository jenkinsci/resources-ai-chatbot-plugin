# Documentation for Jenkins Chatbot Plugin

This documentation folder contains resources and instructions related to the development of the RAG-based chatbot plugin for Jenkins.

## Directory Structure

Below is a brief explanation of the key subdirectories:

- `chatbot-core/`: Core logic of the chatbot.
  - `data/`: Data-related files and scripts.
    - `collection/`: Scripts to collect data from Jenkins Docs, Jenkins Plugins, Discourse, Stack Overflow.
    - `preprocessing/`: Scripts to clean and filter the collected data before chunking.
    - `chunking/`: Split processed documents into overlapping chunks.
    - `raw/`: Output directory for collected data.
    - `processed/`: Output directory for cleaned and filtered data.
  - `utils/`: Shared utilities such as logging.
  - `rag/`: Retrieval and indexing.
    - `embedding/`: Scripts to embed the chunks.
    - `vectorstore/`: Scripts to store the embeddings into a vector database.
    - `retriever/`: Scripts to perform the semantic search across the vector database.
    - `graph/`: GraphRAG dependency graph construction and runtime retrieval.
  - `api/`: FastAPI application with HTTP and WebSocket endpoints.
    - `main.py`: Entry point to run the FastAPI app.
    - `routes/`: Defines the HTTP endpoints.
    - `services/`: Handles replies, uploaded files and session memory.
    - `tools/`: Includes retrieval tools and the Jenkinsfile validator.
    - `models/`: Contains schemas and LLM interface.
    - `prompts/`: Utilities for prompt formatting and construction.
    - `config/`: Loads and provides application configuration (YAML-based).
  - `tests/`: Tests for the backend.
    - `eval/`: Evaluation scripts and datasets.
    - `unit/`: Contains the unit tests and the related configuration.
    - `integration/`: Contains the integration tests and the related configuration.
  - `requirements.txt`: Python dependencies.
  - `requirements-cpu.txt`: Python dependencies for CPU-only installations.
- `docs/`: Developer documentation organized by component.
- `frontend/`: Directory for the frontend React application.
- `src/main/java/` and `src/test/java/`: Jenkins plugin code and tests.

## Getting Started

Run Make and Maven commands from the repository root.

Start with the [setup guides](setup/README.md).
For macOS/Apple Silicon contributors, see the [macOS/Apple Silicon Setup Guide](setup/macos.md).
For installing the released plugin and configuring its backend, see the [plugin installation guide](plugin-installation.md).

Documentation for the main chatbot features is available here:

- [API reference](chatbot-core/api/api.md)
- [Frontend guide](frontend/frontend.md)
- [LLM-as-a-Judge evaluation pipeline](chatbot-core/eval/llm-as-a-judge.md)
- [GraphRAG documentation](chatbot-core/rag/graph.md)
- [Diagnosis Agent documentation](chatbot-core/diagnosis-agent.md)
- [Third-party provider integration](chatbot-core/litellm.md)
- [Plugin installation and backend setup](plugin-installation.md)

## Data Pipeline

The pipeline collects data, preprocesses documentation and plugin pages, splits text into chunks,
builds the plugin dependency graph and stores embeddings in per-source FAISS indexes.
[Stack Overflow collection](chatbot-core/data/collection.md) is a separate manual step.

Start at the repository root. Choose **one** of the following workflows based on whether
`chatbot-core/data/raw/update-center.actual.json` exists.

### First run or snapshot refresh

Run these steps in order. Stop if a step fails. The graph command fetches and validates
the Update Center snapshot, then builds the graph from the plugin chunks. The final
step creates the indexes.

```bash
make run-data-collection
make run-data-preprocessing
make run-data-chunking
(cd chatbot-core && PYTHONPATH=. venv/bin/python rag/graph/build_graph_artifacts.py --refresh-update-center)
make run-data-storage
```

### Rebuild with an existing snapshot

`make run-data-pipeline` runs all stages, including collection and graph construction.
It reads the saved snapshot and writes progress to `logs/data-pipeline.log`.
Use it for a separate rebuild only.

```bash
make run-data-pipeline
```

To refresh only the graph when plugin chunks already exist, see the
[graph commands](chatbot-core/rag/graph.md#build-and-refresh-commands).

See [preprocessing](chatbot-core/data/preprocessing.md), [chunking](chatbot-core/data/chunking.md),
[embedding](chatbot-core/rag/embedding.md) and [vector storage](chatbot-core/rag/vectorstore.md)
for individual steps.

## API

Start the backend on the default port (8000).

```bash
make api
```

For request examples and response fields, see the [API reference](chatbot-core/api/api.md).

## User Interface

The React frontend is bundled into the Jenkins plugin during the Maven build.
For local plugin development, start the backend and Jenkins in separate
terminals:

```text
Terminal 1: make api
Terminal 2: mvn hpi:run
```

`mvn hpi:run` builds the frontend and packages it into the plugin
automatically. Use `make build-frontend` only when you need to rebuild the
frontend assets independently while investigating a local development issue.
For standalone development, follow the [frontend setup](frontend/frontend.md#setup-and-use).

## Tests

### Run the application suites

From the repository root, use a POSIX shell with Make, Python 3.12 or 3.13, Node.js and npm.
See the [setup guide](setup/README.md#what-does-setup-backend-do) if you already have a virtual environment.

```bash
PYTEST_VERSION=1 make run-test
```

This runs the following targets in order. You can also run either one on its own.

| Target | What it runs |
| --- | --- |
| `make run-frontend-tests` | Installs frontend dependencies with `npm install` and runs Jest with coverage. |
| `PYTEST_VERSION=1 make run-backend-tests` | Sets up the backend if needed, then runs unit tests followed by integration tests. |

To select the interpreter and CPU dependencies on first setup, use
`PYTEST_VERSION=1 make run-backend-tests PYTHON=python3.12 IS_CPU_REQ=1`.
Setting `PYTEST_VERSION=1` selects `config-testing.yml` before the backend is imported,
so the local chat model stays unloaded. The first run may need network access
to cache the `all-MiniLM-L6-v2` embedding model from Hugging Face.
[Evaluation runs](chatbot-core/eval/llm-as-a-judge.md) are separate.

### Run individual backend suites

Run tests from a full checkout. Some tests read workflow files under `.github/workflows/`
and the tracked `chatbot-core/data/raw/plugin_names.json` list.
After setup, start at the repository root. Use `-rs` to see why tests were skipped.
Provider tests that mock the native bindings require the optional `llama-cpp-python` package.

```bash
cd chatbot-core
. venv/bin/activate
export PYTHONPATH="$PWD"
PYTEST_VERSION=1 pytest -rs tests/unit
PYTEST_VERSION=1 pytest -rs tests/integration
```

To include the [evaluation runner tests](chatbot-core/eval/llm-as-a-judge.md#plugin-specific-retrieval)
in the same run, use `PYTEST_VERSION=1 pytest -rs tests` from `chatbot-core/` instead of the two
individual pytest commands. This does not run a live evaluation.

### Lint the backend

For the separate [Pylint workflow](../.github/workflows/pylint.yml), use a fresh
virtual environment at the repository root and run the following commands.

```bash
python -m pip install -r .github/workflows/requirements-pylint.txt
pylint --disable=import-error,no-name-in-module $(git ls-files '*.py')
```

### Check the frontend

In a new terminal, start at the repository root. The formatting check leaves files unchanged.

```bash
cd frontend
npm ci
npm test
npm run lint
npm run format:check
npm run build
```

### Test the Jenkins plugin

Run the Java tests separately from the repository root with JDK 17 or later and Maven 3.9.6 or later.

```bash
mvn test
```

Maven installs Node.js and npm and builds the frontend during the plugin build.
Run Jest separately to exercise the frontend tests.
