"""Tests for the comparison of the two baseline policies."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.eval.decision_policy.compare import (
    BUDGETS, Result, compare, head_to_head, load_all, render, winner,
)
from tests.eval.decision_policy.policies import POLICIES

CHATBOT_CORE = Path(__file__).parents[2]
DOCS = CHATBOT_CORE.parent / "docs" / "chatbot-core" / "eval" / "decision-policy.md"


def results():
    """Every run of the shipped cases."""
    return compare(load_all(), POLICIES)


def result(outcome, cost):
    """A result where only the outcome and the cost matter."""
    return Result("question_2", "case", "policy", 8, outcome, cost, 0, 0, 0, True, True)


def test_every_run_is_reported_once():
    """Two price profiles, 12 cases, two policies, three budgets."""
    keys = [(r.profile, r.case_id, r.policy, r.budget) for r in results()]

    assert len(keys) == len(set(keys)) == 144
    assert {key[0] for key in keys} == {"question_2", "question_4"}
    assert len({key[1] for key in keys}) == 12
    assert {key[2] for key in keys} == set(POLICIES)
    assert {key[3] for key in keys} == set(BUDGETS)


@pytest.mark.parametrize("first,second,expected", [
    (result("supported_correct", 8), result("lucky_guess", 0), "first"),
    (result("wrong_cause", 0), result("appropriate_abstention", 8), "second"),
    (result("supported_correct", 3), result("supported_correct", 5), "first"),
    (result("wrong_job", 6), result("wrong_job", 3), "second"),
    (result("supported_correct", 3), result("appropriate_abstention", 0), "tie"),
    (result("lucky_guess", 0), result("wrong_job", 6), "tie"),
    (result("cancelled", 2), result("cancelled", 2), "tie"),
])
def test_winner(first, second, expected):
    """A good outcome beats a bad one; the same outcome is split by cost."""
    assert winner(first, second) == expected


def test_three_lists_hold_every_comparison():
    """Wins for either side and ties are all listed."""
    lists = head_to_head(results())

    assert set(lists) == {"fixed_order", "clarification_first", "tie"}
    assert sum(len(pairs) for pairs in lists.values()) == 72


def test_report_has_every_part_even_when_a_list_is_empty():
    """An empty list is shown as empty, not left out."""
    text = render([r for r in results() if r.case_id == "p4-user-cancels" and r.budget == 4])

    for heading in ("## All runs", "## Outcome counts", "## Fixed order wins",
                    "## Clarification-first wins", "## Ties", "cancelled"):
        assert heading in text


def test_output_does_not_depend_on_hash_seed():
    """Set ordering must not change the report."""
    def run(seed):
        return subprocess.run(
            [sys.executable, "-m", "tests.eval.decision_policy.compare"],
            cwd=CHATBOT_CORE, env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True, text=True, check=True,
        ).stdout

    assert run("1") == run("2")


def test_docs_hold_the_current_results():
    """The published numbers are the ones the code produces."""
    assert render(results()) in DOCS.read_text(encoding="utf-8")
