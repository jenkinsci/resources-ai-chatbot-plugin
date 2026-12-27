"""Tests that evaluations only run against a retrieval cache this branch can read."""

import json
import pickle
import sys
from pathlib import Path
from types import SimpleNamespace

import faiss
import numpy as np
import pytest
import yaml

from rag.embedding.bm25_indexer import indexer
from rag.retriever import retriever_utils
from tests.eval.runners import generate_responses, get_retrieval_cache_run
from tests.eval.runners.verify_retrieval_cache import SOURCES, find_cache_errors

WORKFLOWS = Path(__file__).parents[3] / ".github" / "workflows"
EMPTY_CONTEXT = (
    "[Result of the search tool search_jenkins_docs]:\nNo context available.\n\n"
    "[Result of the search tool search_stackoverflow_threads]:\nNothing relevant"
)


@pytest.fixture(name="cache_dir")
def valid_cache(monkeypatch, tmp_path):
    """Write a matching index and JSON metadata pair for every source."""
    monkeypatch.setattr(retriever_utils, "VECTOR_STORE_DIR", str(tmp_path))
    monkeypatch.setattr(indexer, "get", lambda _source: SimpleNamespace(doc_count=2))
    for source in SOURCES:
        index = faiss.IndexFlatL2(2)
        index.add(np.eye(2, dtype="float32"))  # pylint: disable=no-value-for-parameter
        faiss.write_index(index, str(tmp_path / f"{source}_index.idx"))
        (tmp_path / f"{source}_metadata.json").write_text(
            json.dumps([{"id": "a"}, {"id": "b"}]), encoding="utf-8"
        )
    return tmp_path


def test_matching_cache_is_accepted(cache_dir):
    """Accept a complete cache."""
    assert cache_dir.exists()
    assert not find_cache_errors()


def test_legacy_pickle_cache_is_rejected(cache_dir):
    """Reject the layout that made evaluations run without any documents."""
    for source in SOURCES:
        (cache_dir / f"{source}_metadata.json").unlink()
        (cache_dir / f"{source}_metadata.pkl").write_bytes(pickle.dumps([{"id": "a"}]))

    assert len(find_cache_errors()) == len(SOURCES)


@pytest.mark.parametrize("content", [b"[]", b"{}", b'[{"id": "a"}]', b"{broken", b"\x80\x04"])
def test_unusable_metadata_is_rejected(cache_dir, content):
    """Reject empty, mismatched and corrupt metadata for a single source."""
    (cache_dir / "docs_metadata.json").write_bytes(content)

    errors = find_cache_errors()

    assert len(errors) == 1
    assert errors[0].startswith("docs:")


@pytest.mark.parametrize("content", [None, b"not an index"])
def test_unusable_index_is_rejected(cache_dir, content):
    """Report missing and corrupt FAISS files instead of crashing."""
    path = cache_dir / "plugins_index.idx"
    path.unlink()
    if content is not None:
        path.write_bytes(content)

    errors = find_cache_errors()

    assert len(errors) == 1
    assert errors[0].startswith("plugins:")


@pytest.mark.parametrize("bm25_index, message", [
    (None, "BM25 index could not be loaded"),
    (SimpleNamespace(doc_count=1), "BM25 index has 1 chunks but metadata has 2 entries"),
])
def test_unusable_bm25_index_is_rejected(cache_dir, monkeypatch, bm25_index, message):
    """Reject a cache whose keyword index is missing or built from other chunks."""
    assert cache_dir.exists()
    monkeypatch.setattr(indexer, "get", lambda _source: bm25_index)

    assert find_cache_errors() == [f"{source}: {message}" for source in SOURCES]


def test_cache_name_matches_build_workflow():
    """The resolver must look for the name that scheduled builds upload."""
    name = get_retrieval_cache_run.default_artifact_name()
    workflow = yaml.safe_load(
        (WORKFLOWS / "build-retrieval-cache.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["build-retrieval-cache"]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "cache-name")

    assert f'artifact_name="{name}"' in script


@pytest.mark.parametrize(
    "legacy_name", ["retrieval-vector-database", "retrieval-vector-database-json"]
)
def test_legacy_artifact_name_is_not_reused(monkeypatch, legacy_name):
    """A cache published before the current layout must trigger a rebuild."""
    legacy = {
        "name": legacy_name,
        "expired": False,
        "workflow_run": {"id": 1},
    }
    monkeypatch.setattr(
        get_retrieval_cache_run, "list_repository_artifacts", lambda *_args: [legacy]
    )

    with pytest.raises(RuntimeError, match="No reusable"):
        get_retrieval_cache_run.resolve_run_id(
            "owner/repo", get_retrieval_cache_run.default_artifact_name(), "token"
        )


@pytest.mark.parametrize(
    "contexts, succeeds",
    [
        ([EMPTY_CONTEXT, EMPTY_CONTEXT], False),
        ([EMPTY_CONTEXT, EMPTY_CONTEXT + "\n\nInstall the Git plugin."], True),
    ],
)
def test_retrieval_only_requires_document_content(monkeypatch, tmp_path, contexts, succeeds):
    """Stop before answer generation when every question got fallback text."""
    entries = [{"id": str(i), "retrieval_context": [c]} for i, c in enumerate(contexts)]
    monkeypatch.setattr(generate_responses, "generate_responses", lambda **_kwargs: entries)
    monkeypatch.setattr(
        sys,
        "argv",
        ["generate", "--retrieval-only", "--responses", str(tmp_path / "responses.json")],
    )

    if succeeds:
        generate_responses.main()
    else:
        with pytest.raises(RuntimeError, match="No question retrieved"):
            generate_responses.main()
