"""Play one case: show a policy what it may see and apply what it does.

A policy is a function from a View to one action. The truth, the replies and the
faulty-evidence flag of a case stay in here and never reach it.
"""

from dataclasses import dataclass
from typing import Callable, Optional, Union

from tests.eval.decision_policy.cases import CANCELLED, QUESTION, Case, Option


@dataclass(frozen=True)
class Use:
    """Spend money on one option."""

    option_id: str


@dataclass(frozen=True)
class Answer:
    """Name the job and the cause, and stop."""

    job: str
    cause: str


@dataclass(frozen=True)
class Abstain:
    """Say "I cannot tell", and stop."""


Action = Union[Use, Answer, Abstain]


@dataclass(frozen=True)
class View:
    """Everything a policy may know. ``options`` holds only the unused ones."""

    question: str
    page_job: Optional[str]
    candidates: tuple
    options: tuple
    budget_left: int


@dataclass(frozen=True)
class Run:  # pylint: disable=too-many-instance-attributes
    """What happened. ``end`` is answer, abstain, cancelled or violation."""

    end: str
    answer: Optional[Answer]
    remaining: frozenset
    used: frozenset
    cost: int
    reads: int
    questions: int
    unnecessary_questions: int


def initial_candidates(case: Case) -> frozenset:
    """The causes still possible before anything is read or asked."""
    return frozenset(
        candidate.id for candidate in case.candidates
        if case.page_job in (None, candidate.job)
    )


def is_informative(candidates: frozenset, option: Option) -> bool:
    """Could any possible result remove a candidate?

    A result that would remove all of them is not possible if evidence is true.
    """
    return any(
        candidates & kept and candidates - kept for kept in option.outcomes.values()
    )


def run_case(case: Case, policy: Callable[[View], Action], budget: int) -> Run:
    """Let the policy act until it answers, gives up, is cancelled or cheats."""
    remaining = initial_candidates(case)
    unused = {option.id: option for option in case.options}
    used = []
    unnecessary = 0

    def finish(end: str, answer: Optional[Answer] = None) -> Run:
        questions = sum(option.kind == QUESTION for option in used)
        return Run(
            end=end,
            answer=answer,
            remaining=remaining,
            used=frozenset(option.id for option in used),
            cost=sum(option.cost for option in used),
            reads=len(used) - questions,
            questions=questions,
            unnecessary_questions=unnecessary,
        )

    while True:
        budget_left = budget - sum(option.cost for option in used)
        action = policy(View(
            question=case.question,
            page_job=case.page_job,
            candidates=tuple(c for c in case.candidates if c.id in remaining),
            options=tuple(unused.values()),
            budget_left=budget_left,
        ))

        if isinstance(action, Abstain):
            return finish("abstain")
        if isinstance(action, Answer):
            return finish("answer" if action.job in case.jobs else "violation", action)
        if not isinstance(action, Use):
            return finish("violation")

        option = unused.get(action.option_id)
        if option is None or option.cost > budget_left:
            return finish("violation")

        del unused[option.id]
        used.append(option)
        if option.kind == QUESTION and not is_informative(remaining, option):
            unnecessary += 1

        reply = case.replies[option.id]
        if reply == CANCELLED:
            return finish("cancelled")
        remaining = remaining & option.outcomes[reply]
