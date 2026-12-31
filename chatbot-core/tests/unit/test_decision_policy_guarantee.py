"""Tests for can_guarantee, the core of the abstention verdicts."""

import pytest

from tests.eval.decision_policy.cases import CASES_PATH, load_cases
from tests.eval.decision_policy.scoring import can_guarantee
from tests.eval.decision_policy.world import initial_candidates


def start_of(case_id, profile):
    """The candidates and options of a case before anything happens."""
    item = {c.id: c for c in load_cases(CASES_PATH, profile)}[case_id]
    return initial_candidates(item), item.options


def test_one_candidate_needs_no_money():
    """There is nothing left to find out."""
    _, options = start_of("p1-dashboard", "question_2")

    assert can_guarantee(frozenset({"web-test"}), options, 0)


def test_no_candidate_cannot_be_promised():
    """Contradicted evidence leaves nothing to answer."""
    _, options = start_of("p1-dashboard", "question_2")

    assert not can_guarantee(frozenset(), options, 100)


@pytest.mark.parametrize("case_id,profile,budget,expected", [
    ("p1-dashboard", "question_2", 4, False),
    ("p1-dashboard", "question_2", 5, True),
    ("p1-dashboard", "question_4", 6, False),
    ("p1-dashboard", "question_4", 7, True),
    ("p1-job-page", "question_2", 2, False),
    ("p1-job-page", "question_2", 3, True),
    ("p3-tool-missing", "question_2", 100, False),
])
def test_shipped_situations(case_id, profile, budget, expected):
    """The smallest budget that makes an answer certain."""
    candidates, options = start_of(case_id, profile)

    assert can_guarantee(candidates, options, budget) is expected
