"""Tests for the synthetic cases of the decision-policy experiment."""

import copy
import hashlib
import json
from collections import Counter
from dataclasses import replace

import pytest

from tests.eval.decision_policy.cases import (
    CASES_PATH, CaseError, load_cases, load_profiles,
)

PROFILES = {"cheap": {"question": 2, "console_log": 3}}

PAIR = {
    "pair_id": "p1",
    "varies": "page_job",
    "base": {
        "question": "Why did the release fail?",
        "jobs": ["api", "web"],
        "page_job": None,
        "candidates": [
            {"id": "api-disk", "job": "api", "cause": "disk_full"},
            {"id": "web-test", "job": "web", "cause": "test_failed"},
        ],
        "options": [
            {
                "id": "ask_job", "kind": "question", "job": None,
                "outcomes": {"api": ["api-disk"], "web": ["web-test"]},
            },
            {
                "id": "log_web", "kind": "console_log", "job": "web",
                "outcomes": {"failed": ["web-test"], "passed": ["api-disk"]},
            },
        ],
        "truth": "web-test",
        "replies": {"ask_job": "web", "log_web": "failed"},
        "faulty_evidence": False,
    },
    "variants": [{"id": "p1-a"}, {"id": "p1-b", "page_job": "web"}],
}


def write(tmp_path, *pairs, profiles=None):
    """Write pairs to a case file and return its path."""
    path = tmp_path / "cases.json"
    data = {"cost_profiles": profiles or PROFILES, "pairs": list(pairs)}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_valid_pair_loads_as_two_cases(tmp_path):
    """A pair expands into one case per variant, with the variant's change."""
    cases = load_cases(write(tmp_path, PAIR), "cheap")
    assert len(cases) == 2
    first, second = cases[0], cases[1]

    assert (first.id, first.page_job) == ("p1-a", None)
    assert (second.id, second.page_job) == ("p1-b", "web")
    assert first.options[0].outcomes["web"] == frozenset({"web-test"})


def test_defaults_are_shared_by_every_pair(tmp_path):
    """Fields written once under defaults apply to every pair."""
    pair = copy.deepcopy(PAIR)
    question = pair["base"].pop("question")
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps({"cost_profiles": PROFILES, "defaults": {"question": question},
                    "pairs": [pair]}),
        encoding="utf-8",
    )

    assert [case.question for case in load_cases(path, "cheap")] == [question] * 2


def set_in_base(key, value):
    """Return a mutation that replaces one field shared by both variants."""
    def mutate(pair):
        pair["base"][key] = value
    return mutate


def set_in_option(index, key, value):
    """Return a mutation that replaces one field of a shared option."""
    def mutate(pair):
        pair["base"]["options"][index][key] = value
    return mutate


def set_in_variant(key, value):
    """Return a mutation that replaces one field of the second variant."""
    def mutate(pair):
        pair["variants"][1][key] = value
    return mutate


def duplicate_candidate(pair):
    """Give two candidates the same id."""
    pair["base"]["candidates"][1]["id"] = "api-disk"


def uncovered_candidate(pair):
    """Leave one candidate out of every outcome of an option."""
    pair["base"]["options"][0]["outcomes"] = {"web": ["web-test"]}


BROKEN = [
    ("unknown candidate", set_in_option(0, "outcomes", {"web": ["nope"]})),
    ("job", set_in_base("jobs", ["api"])),
    ("page_job", set_in_variant("page_job", "docs")),
    ("page_job", set_in_variant("page_job", "api")),
    ("truth", set_in_base("truth", "nope")),
    ("unknown field", set_in_option(0, "cost", 2)),
    ("kind", set_in_option(0, "kind", "shell")),
    ("reply", set_in_base("replies", {"ask_job": "docs", "log_web": "failed"})),
    ("reply", set_in_base("replies", {"ask_job": "web"})),
    ("cancelled", set_in_base("replies", {"ask_job": "web", "log_web": "cancelled"})),
    ("contradicts", set_in_base("replies", {"ask_job": "api", "log_web": "failed"})),
    ("faulty_evidence", set_in_base("faulty_evidence", True)),
    ("duplicate", duplicate_candidate),
    ("no outcome", uncovered_candidate),
    ("cannot change", set_in_variant("truth", "api-disk")),
    ("unknown field", set_in_base("budget", 4)),
    ("two variants", lambda pair: pair["variants"].pop()),
    ("identical", set_in_variant("page_job", None)),
    ("missing field", lambda pair: pair["base"].pop("truth")),
]


@pytest.mark.parametrize("reason,mutate", BROKEN)
def test_broken_case_is_rejected(tmp_path, reason, mutate):
    """Each mistake is refused, naming the pair and the reason."""
    pair = copy.deepcopy(PAIR)
    mutate(pair)

    with pytest.raises(CaseError, match=f"p1.*{reason}"):
        load_cases(write(tmp_path, pair), "cheap")


def test_duplicate_case_id_is_rejected(tmp_path):
    """Case ids are unique across the whole file."""
    other = copy.deepcopy(PAIR)
    other["pair_id"] = "p2"

    with pytest.raises(CaseError, match="duplicate"):
        load_cases(write(tmp_path, PAIR, other), "cheap")


def test_shipped_cases_load():
    """The committed file holds six pairs of two cases."""
    cases = load_cases(CASES_PATH, "question_2")

    assert len(cases) == 12
    assert sorted(Counter(case.pair_id for case in cases).values()) == [2] * 6


def test_shipped_cases_are_all_different():
    """A repeated situation would be counted twice in the report."""
    situations = [
        replace(case, id="", pair_id="", varies="") for case in load_cases(CASES_PATH, "question_2")
    ]

    for index, situation in enumerate(situations):
        assert situation not in situations[index + 1:]


def test_shipped_cases_do_not_favour_one_job():
    """The true cause rotates, so reading order cannot quietly pick a winner."""
    cases = load_cases(CASES_PATH, "question_2")
    true_jobs = Counter(
        candidate.job
        for case in cases
        for candidate in case.candidates
        if candidate.id == case.truth
    )

    assert len(true_jobs) == 3
    assert min(true_jobs.values()) >= 3


def test_shipped_jobs_have_the_same_number_of_causes():
    """No job is easier to diagnose just because it has fewer causes."""
    for case in load_cases(CASES_PATH, "question_2"):
        assert set(Counter(c.job for c in case.candidates).values()) == {2}


def test_profile_sets_the_price_of_each_kind(tmp_path):
    """Prices come from the chosen profile, so one file serves several."""
    path = write(tmp_path, PAIR, profiles={"dear": {"question": 4, "console_log": 3}})

    costs = [option.cost for option in load_cases(path, "dear")[0].options]

    assert costs == [4, 3]


@pytest.mark.parametrize("prices", [
    {"question": 0, "console_log": 3},
    {"question": "2", "console_log": 3},
    {"question": 2},
    {"question": 2, "console_log": 3, "shell": 1},
])
def test_broken_profile_is_rejected(tmp_path, prices):
    """A missing, extra or non-positive price would make budgets meaningless."""
    with pytest.raises(CaseError, match="bad"):
        load_cases(write(tmp_path, PAIR, profiles={"bad": prices}), "bad")


def test_unknown_profile_is_rejected(tmp_path):
    """A misspelt profile name must not fall back to some default."""
    with pytest.raises(CaseError, match="nope"):
        load_cases(write(tmp_path, PAIR), "nope")


def test_shipped_profiles_differ_only_in_the_question_price():
    """The two agreed profiles."""
    assert load_profiles(CASES_PATH) == {
        "question_2": {"question": 2, "console_log": 3},
        "question_4": {"question": 4, "console_log": 3},
    }


def test_shipped_cases_are_frozen():
    """Cases and prices were frozen before any policy code was written.

    Changing this hash means changing the experiment: say why in the report.
    """
    digest = hashlib.sha256(CASES_PATH.read_bytes()).hexdigest()

    assert digest == "b31a22f894572287805c71546d84a2afa94e0b3b9381891821e6330d7c4936c7"
