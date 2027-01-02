"""Tests for graph artifacts that must travel with a retrieval cache."""

import hashlib
import json
from unittest.mock import Mock

import networkx as nx
import pytest
from networkx.readwrite import json_graph
from rag.graph import runtime_context

from tests.eval.runners.verify_retrieval_cache import (
    GRAPH_CACHE_FILES,
    MANIFEST_PATH,
    find_graph_cache_errors,
    write_graph_manifest,
)


@pytest.fixture(name="graph_cache")
def valid_graph_cache(tmp_path):
    """Build the small runtime bundle rather than mocking the graph loader."""
    graph = nx.MultiDiGraph()
    graph.add_node("git", name="git", entity_type="PLUGIN")
    graph.add_node("git-client", name="git-client", entity_type="PLUGIN")
    graph.add_edge(
        "git", "git-client", relation="DEPENDS_ON", source_chunk_id="git-doc",
        source_title="Git", source_data_source="jenkins_plugins_documentation",
        evidence="git depends on git-client.",
    )
    contents = [
        json_graph.node_link_data(graph, edges="edges"),
        ["git", "git-client"],
        [{
            "id": "git-doc",
            "chunk_text": "git depends on git-client.",
            "metadata": {"title": "Git", "data_source": "jenkins_plugins_documentation"},
        }],
        {"plugins": {"git": {"dependencies": [{"name": "git-client"}]}}},
        ["git"],
    ]
    for name, content in zip(GRAPH_CACHE_FILES, contents):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content), encoding="utf-8")
    snapshot_sha256 = hashlib.sha256((tmp_path / GRAPH_CACHE_FILES[3]).read_bytes()).hexdigest()
    write_graph_manifest(tmp_path, snapshot_sha256)
    return tmp_path, snapshot_sha256


def test_complete_graph_cache_loads_through_runtime(graph_cache):
    """Accept a complete graph bundle with matching recorded inputs."""
    assert not find_graph_cache_errors(*graph_cache)


def test_incomplete_lookup_is_rejected_even_with_matching_manifest(graph_cache):
    """Checksums alone cannot certify a catalog from a different source."""
    root, snapshot_sha256 = graph_cache
    (root / GRAPH_CACHE_FILES[1]).write_text('["git"]', encoding="utf-8")
    write_graph_manifest(root, snapshot_sha256)
    assert find_graph_cache_errors(root, snapshot_sha256) == [
        "graph: plugin lookup does not match the pinned snapshot"
    ]


def test_evaluation_lookup_override_leaves_default_and_explicit_paths_intact(
    graph_cache, monkeypatch
):
    """The graph evaluation setting must not replace ordinary document lookup."""
    root, _ = graph_cache
    default = root / "data/raw/plugin_names.json"
    graph_names = root / GRAPH_CACHE_FILES[1]
    monkeypatch.setattr(runtime_context, "DEFAULT_PLUGIN_NAMES_PATH", default)
    monkeypatch.delenv("GRAPH_PLUGIN_NAMES_PATH", raising=False)
    paths = {"graph_path": root / GRAPH_CACHE_FILES[0],
             "chunks_path": root / GRAPH_CACHE_FILES[2]}
    ordinary = runtime_context.load_graph_runtime_context(Mock(), **paths)
    assert "git-client" not in ordinary.plugin_lookup
    monkeypatch.setenv("GRAPH_PLUGIN_NAMES_PATH", str(graph_names))
    evaluation = runtime_context.load_graph_runtime_context(Mock(), **paths)
    assert "git-client" in evaluation.plugin_lookup
    explicit = runtime_context.load_graph_runtime_context(
        Mock(), plugin_names_path=default, **paths
    )
    assert explicit is ordinary


@pytest.mark.parametrize("name", GRAPH_CACHE_FILES)
def test_missing_graph_companion_is_rejected(graph_cache, name):
    """A vector cache cannot conceal a missing graph input through fallback."""
    root, snapshot_sha256 = graph_cache
    (root / name).unlink()

    assert any(name in error for error in find_graph_cache_errors(root, snapshot_sha256))


@pytest.mark.parametrize("name", GRAPH_CACHE_FILES)
def test_graph_companion_from_another_bundle_is_rejected(graph_cache, name):
    """A replacement file must not silently mix two cache builds."""
    root, snapshot_sha256 = graph_cache
    (root / name).write_text("{}", encoding="utf-8")

    assert any("manifest" in error for error in find_graph_cache_errors(root, snapshot_sha256))


def test_cache_from_another_snapshot_is_rejected(graph_cache):
    """A valid older bundle still cannot supply current reference answers."""
    root, _ = graph_cache

    assert find_graph_cache_errors(root, "another-snapshot") == [
        "graph: cache uses a different Update Center snapshot"
    ]


@pytest.mark.parametrize("content", [None, "{invalid", "[]", "{}", '{"format":"old"}'])
def test_missing_or_invalid_manifest_is_rejected(graph_cache, content):
    """Missing and legacy manifests must cause verification to fail."""
    root, snapshot_sha256 = graph_cache
    path = root / MANIFEST_PATH
    path.unlink()
    if content is not None:
        path.write_text(content, encoding="utf-8")

    assert find_graph_cache_errors(root, snapshot_sha256)


@pytest.mark.parametrize(
    "content", ["{}", '{"directed":true,"multigraph":true,"nodes":[],"edges":[]}']
)
def test_manifest_does_not_make_an_unusable_graph_valid(graph_cache, content):
    """Matching checksums alone cannot prove the production graph is loadable."""
    root, snapshot_sha256 = graph_cache
    (root / GRAPH_CACHE_FILES[0]).write_text(content, encoding="utf-8")
    write_graph_manifest(root, snapshot_sha256)

    assert find_graph_cache_errors(root, snapshot_sha256) == [
        "graph: runtime context could not be loaded or contains no relations"
    ]
