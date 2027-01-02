"""Restore the pinned Update Center snapshot used by graph evaluation."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT_SPEC_PATH = CORE_ROOT / "tests/eval/fixtures/graphrag_snapshot.json"
DEFAULT_OUTPUT = CORE_ROOT / "data/raw/update-center.actual.json"


def load_snapshot_spec(path: Path = SNAPSHOT_SPEC_PATH) -> dict:
    """Read the shared snapshot identity and public source information."""
    return json.loads(path.read_text(encoding="utf-8"))


def prepare_snapshot(
    output: Path = DEFAULT_OUTPUT, spec_path: Path = SNAPSHOT_SPEC_PATH
) -> dict:
    """Verify and unpack the bundled snapshot without fetching newer metadata."""
    spec = load_snapshot_spec(spec_path)
    content = gzip.decompress((spec_path.parent / spec["file"]).read_bytes())
    if hashlib.sha256(content).hexdigest() != spec["sha256"]:
        raise ValueError("Bundled Update Center snapshot checksum does not match")
    snapshot = json.loads(content)
    if not isinstance(snapshot.get("plugins"), dict) or not snapshot["plugins"]:
        raise ValueError("Update Center snapshot has no plugin metadata")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    return spec


def main() -> int:
    """Prepare the snapshot for the production graph builder."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    spec = prepare_snapshot(args.output)
    print(f"Update Center {spec['generation_timestamp']} sha256={spec['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
