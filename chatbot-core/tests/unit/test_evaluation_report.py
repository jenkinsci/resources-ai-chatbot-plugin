"""Regression tests for evaluation summaries and pull request comments."""

from importlib import import_module
import json
from pathlib import Path

import pytest
import yaml

from tests.eval.runners.comment_evaluation_report import MAX_COMMENT_BYTES, build_comment


WORKFLOW_URL = "https://example.org/actions/runs/123"


@pytest.fixture(name="aggregation")
def aggregate_runner(monkeypatch):
    """Import the evaluation runner using its existing package layout."""
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "eval"))
    return import_module("runners.aggregate_evaluations")


def generate_report(tmp_path, scores, aggregation):
    """Build a report from a small shard summary and matching responses."""
    shard = tmp_path / "response-shard-1"
    shard.mkdir()
    responses = [
        {"id": f"q-{index}", "input": "a|b\n@team", "actual_output": "<details>[link](url)"}
        for index in range(len(scores))
    ]
    cases = [
        {
            "id": response["id"],
            "metrics": {
                "Faithfulness": {"score": score},
                "Answer Relevancy": {"score": 1.0},
                "Contextual Recall": {"score": 1.0},
            },
        }
        for response, score in zip(responses, scores)
    ]
    (shard / "evaluation-summary.json").write_text(
        json.dumps({"cases": cases}), encoding="utf-8"
    )
    summary, errors = aggregation.aggregate_scores(tmp_path, len(scores), 1, 0.9, 0.85)
    report = tmp_path / "evaluation-report.md"
    aggregation.write_report(summary, report, responses)
    return errors, report


def test_failed_gate_includes_case_details_in_comment(tmp_path, aggregation):
    """Show only the lowest five scores and escape generated Markdown."""
    errors, report = generate_report(
        tmp_path, [None, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.0], aggregation
    )
    text = report.read_text(encoding="utf-8")
    assert errors
    assert "Faithfulness: average score" in text
    assert "Missing scores: q-0" in text
    assert text.index("| q-7 | 0.000") < text.index("| q-6 | 0.200")
    assert text.count("| q-") == 5
    assert "### Answer Relevancy" not in text
    assert "a&#124;b &#64;team" in text
    assert "<details>" not in text
    assert "[link]" not in text

    comment = build_comment(report, "abc123", WORKFLOW_URL)
    assert text in comment
    assert WORKFLOW_URL in comment


def test_passing_report_stays_concise(tmp_path, aggregation):
    """Skip diagnostics when all evaluation requirements pass."""
    errors, report = generate_report(tmp_path, [1.0], aggregation)
    assert not errors
    assert "## Cases to review" not in report.read_text(encoding="utf-8")


def test_missing_shard_is_named(tmp_path, aggregation):
    """Identify the missing shard in the aggregation error."""
    generate_report(tmp_path, [1.0], aggregation)
    with pytest.raises(ValueError, match="Missing shard summaries: response-shard-2"):
        aggregation.aggregate_scores(tmp_path, 1, 2, 0.9, 0.85)


def test_large_comment_links_to_full_report(tmp_path):
    """Preserve the summary and link when the comment exceeds its size budget."""
    report = tmp_path / "evaluation-report.md"
    report.write_text("Summary\n" + "Long answer\n" * 6000, encoding="utf-8")
    comment = build_comment(report, "abc123", WORKFLOW_URL)
    assert "Full report omitted" in comment
    assert WORKFLOW_URL in comment
    assert len(comment.encode("utf-8")) <= MAX_COMMENT_BYTES


def test_comment_artifact_uses_pull_request_head_sha():
    """Report the contributor's head commit even when CI checks out a merge commit."""
    workflow = Path(__file__).parents[3] / ".github/workflows/eval.yml"
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
    steps = jobs["merge-responses"]["steps"]
    prepare = next(step for step in steps if step["name"] == "Prepare PR comment artifact")
    commit_line = next(
        line for line in prepare["run"].splitlines()
        if "artifacts/pr-comment/commit_sha" in line
    )
    assert "${{ github.event.pull_request.head.sha }}" in commit_line
    assert "${{ github.sha }}" not in commit_line
