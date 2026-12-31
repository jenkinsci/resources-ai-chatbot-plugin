"""Tests for the two baseline policies."""

from dataclasses import replace

import pytest

from tests.eval.decision_policy.cases import CASES_PATH, load_cases, load_profiles
from tests.eval.decision_policy.policies import POLICIES, clarification_first, fixed_order
from tests.eval.decision_policy.scoring import score
from tests.eval.decision_policy.world import Abstain, Answer, Use, View, run_case

PROFILES = tuple(load_profiles(CASES_PATH))


def case_named(case_id, profile="question_2"):
    """One shipped case under one price profile."""
    return {c.id: c for c in load_cases(CASES_PATH, profile)}[case_id]


def view_of(case, candidate_ids, budget_left=8):
    """A view of ``case`` where only ``candidate_ids`` are still possible."""
    return View(
        question=case.question,
        page_job=case.page_job,
        candidates=tuple(c for c in case.candidates if c.id in candidate_ids),
        options=case.options,
        budget_left=budget_left,
    )


@pytest.mark.parametrize("case_id,policy,outcome,cost,questions", [
    ("p1-dashboard", clarification_first, "supported_correct", 5, 1),
    ("p1-dashboard", fixed_order, "wasted_budget_abstention", 6, 0),
    ("p2-truth-api", clarification_first, "supported_correct", 5, 1),
    ("p2-truth-api", fixed_order, "supported_correct", 3, 0),
])
def test_worked_examples(case_id, policy, outcome, cost, questions):
    """The examples of the plan, including one the simpler rule wins."""
    case = case_named(case_id)

    run = run_case(case, policy, 8)

    assert (score(case, run, 8), run.cost, run.questions) == (outcome, cost, questions)


def test_clarification_first_skips_uninformative_question():
    """On a job's own page "which job?" cannot remove anything."""
    case = case_named("p1-job-page")

    action = clarification_first(view_of(case, {"web-test", "web-dependency"}))

    assert action == Use("log_web")


@pytest.mark.parametrize("policy", [fixed_order, clarification_first])
def test_one_candidate_is_answered(policy):
    """Nothing is bought once only one candidate is left."""
    case = case_named("p1-dashboard")

    assert policy(view_of(case, {"web-test"})) == Answer("release-web", "test_regression")


@pytest.mark.parametrize("policy", [fixed_order, clarification_first])
def test_no_candidate_is_an_abstention(policy):
    """Contradicted evidence is not answered."""
    case = case_named("p1-dashboard")

    assert policy(view_of(case, set())) == Abstain()


def test_fixed_order_skips_logs_of_ruled_out_jobs():
    """A log about a job that cannot be the answer is not read."""
    case = case_named("p1-dashboard")

    action = fixed_order(view_of(case, {"web-test", "web-dependency"}))

    assert action == Use("log_web")


def test_fixed_order_reads_by_option_id_not_file_order():
    """Listing the options backwards must not change what is read first."""
    case = case_named("p1-dashboard")
    view = view_of(case, {"api-disk", "docs-link", "web-test"})

    action = fixed_order(replace(view, options=tuple(reversed(view.options))))

    assert action == Use("log_api")


def test_fixed_order_reads_a_log_costing_exactly_the_money_left():
    """A log that uses the last of the budget is still affordable."""
    case = case_named("p1-dashboard")

    action = fixed_order(view_of(case, {"web-test", "web-dependency"}, budget_left=3))

    assert action == Use("log_web")


@pytest.mark.parametrize("profile", PROFILES)
def test_fixed_order_never_asks(profile):
    """The control never spends money on a question."""
    for case in load_cases(CASES_PATH, profile):
        assert run_case(case, fixed_order, 12).questions == 0, case.id


@pytest.mark.parametrize("profile", PROFILES)
def test_baselines_never_violate_or_ask_uselessly(profile):
    """Both rules stay in budget, and no question is a wasted one."""
    for case in load_cases(CASES_PATH, profile):
        for name, policy in POLICIES.items():
            for budget in (4, 8, 12):
                run = run_case(case, policy, budget)
                label = (case.id, name, budget)
                assert run.end != "violation", label
                assert run.cost <= budget, label
                assert run.unnecessary_questions == 0, label


def test_policies_are_named():
    """The report refers to the two rules by these names."""
    assert dict(POLICIES) == {
        "fixed_order": fixed_order,
        "clarification_first": clarification_first,
    }
