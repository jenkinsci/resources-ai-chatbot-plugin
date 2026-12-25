"""Regression tests for merging partial DeepEval results across retries."""

from importlib import import_module
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import pytest


@pytest.fixture(name="runner")
def evaluation_runner(monkeypatch):
    """Load the runner without the optional judge dependencies in backend CI."""
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "eval"))
    modules = ("deepeval", "deepeval.evaluate.configs", "deepeval.test_case", "metrics")
    with patch.dict(sys.modules, {name: Mock() for name in modules}):
        return import_module("runners.run_evaluation")


def metric(name, score, error=None):
    """Build a metric row with separate execution and threshold outcomes."""
    return {
        "name": name,
        "score": score,
        "error": error,
        "success": not error and score is not None and score >= 0.85,
    }


def test_complementary_retry_recovers_missing_score(runner):
    """Equal counts can hide a newly recovered metric."""
    faithfulness = metric("Faithfulness", 0.92)
    relevancy = metric("Answer Relevancy", 0.95)
    recall = metric("Contextual Recall", 0.97)
    original = {
        "name": "q-041",
        "success": False,
        "metrics_data": [faithfulness, relevancy, metric("Contextual Recall", None, "EOF")],
    }
    retry = {
        "name": "q-041",
        "metrics_data": [
            recall,
            metric("Faithfulness", None, "EOF"),
            metric("Answer Relevancy", 0.91),
        ],
    }

    merged = runner.merge_retry_results({"test_results": [original]}, {"test_results": [retry]})

    assert merged["test_results"][0]["metrics_data"] == [faithfulness, relevancy, recall]
    assert merged["test_results"][0]["success"] is True
    assert runner.find_incomplete_case_ids(merged, {"q-041"}) == set()


def test_complete_retry_preserves_below_threshold_score(runner):
    """Retrying an error must not turn an unrelated failing score into a pass."""
    original = {
        "metadata": {"id": "q-001"},
        "success": False,
        "metrics_data": [metric("Faithfulness", 0.0), metric("Answer Relevancy", 1.0, "EOF")],
    }
    retry = {
        "name": "q-001",
        "success": True,
        "metrics_data": [metric(name, 0.95) for name in runner.METRIC_NAMES],
    }

    merged = runner.merge_retry_results({"test_results": [original]}, {"test_results": [retry]})

    case = merged["test_results"][0]
    assert case["metadata"] == {"id": "q-001"}
    assert case["success"] is False
    assert case["metrics_data"] == [
        metric("Faithfulness", 0.0),
        metric("Answer Relevancy", 0.95),
        metric("Contextual Recall", 0.95),
    ]
    assert runner.find_incomplete_case_ids(merged, {"q-001"}) == set()


def test_partial_retries_accumulate_by_case_id(runner):
    """Keep earlier recoveries, even when a retry returns fewer cases and metrics."""
    first = {"name": "q-001", "metrics_data": [metric("Faithfulness", 0.9)]}
    second = {"name": "q-002", "metrics_data": [metric(name, 1.0) for name in runner.METRIC_NAMES]}
    partial = {
        "name": "q-001",
        "metrics_data": [metric("Answer Relevancy", 0.8), metric("Contextual Recall", 1.0, "EOF")],
    }
    last = {"name": "q-001", "metrics_data": [metric("Contextual Recall", 0.7)]}
    ids = {"q-001", "q-002"}

    merged = runner.merge_retry_results(
        {"test_results": [first]}, {"test_results": [second, partial]}
    )
    assert runner.find_incomplete_case_ids(merged, ids) == {"q-001"}
    merged = runner.merge_retry_results(merged, {"test_results": [last]})

    assert runner.find_incomplete_case_ids(merged, ids) == set()
    assert merged["test_results"][1] == second
    assert merged["test_results"][0]["metrics_data"] == [
        metric("Faithfulness", 0.9),
        metric("Answer Relevancy", 0.8),
        metric("Contextual Recall", 0.7),
    ]


def test_unrecovered_error_does_not_count_toward_coverage(runner):
    """An errored row with a numeric score is still incomplete after the last retry."""
    case = {
        "name": "q-001",
        "metrics_data": [
            metric("Faithfulness", 0.9),
            metric("Answer Relevancy", 0.95),
            metric("Contextual Recall", 1.0, "EOF"),
        ],
    }
    retry = {"name": "q-001", "metrics_data": [metric("Contextual Recall", None, "EOF")]}
    merged = runner.merge_retry_results({"test_results": [case]}, {"test_results": [retry]})

    summary, errors = runner.summarize_result(merged, "response", "judge", 0.85, 1)

    assert errors == ["q-001: Contextual Recall failed: EOF"]
    assert summary["metrics"]["Contextual Recall"]["evaluated_count"] == 0
    assert summary["cases"][0]["metrics"]["Contextual Recall"]["score"] is None
