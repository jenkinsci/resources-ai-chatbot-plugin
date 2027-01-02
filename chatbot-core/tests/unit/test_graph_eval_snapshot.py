"""The graph builder and dataset authors must use identical dependency metadata."""

import gzip
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from tests.eval.runners.prepare_graph_snapshot import (
    load_snapshot_spec,
    prepare_graph_lookup,
    prepare_snapshot,
    snapshot_plugin_ids,
)


def test_bundled_snapshot_matches_sample_relationships(tmp_path):
    """The agreed sample facts are grounded in the exact bundled snapshot."""
    output = tmp_path / "raw/update-center.actual.json"
    spec = prepare_snapshot(output)
    assert hashlib.sha256(output.read_bytes()).hexdigest() == spec["sha256"]
    plugins = json.loads(output.read_bytes())["plugins"]
    assert any(
        item["name"] == "git-client" and not item.get("optional", False)
        for item in plugins["git"]["dependencies"]
    )
    assert any(
        item["name"] == "support-core" and item.get("optional", False)
        for item in plugins["workflow-cps"]["dependencies"]
    )
    dependents = {
        name for name, plugin in plugins.items()
        if any(
            item["name"] == "pipeline-maven-api" and not item.get("optional", False)
            for item in plugin.get("dependencies", [])
        )
    }
    assert dependents == {"pipeline-maven", "pipeline-maven-database"}


def test_changed_snapshot_is_rejected_before_output(tmp_path):
    """Replacing the snapshot must not silently change reference answers."""
    spec = load_snapshot_spec()
    (tmp_path / spec["file"]).write_bytes(gzip.compress(b'{"plugins": {}}'))
    spec_path = tmp_path / "snapshot.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    output = tmp_path / "output.json"
    with pytest.raises(ValueError, match="checksum"):
        prepare_snapshot(output, spec_path)
    assert not output.exists()


def test_graph_lookup_includes_dependency_targets_without_touching_docs(tmp_path):
    """Retired dependency targets remain queryable and document IDs stay intact."""
    snapshot = {"plugins": {
        "new-plugin": {"dependencies": [{"name": "retired-plugin"}]},
    }}
    raw = tmp_path / "raw/update-center.actual.json"
    raw.parent.mkdir()
    raw.write_text(json.dumps(snapshot), encoding="utf-8")
    docs = tmp_path / "raw/plugin_names.json"
    docs.write_text('["documentation-only"]', encoding="utf-8")
    lookup = tmp_path / "graph/plugin_names.json"
    prepare_graph_lookup(raw, lookup)
    assert json.loads(lookup.read_text(encoding="utf-8")) == ["new-plugin", "retired-plugin"]
    assert docs.read_text(encoding="utf-8") == '["documentation-only"]'
    assert snapshot_plugin_ids(snapshot) == ["new-plugin", "retired-plugin"]


def test_workflows_build_and_restore_the_same_graph_lookup():
    """The pinned graph lookup must reach the actual retrieval process."""
    workflows = Path(__file__).resolve().parents[3] / ".github/workflows"
    build = yaml.safe_load((workflows / "build-retrieval-cache.yml").read_text(encoding="utf-8"))
    steps = build["jobs"]["build-retrieval-cache"]["steps"]
    graph_step = next(
        step for step in steps if step["name"] == "Build graph from the evaluation snapshot"
    )
    assert "--plugin-names-path data/graph/plugin_names.json" in graph_step["run"]
    evaluation = yaml.safe_load((workflows / "eval.yml").read_text(encoding="utf-8"))
    steps = evaluation["jobs"]["fill-retrieval-context"]["steps"]
    retrieval = next(step for step in steps if step["name"] == "Fill retrieval_context")
    assert retrieval["env"]["GRAPH_PLUGIN_NAMES_PATH"] == (
        "${{ github.workspace }}/chatbot-core/data/graph/plugin_names.json"
    )
