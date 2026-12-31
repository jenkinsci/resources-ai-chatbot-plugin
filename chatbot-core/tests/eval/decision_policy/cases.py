"""Load and validate the synthetic cases of the decision-policy experiment.

A case file holds pairs. The two cases of a pair share a base and differ only in
the fields that the pair's ``varies`` value allows.

Prices are not part of a case. The file lists cost profiles, and each load picks
one, so the same situations can be run under different prices.
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Optional

CASES_PATH = Path(__file__).with_name("cases.json")

QUESTION = "question"
CANCELLED = "cancelled"
OPTION_KINDS = frozenset({QUESTION, "console_log"})

CASE_FIELDS = frozenset({
    "question", "jobs", "page_job", "candidates", "options", "truth",
    "replies", "faulty_evidence",
})
CANDIDATE_FIELDS = frozenset({"id", "job", "cause"})
OPTION_FIELDS = frozenset({"id", "kind", "job", "outcomes"})
VARIES = MappingProxyType({
    "page_job": frozenset({"page_job"}),
    "truth": frozenset({"truth", "replies"}),
    "options": frozenset({"options", "replies"}),
    "replies": frozenset({"replies"}),
    "evidence": frozenset({"replies", "faulty_evidence"}),
})


class CaseError(ValueError):
    """A case file that cannot be trusted."""


@dataclass(frozen=True)
class Candidate:
    """One possible explanation: a job and a cause."""

    id: str
    job: str
    cause: str


@dataclass(frozen=True)
class Option:
    """One way to learn more, with its price and every result it could return."""

    id: str
    kind: str
    cost: int
    job: Optional[str]
    outcomes: Mapping[str, frozenset]


@dataclass(frozen=True)
class Case:  # pylint: disable=too-many-instance-attributes
    """One situation. ``truth``, ``replies`` and ``faulty_evidence`` are hidden."""

    id: str
    pair_id: str
    varies: str
    question: str
    jobs: tuple
    page_job: Optional[str]
    candidates: tuple
    options: tuple
    truth: str
    replies: Mapping[str, str]
    faulty_evidence: bool


def load_profiles(path: Path) -> Mapping[str, Mapping[str, int]]:
    """Read the named price lists of a case file."""
    profiles = _read(path).get("cost_profiles", {})
    for name, prices in profiles.items():
        _require_fields(prices, OPTION_KINDS, f"profile {name}")
        for kind, cost in prices.items():
            _require(type(cost) is int and cost >= 1,  # pylint: disable=unidiomatic-typecheck
                     f"profile {name}: {kind} cost must be a whole number of 1 or more")
    return profiles


def load_cases(path: Path, profile: str) -> tuple:
    """Return the cases priced by ``profile``, refusing anything inconsistent."""
    profiles = load_profiles(path)
    _require(profile in profiles, f"unknown cost profile {profile!r}")
    data = _read(path)
    cases = []
    for pair in data["pairs"]:
        try:
            cases.extend(_build_pair(pair, data.get("defaults", {}), profiles[profile]))
        except CaseError as error:
            raise CaseError(f"{pair.get('pair_id')}: {error}") from error
        except (KeyError, TypeError, AttributeError) as error:
            raise CaseError(f"{pair.get('pair_id')}: wrong shape, {error!r}") from error
    _require_unique([case.id for case in cases], "case id")
    return tuple(cases)


def _read(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise CaseError(reason)


def _require_unique(values: list, what: str) -> None:
    _require(len(values) == len(set(values)), f"duplicate {what}")


def _require_fields(item: Mapping, fields: frozenset, what: str) -> None:
    _require(not set(item) - fields, f"{what}: unknown field {sorted(set(item) - fields)}")
    _require(not fields - set(item), f"{what}: missing field {sorted(fields - set(item))}")


def _build_pair(pair: Mapping, defaults: Mapping, prices: Mapping) -> list:
    varies = pair["varies"]
    _require(varies in VARIES, f"unknown varies value {varies!r}")
    _require(len(pair["variants"]) == 2, "a pair needs exactly two variants")

    cases = []
    for variant in pair["variants"]:
        changes = {key: value for key, value in variant.items() if key != "id"}
        forbidden = sorted(set(changes) - VARIES[varies])
        _require(not forbidden, f"a pair that varies {varies} cannot change {forbidden}")
        fields = {**defaults, **pair["base"], **changes}
        cases.append(_build_case((variant["id"], pair["pair_id"], varies), fields, prices))

    _require(replace(cases[0], id=cases[1].id) != cases[1], "the two variants are identical")
    return cases


def _build_case(labels: tuple, fields: Mapping, prices: Mapping) -> Case:
    case_id, pair_id, varies = labels
    _require_fields(fields, CASE_FIELDS, case_id)
    jobs = tuple(fields["jobs"])
    candidates = tuple(_build_candidate(item, jobs) for item in fields["candidates"])
    ids = [candidate.id for candidate in candidates]
    _require_unique(ids, f"candidate id in {case_id}")
    options = tuple(
        _build_option(item, jobs, frozenset(ids), prices) for item in fields["options"]
    )
    _require_unique([option.id for option in options], f"option id in {case_id}")

    case = Case(
        id=case_id,
        pair_id=pair_id,
        varies=varies,
        question=fields["question"],
        jobs=jobs,
        page_job=fields["page_job"],
        candidates=candidates,
        options=options,
        truth=fields["truth"],
        replies=MappingProxyType(dict(fields["replies"])),
        faulty_evidence=fields["faulty_evidence"],
    )
    _check_truth(case)
    _check_replies(case)
    return case


def _build_candidate(item: Mapping, jobs: tuple) -> Candidate:
    _require_fields(item, CANDIDATE_FIELDS, "candidate")
    _require(item["job"] in jobs, f"candidate {item['id']}: unknown job {item['job']!r}")
    return Candidate(**item)


def _build_option(
    item: Mapping, jobs: tuple, candidate_ids: frozenset, prices: Mapping
) -> Option:
    _require_fields(item, OPTION_FIELDS, "option")
    name = f"option {item['id']}"
    _require(item["kind"] in OPTION_KINDS, f"{name}: unknown kind {item['kind']!r}")
    _require(item["job"] is None or item["job"] in jobs, f"{name}: unknown job")
    _require(CANCELLED not in item["outcomes"], f"{name}: {CANCELLED} is a reserved outcome")

    outcomes = {label: frozenset(kept) for label, kept in item["outcomes"].items()}
    listed = frozenset().union(*outcomes.values())
    _require(not listed - candidate_ids,
             f"{name}: unknown candidate {sorted(listed - candidate_ids)}")
    _require(not candidate_ids - listed,
             f"{name}: no outcome keeps {sorted(candidate_ids - listed)}")
    return Option(
        item["id"], item["kind"], prices[item["kind"]], item["job"],
        MappingProxyType(outcomes),
    )


def _check_truth(case: Case) -> None:
    truth_job = {candidate.id: candidate.job for candidate in case.candidates}.get(case.truth)
    _require(truth_job is not None, f"{case.id}: truth is not a candidate")
    if case.page_job is not None:
        _require(case.page_job in case.jobs, f"{case.id}: unknown page_job")
        _require(case.page_job == truth_job, f"{case.id}: page_job hides the truth")


def _check_replies(case: Case) -> None:
    option_ids = sorted(option.id for option in case.options)
    _require(sorted(case.replies) == option_ids,
             f"{case.id}: every option needs one reply, and no other reply is allowed")

    misleading = False
    for option in case.options:
        reply = case.replies[option.id]
        if reply == CANCELLED:
            _require(option.kind == QUESTION,
                     f"{case.id}: only a question can be {CANCELLED}")
            continue
        _require(reply in option.outcomes,
                 f"{case.id}: reply to {option.id} is not one of its outcomes")
        if case.truth not in option.outcomes[reply]:
            misleading = True
            _require(case.faulty_evidence,
                     f"{case.id}: reply to {option.id} contradicts the truth")

    _require(misleading or not case.faulty_evidence,
             f"{case.id}: faulty_evidence is set but every reply is true")
