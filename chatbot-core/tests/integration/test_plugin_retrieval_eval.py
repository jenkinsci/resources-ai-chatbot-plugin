"""Exercise plugin filtering through the evaluation runner and production tool executor."""

import json
from pathlib import Path

import pytest

from api.tools import tools
from tests.eval.runners.generate_responses import generate_responses, load_seed_records


DATASET = Path(__file__).parents[1] / "eval" / "datasets" / "plugin_retrieval.json"


def _retrieval_results(*, source_name, **_kwargs):
    """Return fixed FAISS and BM25 candidates so ranking is independent of index updates."""
    if source_name != tools.CONFIG["tool_names"]["plugins"]:
        return [], [], [], []

    def chunks(*names):
        return [
            {
                "id": name,
                "chunk_text": name,
                "metadata": {"title": "git-client" if name == "implementations" else "git"},
            }
            for name in names
        ]

    # The git-client hit leads both lists. Dropping it without its score in either
    # list promotes credentials above branches for the git query.
    return (
        chunks("implementations", "checkout", "branches", "credentials", "tags"),
        [0.01, 0.40, 0.50, 0.75, 1.00],
        chunks("implementations", "credentials", "branches", "checkout", "tags"),
        [18, 10, 8, 4, 3],
    )


def test_plugin_retrieval_eval(monkeypatch):
    """Check the ranked plugin context delivered to the evaluation for each seed."""
    monkeypatch.setattr(tools, "build_graph_runtime_context", None)
    monkeypatch.setattr(tools, "retrieve_documents", _retrieval_results)
    monkeypatch.setitem(tools.retrieval_config, "top_k_plugins", 5)

    responses = generate_responses(DATASET, allow_empty_retrieval=False, generation_config=None)
    rankings = {}
    for response in responses:
        context = response["retrieval_context"][0]
        plugin_context = context.split("[Result of the search tool search_plugin_docs]:")[1]
        rankings[response["id"]] = plugin_context.split("[Result of the search tool")[0].split()

    assert rankings == {
        "git-checkout": ["branches", "credentials", "checkout", "tags"],
        "git-implementations": ["implementations"],
        "unfiltered-checkout": ["implementations", "branches", "credentials", "checkout", "tags"],
    }


@pytest.mark.parametrize("plugin_name", ["  ", 42])
def test_invalid_plugin_name_reports_case_id(tmp_path, plugin_name):
    """Reject malformed plugin selectors instead of silently skipping the filter."""
    dataset = tmp_path / "cases.json"
    metadata = {"id": "bad-plugin", "plugin_name": plugin_name}
    dataset.write_text(json.dumps([{"input": "Git", "additional_metadata": metadata}]),
                       encoding="utf-8")

    with pytest.raises(ValueError, match="bad-plugin: plugin_name"):
        load_seed_records(dataset)
