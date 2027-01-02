"""Keep the baseline evaluation shards when graph questions are appended."""

import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from tests.eval.runners.build_shard_matrix import build_matrix, select_question_count
from tests.eval.runners.generate_responses import generate_responses
from tests.eval.runners.validate_responses import validate_entries


def evaluation_questions(graph_count):
    """Represent the unchanged fifty questions followed by graph cases."""
    return [
        {
            "input": f"Question {number}",
            "expected_output": f"Answer {number}",
            "context": [f"Reference {number}"],
            "additional_metadata": {
                "id": f"q-{number:03}",
                "category": "baseline" if number <= 50 else "graphrag",
            },
        }
        for number in range(1, 51 + graph_count)
    ]


@pytest.mark.parametrize("graph_count", [0, 20, 30])
def test_cli_includes_graph_questions_without_changing_baseline_shards(tmp_path, graph_count):
    """The real planning CLI selects every appended graph case exactly once."""
    dataset_path = tmp_path / "goldens.json"
    dataset_path.write_text(json.dumps(evaluation_questions(graph_count)), encoding="utf-8")
    github_output = tmp_path / "outputs"
    runner = Path(__file__).parents[1] / "eval/runners/build_shard_matrix.py"
    result = subprocess.run(
        [
            sys.executable, str(runner), "--dataset", str(dataset_path),
            "--question-count", "50", "--shard-size", "10", "--include-graphrag",
            "--github-output", str(github_output),
        ],
        check=True, text=True, capture_output=True,
    )
    plan = json.loads(result.stdout)
    assert plan["question_count"] == 50 + graph_count
    assert plan["shard_count"] == 5 + graph_count // 10
    assert plan["matrix"][:5] == build_matrix(50, 10)
    selected = [
        number
        for shard in plan["matrix"]
        for number in range(shard["offset"], shard["offset"] + shard["limit"])
    ]
    assert selected == list(range(50 + graph_count))
    assert f"question_count={50 + graph_count}\n" in github_output.read_text(encoding="utf-8")


def test_graph_questions_are_not_silently_omitted_from_retrieval(tmp_path, monkeypatch):
    """Selected graph questions reach response generation and count validation."""
    goldens = evaluation_questions(30)
    path = tmp_path / "goldens.json"
    path.write_text(json.dumps(goldens), encoding="utf-8")
    count = select_question_count(goldens, 50, include_graphrag=True)
    monkeypatch.setattr(
        "tests.eval.runners.generate_responses.retrieve_context_from_tools",
        lambda question, **_kwargs: [f"Context for {question}"],
    )
    responses = generate_responses(
        path, allow_empty_retrieval=False, generation_config=None, limit=count
    )
    assert len(responses) == 80
    assert responses[-1]["id"] == "q-080"
    assert not validate_entries(responses, expected_count=count, require_actual_output=False)
    assert validate_entries(responses[:50], expected_count=count, require_actual_output=False)


def test_ordinary_prefix_selection_stays_available():
    """Explicit prefix users can still request only the baseline questions."""
    assert select_question_count(evaluation_questions(30), 50) == 50


@pytest.mark.parametrize("graph_entry", [{}, {"additional_metadata": {"category": "other"}}, 42])
def test_untagged_appended_questions_fail_instead_of_being_skipped(graph_entry):
    """A missed graph tag must stop planning before generation costs accrue."""
    with pytest.raises(ValueError, match="Every question after the baseline"):
        select_question_count(evaluation_questions(0) + [graph_entry], 50, True)


def test_graph_questions_cannot_replace_baseline_questions():
    """The workflow requires graph cases to follow the existing fifty."""
    questions = evaluation_questions(0)
    questions[0]["additional_metadata"]["category"] = "graphrag"
    with pytest.raises(ValueError, match="must be appended"):
        select_question_count(questions, 50, True)


def test_workflow_uses_the_same_selected_count_for_retrieval_and_validation():
    """Appending cases must not leave retrieval validation fixed at fifty."""
    root = Path(__file__).parents[3]
    workflow = yaml.safe_load((root / ".github/workflows/eval.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["fill-retrieval-context"]["steps"]
    commands = {step["name"]: step.get("run", "") for step in steps}
    assert "--include-graphrag" in commands["Plan retrieval question count"]
    count = "${{ steps.plan.outputs.question_count }}"
    assert f"--limit '{count}'" in commands["Fill retrieval_context"]
    assert f"--expected-count '{count}'" in commands["Validate retrieval context"]
