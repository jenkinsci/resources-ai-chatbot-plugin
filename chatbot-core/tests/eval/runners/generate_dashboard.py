"""Build the offline dashboard from one combined evaluation run."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

EVAL_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = EVAL_ROOT / "dashboard"
DEFAULT_GOLDENS = EVAL_ROOT / "datasets" / "golden_dataset.json"


def read_json(path: Path) -> Any:
    """Name the offending artifact even when JSON parsing fails."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc


def index_cases(rows: list, source: str, *, golden: bool = False) -> dict:
    """Reject ambiguous joins instead of silently overwriting a case."""
    if not isinstance(rows, list):
        raise ValueError(f"{source}: expected a list of cases")
    indexed = {}
    for position, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"{source}: invalid case at position {position}")
        metadata = row.get("additional_metadata") if golden else row
        key = metadata.get("id") if isinstance(metadata, dict) else None
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{source}: missing case ID at position {position}")
        if key in indexed:
            raise ValueError(f"{source}: duplicate case ID {key}")
        indexed[key] = row
    return indexed


def dashboard_data(summary: dict, responses: list, goldens: list) -> dict:
    """Use the report's aggregate statistics unchanged, even with incomplete case data."""
    scores = index_cases(summary["cases"], "evaluation-summary.json")
    answers = index_cases(responses, "responses.json")
    references = index_cases(goldens, "golden_dataset.json", golden=True)
    count = summary["question_count"]
    # The merge runner evaluates only the configured prefix of the golden dataset.
    keys = dict.fromkeys([*answers, *scores, *list(references)[:count]])
    issues = []
    if len(keys) != count:
        issues.append(f"Expected {count} cases, found {len(keys)} distinct IDs.")

    cases = []
    for key in keys:
        answer = answers.get(key, {})
        reference = references.get(key, {})
        for filename, records in (
            ("responses.json", answers),
            ("evaluation-summary.json", scores),
            ("golden_dataset.json", references),
        ):
            if key not in records:
                issues.append(f"{key} is missing from {filename}.")
        if answer and reference and answer.get("input") != reference.get("input"):
            issues.append(
                f"{key} has different questions in responses.json and golden_dataset.json. "
                "The expected answer is hidden."
            )
            reference = {}
        cases.append({
            "id": key,
            "question": answer.get("input") or reference.get("input"),
            "answer": answer.get("actual_output"),
            "expected": reference.get("expected_output"),
            "context": answer.get("retrieval_context") or [],
            "metrics": scores.get(key, {}).get("metrics", {}),
        })

    # Omit the duplicated shard payloads and the original golden source excerpts.
    return {
        **{key: summary[key] for key in (
            "response_model", "judge_model", "question_count", "shard_count",
            "threshold_score", "minimum_metric_coverage", "metrics", "errors", "warnings",
        )},
        "cases": cases,
        "issues": issues,
    }


def generate_dashboard(combined_dir: Path, goldens: Path = DEFAULT_GOLDENS) -> Path:
    """Produce one HTML file with no requests for scripts, styles or data."""
    data = dashboard_data(
        read_json(combined_dir / "evaluation-summary.json"),
        read_json(combined_dir / "responses.json"),
        read_json(goldens),
    )
    template = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    styles = (TEMPLATES / "dashboard.css").read_text(encoding="utf-8")
    script = (TEMPLATES / "dashboard.js").read_text(encoding="utf-8")
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    # Even a literal </script> in a model answer must stay inside the JSON data block.
    payload = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (
        template.replace("{{SCRIPT_HASH}}", digest)
        .replace("{{STYLES}}", styles)
        .replace("{{SCRIPT}}", script)
        .replace("{{DATA}}", payload)
    )
    output = combined_dir / "evaluation-dashboard.html"
    output.write_text(html, encoding="utf-8", newline="\n")
    return output


def main() -> None:
    """Generate a dashboard from combined artifacts on disk."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--combined-dir", type=Path, required=True)
    parser.add_argument("--goldens", type=Path, default=DEFAULT_GOLDENS)
    args = parser.parse_args()
    try:
        output = generate_dashboard(args.combined_dir, args.goldens)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(f"Cannot generate evaluation dashboard: {exc}")
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
