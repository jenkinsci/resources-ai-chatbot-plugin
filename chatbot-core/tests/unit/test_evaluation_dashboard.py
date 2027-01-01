"""Exercise the offline dashboard against the real aggregation format."""

from importlib import import_module
import json
from pathlib import Path
import re

import pytest
import yaml

from tests.eval.runners.generate_dashboard import dashboard_data, generate_dashboard


@pytest.fixture(name="run")
def combined_run(tmp_path, monkeypatch):
    """Aggregate a failing run with a valid zero, an error and an absent score."""
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "eval"))
    runner = import_module("runners.aggregate_evaluations")
    cases, responses, goldens = [], [], []
    for index, score in enumerate([1.0, 0.0, None, None]):
        key = f"q-{index}"
        metrics = {name: {"score": 1.0, "success": True} for name in runner.METRIC_NAMES}
        if index == 3:
            del metrics["Faithfulness"]
        else:
            metrics["Faithfulness"] = {
                "score": score, "success": index == 0, "error": "EOF" if index == 2 else None,
            }
        cases.append({"id": key, "metrics": metrics})
        responses.append({
            "id": key, "input": key, "actual_output": f"Answer {key}",
            "retrieval_context": [f"Context {key}"],
        })
        goldens.append({
            "additional_metadata": {"id": key}, "input": key, "expected_output": f"Ref {key}",
        })
    shard = tmp_path / "response-shard-1"
    shard.mkdir()
    (shard / "evaluation-summary.json").write_text(
        json.dumps({"cases": cases[::-1], "errors": ["q-2: EOF"]}), encoding="utf-8"
    )
    summary, _ = runner.aggregate_scores(tmp_path, 4, 1, 0.75, 0.8)
    return summary, responses, goldens[::-1]


def render(folder, run):
    """Write the three inputs and read back the JSON actually embedded in the file."""
    summary, responses, goldens = run
    golden_file = folder / "golden_dataset.json"
    golden_file.write_text(json.dumps(goldens), encoding="utf-8")
    (folder / "evaluation-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (folder / "responses.json").write_text(json.dumps(responses), encoding="utf-8")
    page = generate_dashboard(folder, golden_file).read_text(encoding="utf-8")
    payload = re.search(r'<script type="application/json" id="run-data">(.*?)</script>', page)
    return page, json.loads(payload.group(1))


def test_dashboard_matches_combined_report_on_failed_gate(tmp_path, run):
    """Use the exact report totals and join shuffled sources by ID."""
    summary, _, _ = run
    assert summary["errors"]
    _, data = render(tmp_path, run)
    for field in ("metrics", "threshold_score", "minimum_metric_coverage", "question_count",
                  "errors", "warnings"):
        assert data[field] == summary[field]
    assert not data["issues"]
    assert "shards" not in data
    assert data["cases"][1]["answer"] == "Answer q-1"
    assert data["cases"][1]["expected"] == "Ref q-1"
    assert data["cases"][1]["context"] == ["Context q-1"]
    assert data["cases"][1]["metrics"]["Faithfulness"]["score"] == 0
    assert data["cases"][2]["metrics"]["Faithfulness"]["error"] == "EOF"
    assert "Faithfulness" not in data["cases"][3]["metrics"]


def test_untrusted_fields_cannot_break_out_of_json(tmp_path, run):
    """HTML-looking values must round-trip as literal data, including template markers."""
    summary, responses, goldens = run
    attack = '</ScRiPt><img src=x onerror="alert(1)"><script>{{SCRIPT}} & ✓'
    responses[0].update(input=attack, actual_output=attack, retrieval_context=[attack])
    goldens[-1].update(input=attack, expected_output=attack)
    summary["warnings"] = [attack]
    page, data = render(tmp_path, run)
    assert "<img" not in page.lower()
    assert page.lower().count("</script>") == 2
    assert "innerHTML" not in page
    assert "default-src 'none'" in page
    case = data["cases"][0]
    assert case["question"] == case["answer"] == case["expected"] == case["context"][0] == attack
    assert data["warnings"] == [attack]


def test_unmatched_cases_are_preserved_and_reported(run):
    """Show unmatched IDs from every input and flag stale golden questions."""
    summary, responses, goldens = run
    summary["cases"].pop()  # q-0
    responses.pop(1)  # q-1
    goldens.pop(1)  # q-2
    goldens[0]["input"] = "Different question"
    data = dashboard_data(*run)
    assert {case["id"] for case in data["cases"]} == {"q-0", "q-1", "q-2", "q-3"}
    assert "q-0 is missing from evaluation-summary.json." in data["issues"]
    assert "q-1 is missing from responses.json." in data["issues"]
    assert "q-2 is missing from golden_dataset.json." in data["issues"]
    assert any("q-3 has different questions" in issue for issue in data["issues"])
    mismatched = next(case for case in data["cases"] if case["id"] == "q-3")
    assert mismatched["question"] == "q-3"
    assert mismatched["expected"] is None


def test_unused_golden_suffix_is_outside_run(run):
    """A configured dataset prefix should not add cases that were never evaluated."""
    run[2].append({"additional_metadata": {"id": "outside"}})
    data = dashboard_data(*run)
    assert not data["issues"]
    assert len(data["cases"]) == 4


@pytest.mark.parametrize(
    "source", ["evaluation-summary.json", "responses.json", "golden_dataset.json"]
)
def test_missing_source_names_file(tmp_path, run, source):
    """Give contributors a clear diagnostic for a missing artifact."""
    render(tmp_path, run)
    (tmp_path / source).unlink()
    with pytest.raises(ValueError, match=source):
        generate_dashboard(tmp_path, tmp_path / "golden_dataset.json")


def test_duplicate_id_is_rejected(run):
    """A duplicate ID cannot be joined safely."""
    run[1].append(run[1][0])
    with pytest.raises(ValueError, match="responses.json: duplicate case ID q-0"):
        dashboard_data(*run)


def test_workflow_builds_and_uploads_even_after_gate_failure():
    """Neither step should depend on a passing aggregate score."""
    workflow = Path(__file__).parents[3] / ".github/workflows/eval.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["merge-responses"]["steps"]
    aggregate = next(step for step in steps if step.get("id") == "aggregate")
    build = next(step for step in steps if "generate_dashboard.py" in step.get("run", ""))
    upload = next(
        step for step in steps if step.get("with", {}).get("path") == "artifacts/combined/"
    )
    assert steps.index(aggregate) < steps.index(build) < steps.index(upload)
    assert "--combined-dir artifacts/combined" in build["run"]
    assert build["if"] == upload["if"] == "always()"
