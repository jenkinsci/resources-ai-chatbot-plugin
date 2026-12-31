"""Unit tests for runtime GraphRAG context assembly."""

import json
from unittest.mock import Mock

import networkx as nx
import pytest

from rag.graph.build_graph_artifacts import run_graph_build
from rag.graph.graph_artifacts import GraphArtifactPaths
from rag.graph.runtime_context import (
    GraphRuntimeContext,
    build_graph_runtime_context,
    load_graph_runtime_context,
)
from rag.graph.graph_retriever import load_query_plugin_lookup
from rag.graph.query_parser import parse_graph_query
from rag.graph.schema import GraphEntityType, GraphRelationType
from rag.graph.triple_extractor import build_plugin_lookup


def build_runtime_context() -> GraphRuntimeContext:
    """Build a minimal loaded runtime context for integration tests."""
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(
        (
            ("blueocean", {"name": "Blue Ocean", "entity_type": GraphEntityType.PLUGIN.value}),
            ("git", {"name": "Git", "entity_type": GraphEntityType.PLUGIN.value}),
        )
    )
    graph.add_edge(
        "blueocean",
        "git",
        relation=GraphRelationType.DEPENDS_ON.value,
        source_chunk_id="chunk-blue-git",
        source_title="Blue Ocean",
        source_data_source="jenkins_plugins_documentation",
        evidence="Blue Ocean depends on Git.",
    )
    return GraphRuntimeContext(
        graph=graph,
        plugin_lookup=build_plugin_lookup(("blueocean", "git")),
        chunk_lookup={
            "chunk-blue-git": {
                "id": "chunk-blue-git",
                "chunk_text": "Blue Ocean depends on Git. Extra setup detail.",
            }
        },
    )


def test_build_graph_runtime_context_formats_retrieved_relations():
    """Append graph relation, evidence, and source chunk to prompt context."""
    result = build_graph_runtime_context(
        "What does Blue Ocean depend on?",
        Mock(),
        runtime_context=build_runtime_context(),
    )

    assert "Blue Ocean DEPENDS_ON Git." in result
    assert "Evidence: Blue Ocean depends on Git." in result
    assert "Context:\nBlue Ocean depends on Git. Extra setup detail." in result


def test_build_graph_runtime_context_falls_back_for_non_graph_query():
    """Return empty context when the parser abstains from a normal query."""
    result = build_graph_runtime_context(
        "How do I configure Blue Ocean?",
        Mock(),
        runtime_context=build_runtime_context(),
    )

    assert result == ""


def test_build_graph_runtime_context_falls_back_for_negated_query():
    """Return empty context when negation makes graph traversal unsafe."""
    result = build_graph_runtime_context(
        "Does Blue Ocean not depend on Git?",
        Mock(),
        runtime_context=build_runtime_context(),
    )

    assert result == ""


@pytest.mark.parametrize(("query", "expected"), [
    ("What does git depend on?", "git DEPENDS_ON credentials."),
    ("What does new-plugin depend on?", "new-plugin DEPENDS_ON git."),
    ("Which plugins depend on new-plugin?", "consumer-plugin DEPENDS_ON new-plugin."),
    ("Does new-plugin depend on git?", "new-plugin DEPENDS_ON git."),
    ("What does new plugin depend on?", "new-plugin DEPENDS_ON git."),
])
def test_retrieve_update_center_only_plugin(tmp_path, query, expected):
    """Recognize plugin IDs added by the Update Center even if absent from the catalog."""
    logger = Mock()
    names = tmp_path / "plugin_names.json"
    chunks = tmp_path / "chunks_plugin_docs.json"
    snapshot = tmp_path / "update-center.actual.json"
    paths = GraphArtifactPaths(
        graph_path=tmp_path / "plugin_graph.json",
        triples_path=tmp_path / "triples.jsonl",
        report_path=tmp_path / "extraction_report.json",
    )
    names.write_text(json.dumps(["git", "credentials", "consumer-plugin"]), encoding="utf-8")
    chunks.write_text("[]", encoding="utf-8")
    snapshot.write_text(json.dumps({"plugins": {
        "git": {"dependencies": [{"name": "credentials"}]},
        "new-plugin": {"dependencies": [{"name": "git"}]},
        "consumer-plugin": {"dependencies": [{"name": "new-plugin"}]},
    }}), encoding="utf-8")

    run_graph_build(names, chunks, paths, logger, snapshot)
    context = load_graph_runtime_context(logger, paths.graph_path, names, chunks)
    assert context is not None
    assert context.graph.has_edge("new-plugin", "git")
    assert "new-plugin" not in json.loads(names.read_text(encoding="utf-8"))
    if query.startswith("Does"):
        plan = parse_graph_query(query, context.plugin_lookup)
        assert plan is not None
        assert plan.direction == "pairwise"
        assert plan.source_entity.entity_id == "new-plugin"
        assert plan.target_entity.entity_id == "git"
    assert expected in build_graph_runtime_context(query, logger, context)



def test_lookup_preserves_catalog_order_and_adds_graph_plugins(tmp_path):
    """Extend the catalog deterministically without reversing existing alias precedence."""
    names = tmp_path / "plugin_names.json"
    names.write_text(json.dumps(["example-plugin", "catalog-only"]), encoding="utf-8")
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(["example", "example-plugin", "graph-only", 42, " "])
    graph.add_node("non-plugin", entity_type="Other")

    lookup = load_query_plugin_lookup(names, graph=graph)

    assert lookup["example"] == ("example-plugin", "example")
    assert lookup["catalog-only"] == ("catalog-only",)
    assert lookup["graph-only"] == ("graph-only",)
    assert "non-plugin" not in lookup
    assert "42" not in lookup
    assert load_query_plugin_lookup(names) == build_plugin_lookup(
        ("example-plugin", "catalog-only")
    )
