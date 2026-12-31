"""Run both baseline policies on every case and print every result.

Run from ``chatbot-core``::

    python -m tests.eval.decision_policy.compare

The output is Markdown. There is no combined score.
"""

from collections import Counter
from dataclasses import astuple, dataclass, fields
from typing import Mapping

from tests.eval.decision_policy.cases import CASES_PATH, load_cases, load_profiles
from tests.eval.decision_policy.policies import POLICIES
from tests.eval.decision_policy.scoring import can_guarantee, score
from tests.eval.decision_policy.world import initial_candidates, run_case

BUDGETS = (4, 8, 12)
GOOD = frozenset({"supported_correct", "appropriate_abstention"})
OUTCOMES = (
    "supported_correct", "lucky_guess", "wrong_job", "wrong_cause",
    "appropriate_abstention", "unnecessary_abstention", "wasted_budget_abstention",
    "cancelled", "violation",
)
TITLES = {
    "fixed_order": "Fixed order wins",
    "clarification_first": "Clarification-first wins",
    "tie": "Ties",
}


@dataclass(frozen=True)
class Result:  # pylint: disable=too-many-instance-attributes
    """One run of one policy on one case."""

    profile: str
    case_id: str
    policy: str
    budget: int
    outcome: str
    cost: int
    reads: int
    questions: int
    unnecessary_questions: int
    solvable_at_start: bool
    solvable_at_end: bool


def load_all() -> Mapping[str, tuple]:
    """The shipped cases, priced by each cost profile."""
    return {name: load_cases(CASES_PATH, name) for name in load_profiles(CASES_PATH)}


def compare(cases_by_profile: Mapping, policies: Mapping, budgets: tuple = BUDGETS) -> list:
    """Run every policy on every case under every profile and budget."""
    return [
        _run_one(profile, case, name, policy, budget)
        for profile, cases in cases_by_profile.items()
        for case in cases
        for name, policy in policies.items()
        for budget in budgets
    ]


def _run_one(profile, case, name, policy, budget) -> Result:
    # pylint: disable=too-many-arguments,too-many-positional-arguments
    run = run_case(case, policy, budget)
    unused = tuple(option for option in case.options if option.id not in run.used)
    return Result(
        profile=profile,
        case_id=case.id,
        policy=name,
        budget=budget,
        outcome=score(case, run, budget),
        cost=run.cost,
        reads=run.reads,
        questions=run.questions,
        unnecessary_questions=run.unnecessary_questions,
        solvable_at_start=can_guarantee(initial_candidates(case), case.options, budget),
        solvable_at_end=can_guarantee(run.remaining, unused, budget - run.cost),
    )


def winner(first: Result, second: Result) -> str:
    """A good outcome beats a bad one. The same outcome is split by cost."""
    first_good, second_good = first.outcome in GOOD, second.outcome in GOOD
    if first_good != second_good:
        return "first" if first_good else "second"
    if first.outcome == second.outcome and first.cost != second.cost:
        return "first" if first.cost < second.cost else "second"
    return "tie"


def head_to_head(results: list) -> Mapping[str, list]:
    """Sort every (profile, case, budget) into a win for one rule or a tie."""
    by_key = {(r.profile, r.case_id, r.budget, r.policy): r for r in results}
    lists = {name: [] for name in TITLES}
    for profile, case_id, budget, policy in by_key:
        if policy != "fixed_order":
            continue
        fixed = by_key[(profile, case_id, budget, "fixed_order")]
        asking = by_key[(profile, case_id, budget, "clarification_first")]
        side = {"first": "fixed_order", "second": "clarification_first", "tie": "tie"}
        lists[side[winner(fixed, asking)]].append((fixed, asking))
    return lists


def _table(header: list, rows: list) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def _counts(results: list) -> str:
    groups = {}
    for item in results:
        groups.setdefault((item.profile, item.policy, item.budget), Counter())[item.outcome] += 1
    rows = [[*key, *(counts[outcome] for outcome in OUTCOMES)] for key, counts in groups.items()]
    return _table(["profile", "policy", "budget", *OUTCOMES], rows)


def _comparisons(pairs: list) -> str:
    if not pairs:
        return "None."
    header = ["profile", "case", "budget", "fixed order", "cost", "clarification-first", "cost"]
    return _table(header, [
        [f.profile, f.case_id, f.budget, f.outcome, f.cost, a.outcome, a.cost]
        for f, a in pairs
    ])


def render(results: list) -> str:
    """Every run, the outcome counts, and the three head-to-head lists."""
    header = [field.name for field in fields(Result)]
    parts = [
        "## All runs", _table(header, [list(astuple(item)) for item in results]),
        "## Outcome counts", _counts(results),
    ]
    for name, pairs in head_to_head(results).items():
        parts += [f"## {TITLES[name]} ({len(pairs)})", _comparisons(pairs)]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    """Print the whole report."""
    print(render(compare(load_all(), POLICIES)), end="")


if __name__ == "__main__":
    main()
