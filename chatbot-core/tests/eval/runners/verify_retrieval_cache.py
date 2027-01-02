"""Verify vector indexes and the snapshot-matched GraphRAG cache before evaluation."""

import argparse
import hashlib
import json
import logging
import os
import sys
from importlib import import_module
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[3]
SOURCES = ("docs", "plugins", "discourse")
GRAPH_CACHE_FILES = (
    "data/graph/plugin_graph.json",
    "data/graph/plugin_names.json",
    "data/processed/chunks_plugin_docs.json",
    "data/raw/update-center.actual.json",
    "data/raw/plugin_names.json",
)
MANIFEST_PATH = "data/embeddings/retrieval-cache-manifest.json"

if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

# Use test configuration to avoid local LLM initialization.
os.environ.setdefault("PYTEST_VERSION", "eval-runner")

logger = logging.getLogger("eval-verify-retrieval-cache")


def find_cache_errors() -> list[str]:
    """
    Load each source through the production retriever and check the pair matches.

    Returns:
        list[str]: One message per unusable source, or an empty list.
    """
    load_vector_index = import_module("rag.retriever.retriever_utils").load_vector_index

    errors: list[str] = []
    for source in SOURCES:
        try:
            index, metadata = load_vector_index(logger, source)
        except RuntimeError as exc:  # FAISS raises this for missing or corrupt indexes.
            errors.append(f"{source}: index could not be loaded: {exc}")
            continue
        if index is None or metadata is None:
            errors.append(f"{source}: index or metadata could not be loaded")
        elif not isinstance(metadata, list) or not metadata:
            errors.append(f"{source}: metadata is not a non-empty list")
        elif index.ntotal != len(metadata):
            errors.append(
                f"{source}: index has {index.ntotal} vectors "
                f"but metadata has {len(metadata)} entries"
            )
    return errors


def write_graph_manifest(core_root: Path, snapshot_sha256: str) -> None:
    """Record the exact graph inputs and artifact shipped in one cache bundle."""
    manifest = {
        "format": "vector-graph-json-v2",
        "update_center_sha256": snapshot_sha256,
        "source_sha": os.environ.get("GITHUB_SHA", ""),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "files": {
            name: hashlib.sha256((core_root / name).read_bytes()).hexdigest()
            for name in GRAPH_CACHE_FILES
        },
    }
    path = core_root / MANIFEST_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def find_graph_lookup_errors(core_root: Path) -> list[str]:
    """Verify lookup content independently of the bundle's recorded hashes."""
    try:
        snapshot = json.loads((core_root / GRAPH_CACHE_FILES[3]).read_text(encoding="utf-8"))
        names = json.loads((core_root / GRAPH_CACHE_FILES[1]).read_text(encoding="utf-8"))
        expected_names = import_module(
            "tests.eval.runners.prepare_graph_snapshot"
        ).snapshot_plugin_ids(snapshot)
        if names != expected_names:
            return ["graph: plugin lookup does not match the pinned snapshot"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [f"graph: plugin lookup could not be verified: {error}"]
    return []


def find_graph_cache_errors(core_root: Path, snapshot_sha256: str) -> list[str]:
    """Reject incomplete or mixed graph bundles before semantic fallback can hide them."""
    try:
        manifest = json.loads((core_root / MANIFEST_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [f"graph: cache manifest could not be loaded: {error}"]
    if not isinstance(manifest, dict) or manifest.get("format") != "vector-graph-json-v2":
        return ["graph: cache manifest format is incompatible"]
    if manifest.get("update_center_sha256") != snapshot_sha256:
        return ["graph: cache uses a different Update Center snapshot"]
    checksums = manifest.get("files")
    errors = []
    if not isinstance(checksums, dict):
        errors.append("graph: cache manifest has no file checksums")
        checksums = {}
    for name in GRAPH_CACHE_FILES:
        try:
            actual = hashlib.sha256((core_root / name).read_bytes()).hexdigest()
        except OSError as error:
            errors.append(f"graph: {name} could not be read: {error}")
            continue
        if checksums.get(name) != actual:
            errors.append(f"graph: {name} does not match the cache manifest")
        if name.endswith("update-center.actual.json") and actual != snapshot_sha256:
            errors.append("graph: cached Update Center data differs from the pinned snapshot")
    if not errors:
        errors.extend(find_graph_lookup_errors(core_root))
    if errors:
        return errors
    runtime = import_module("rag.graph.runtime_context")
    context = runtime.load_graph_runtime_context(
        logger,
        graph_path=core_root / GRAPH_CACHE_FILES[0],
        plugin_names_path=core_root / GRAPH_CACHE_FILES[1],
        chunks_path=core_root / GRAPH_CACHE_FILES[2],
    )
    if context is None or not context.graph.number_of_edges():
        return ["graph: runtime context could not be loaded or contains no relations"]
    return []


def main() -> int:
    """
    Verify the retrieval cache from the command line.

    Returns:
        int: Zero when every source is usable, otherwise one.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-manifest", action="store_true",
        help="Record graph bundle checksums after building.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    errors = find_cache_errors()
    try:
        snapshot_sha256 = import_module(
            "tests.eval.runners.prepare_graph_snapshot"
        ).load_snapshot_spec()["sha256"]
        if args.write_manifest and not errors:
            write_graph_manifest(CORE_ROOT, snapshot_sha256)
        errors.extend(find_graph_cache_errors(CORE_ROOT, snapshot_sha256))
    except (OSError, ValueError, KeyError) as error:
        errors.append(f"graph: cache preparation failed: {error}")
    if errors:
        print("Retrieval cache verification failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"Retrieval cache verified for: {', '.join(SOURCES)}, plugin_relation_graph.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
