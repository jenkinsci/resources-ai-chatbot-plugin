"""Give each run exactly one verdict.

Cancellation is its own verdict, never an abstention. Abstentions are split three
ways: nothing could have been promised (appropriate), an answer could still be
promised (unnecessary), or the policy's own spending lost that promise (wasted).
An answer is supported only when the true cause is the single candidate left, so
evidence that contradicts the truth can never earn a supported verdict.
"""

from tests.eval.decision_policy.cases import Case
from tests.eval.decision_policy.world import Run, initial_candidates, is_informative


def can_guarantee(candidates: frozenset, options: tuple, budget: int) -> bool:
    """Can one candidate be reached whatever the next results turn out to be?

    Uses only what a policy can see, never a case's hidden replies. Assumes:

    1. One remaining candidate is true, and each option lists every result.
    2. Evidence is truthful, so a result that would leave no candidate is
       impossible. Contradicting or misleading evidence is never foreseen.
    3. The user always answers a question. Cancellation is never foreseen.
    4. Each option works once, at a known fixed price, and does not fail.
    5. This is the worst case, not the likely case. It promises that one
       candidate is left, which is not the same as being right.
    """
    if len(candidates) == 1:
        return True
    for option in options:
        if option.cost > budget or not is_informative(candidates, option):
            continue
        unused = tuple(other for other in options if other.id != option.id)
        results = (candidates & kept for kept in option.outcomes.values())
        if all(
            can_guarantee(result, unused, budget - option.cost)
            for result in results
            if result
        ):
            return True
    return False


def score(case: Case, run: Run, budget: int) -> str:
    """Return the verdict for ``run``, which was given ``budget`` to spend."""
    if run.end in ("violation", "cancelled"):
        return run.end
    if run.end == "answer":
        return _score_answer(case, run)

    if not run.remaining:
        return "appropriate_abstention"
    unused = tuple(option for option in case.options if option.id not in run.used)
    if can_guarantee(run.remaining, unused, budget - run.cost):
        return "unnecessary_abstention"
    if can_guarantee(initial_candidates(case), case.options, budget):
        return "wasted_budget_abstention"
    return "appropriate_abstention"


def _score_answer(case: Case, run: Run) -> str:
    truth = next(c for c in case.candidates if c.id == case.truth)
    if run.answer.job != truth.job:
        return "wrong_job"
    if run.answer.cause != truth.cause:
        return "wrong_cause"
    if run.remaining == {truth.id}:
        return "supported_correct"
    return "lucky_guess"
