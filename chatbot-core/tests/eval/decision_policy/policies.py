"""The two baseline rules for choosing the next step.

Both are deliberately simple. Neither looks for the best next step, so a smarter
rule has something honest to be measured against.
"""

from types import MappingProxyType

from tests.eval.decision_policy.cases import QUESTION
from tests.eval.decision_policy.world import Abstain, Action, Answer, Use, View, is_informative


def fixed_order(view: View) -> Action:
    """Never ask. Read by option id, skipping jobs that are already ruled out."""
    if len(view.candidates) == 1:
        return Answer(view.candidates[0].job, view.candidates[0].cause)

    open_jobs = {candidate.job for candidate in view.candidates}
    for option in sorted(view.options, key=lambda item: item.id):
        if option.kind != QUESTION and option.job in open_jobs and option.cost <= view.budget_left:
            return Use(option.id)
    return Abstain()


def clarification_first(view: View) -> Action:
    """Ask while a question could remove a candidate, then read like fixed order."""
    ids = frozenset(candidate.id for candidate in view.candidates)
    if len(ids) > 1:
        for option in sorted(view.options, key=lambda item: item.id):
            if (option.kind == QUESTION and option.cost <= view.budget_left
                    and is_informative(ids, option)):
                return Use(option.id)
    return fixed_order(view)


POLICIES = MappingProxyType({
    "fixed_order": fixed_order,
    "clarification_first": clarification_first,
})
