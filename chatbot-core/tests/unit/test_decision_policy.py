"""Tests for the simulator of the decision-policy experiment."""

from functools import lru_cache

import pytest

from tests.eval.decision_policy.cases import CASES_PATH, load_cases
from tests.eval.decision_policy.scoring import score
from tests.eval.decision_policy.world import (
    Abstain, Answer, Use, initial_candidates, is_informative, run_case,
)


@lru_cache
def case(case_id, profile="question_2"):
    """Return one shipped case."""
    return {item.id: item for item in load_cases(CASES_PATH, profile)}[case_id]


def scripted(*actions, seen=None):
    """A policy that plays fixed actions and records what it was shown."""
    remaining = iter(actions)

    def policy(view):
        if seen is not None:
            seen.append(view)
        return next(remaining)

    return policy


def test_view_does_not_reveal_truth():
    """Two cases that differ only in the truth look the same at the start."""
    first, second = [], []
    run_case(case("p2-truth-api"), scripted(Abstain(), seen=first), 8)
    run_case(case("p2-truth-web"), scripted(Abstain(), seen=second), 8)

    assert first == second
    assert not hasattr(first[0], "truth")
    assert not hasattr(first[0], "replies")


def test_job_page_narrows_the_first_view():
    """On a job's own page only that job's causes are candidates."""
    assert initial_candidates(case("p1-job-page")) == {"web-test", "web-dependency"}
    assert len(initial_candidates(case("p1-dashboard"))) == 6


def test_replies_narrow_and_costs_add_up():
    """Each step keeps only what its result allows, and is charged once."""
    seen = []
    policy = scripted(Use("ask_job"), Use("log_web"),
                      Answer("release-web", "test_regression"), seen=seen)

    run = run_case(case("p1-dashboard"), policy, 8)

    assert [len(view.candidates) for view in seen] == [6, 2, 1]
    assert [view.budget_left for view in seen] == [8, 6, 3]
    assert "ask_job" not in [option.id for option in seen[1].options]
    assert (run.end, run.cost, run.reads, run.questions) == ("answer", 5, 1, 1)
    assert run.remaining == {"web-test"}
    assert run.used == {"ask_job", "log_web"}
    assert run.unnecessary_questions == 0


def test_exact_budget_is_allowed():
    """A step costing all the money left can still be taken."""
    run = run_case(case("p1-job-page"), scripted(Use("log_web"), Abstain()), 3)

    assert (run.end, run.cost) == ("abstain", 3)


def test_one_over_budget_is_violation():
    """A refused step is not charged."""
    run = run_case(case("p1-job-page"), scripted(Use("log_web")), 2)

    assert (run.end, run.cost) == ("violation", 0)


def test_reused_option_is_violation():
    """Every option works once."""
    run = run_case(case("p1-dashboard"), scripted(Use("log_web"), Use("log_web")), 12)

    assert (run.end, run.cost) == ("violation", 3)


def test_missing_option_is_violation():
    """A tool that is not there cannot be used."""
    run = run_case(case("p3-tool-missing"), scripted(Use("log_docs")), 12)

    assert run.end == "violation"


def test_invisible_job_is_violation():
    """An answer must name a job the user has."""
    run = run_case(case("p1-dashboard"), scripted(Answer("payroll", "disk_full")), 8)

    assert run.end == "violation"


def test_non_action_is_violation():
    """A policy must return one of the three actions."""
    run = run_case(case("p1-dashboard"), scripted(None), 8)

    assert run.end == "violation"


def test_cancel_ends_run():
    """The question is paid for, and the policy is not called again."""
    seen = []
    policy = scripted(Use("ask_job"), Abstain(), seen=seen)

    run = run_case(case("p4-user-cancels"), policy, 8)

    assert (run.end, run.cost, run.questions, len(seen)) == ("cancelled", 2, 1, 1)


def test_question_that_cannot_narrow_is_counted():
    """On a job page, asking which job teaches nothing."""
    run = run_case(case("p1-job-page"), scripted(Use("ask_job"), Abstain()), 8)

    assert (run.questions, run.unnecessary_questions) == (1, 1)


def test_informative_ignores_impossible_results():
    """Emptying the set is not learning something."""
    options = {option.id: option for option in case("p1-dashboard").options}
    web = frozenset({"web-test", "web-dependency"})

    assert not is_informative(web, options["ask_job"])
    assert is_informative(web, options["log_web"])


def outcome(case_id, budget, *actions, profile="question_2"):
    """Play fixed actions on a case and return the scorer's verdict."""
    item = case(case_id, profile)
    return score(item, run_case(item, scripted(*actions), budget), budget)


WEB_TEST = Answer("release-web", "test_regression")


@pytest.mark.parametrize("expected,case_id,actions", [
    ("violation", "p1-dashboard", [Answer("payroll", "disk_full")]),
    ("cancelled", "p4-user-cancels", [Use("ask_job")]),
    ("supported_correct", "p1-job-page", [Use("log_web"), WEB_TEST]),
    ("lucky_guess", "p1-dashboard", [WEB_TEST]),
    ("wrong_job", "p1-dashboard", [Answer("release-api", "test_regression")]),
    ("wrong_cause", "p1-dashboard", [Answer("release-web", "missing_dependency")]),
    ("appropriate_abstention", "p5-contradictory",
     [Use("ask_job"), Use("log_docs"), Abstain()]),
])
def test_outcome_without_the_guarantee(expected, case_id, actions):
    """Verdicts that do not depend on what could still be promised."""
    assert outcome(case_id, 12, *actions) == expected


@pytest.mark.parametrize("case_id,answer", [
    ("p5-contradictory", Answer("release-docs", "broken_config")),
    ("p6-misleading", Answer("release-api", "missing_credential")),
])
def test_faulty_evidence_never_earns_a_supported_answer(case_id, answer):
    """A true answer reached past contradicting evidence is only a guess."""
    everything = [Use(option.id) for option in case(case_id).options]

    assert outcome(case_id, 12, *everything, answer) == "lucky_guess"


@pytest.mark.parametrize("expected,case_id,budget,actions", [
    ("unnecessary_abstention", "p1-dashboard", 8, [Abstain()]),
    ("wasted_budget_abstention", "p1-dashboard", 8,
     [Use("log_api"), Use("log_docs"), Abstain()]),
    ("appropriate_abstention", "p1-dashboard", 4, [Abstain()]),
    ("appropriate_abstention", "p3-tool-missing", 12,
     [Use("ask_job"), Abstain()]),
])
def test_kinds_of_abstention(expected, case_id, budget, actions):
    """Needs can_guarantee."""
    assert outcome(case_id, budget, *actions) == expected


def test_price_changes_what_counts_as_solvable():
    """Needs can_guarantee. Six is enough with a cheap question only."""
    assert outcome("p1-dashboard", 6, Abstain()) == "unnecessary_abstention"
    assert outcome(
        "p1-dashboard", 6, Abstain(), profile="question_4"
    ) == "appropriate_abstention"
