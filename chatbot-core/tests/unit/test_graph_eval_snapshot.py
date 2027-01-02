"""The graph builder and dataset authors must use identical dependency metadata."""

import gzip
import hashlib
import json

import pytest

from tests.eval.runners.prepare_graph_snapshot import (
    load_snapshot_spec,
    prepare_snapshot,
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
