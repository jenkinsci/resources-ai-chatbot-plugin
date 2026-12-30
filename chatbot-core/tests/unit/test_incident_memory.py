"""Tests for the search experiment on old Jenkins incidents."""

import json

import pytest

from tests.eval.incident_memory.compare_searches import (
    OLD_FIX, SIMILAR, VERSIONS, build_report, compare, embed_history, grade, load_history,
    search_all,
)

ERROR = "upload failed with status 401"
RECORD = {
    "id": "old", "job": "shop", "symptom": ERROR, "versions": {"uploader": "1.4"},
    "evidence": ["shop#1, line 5"], "fix": "Renew the token.", "outcome": "Three uploads worked.",
    "reviewed_by": "nora", "reviewed": "2026-02-01",
}
QUESTION = {
    "id": "q", "kind": "same error", "job": "shop", "asked": "2026-03-01", "symptom": ERROR,
    "versions": {"uploader": "1.4"}, "right": ["old"], "right_docs": [],
}
DOCS_PAGE = {"id": "page", "text": "How to upload files"}


def count_words(texts):
    """Stand in for the embedding model: texts with the same words are close."""
    words = sorted({word for text in texts for word in text.split()})
    return [[text.split().count(word) for word in words] for text in texts]


def search(question, *records):
    """Run all searches for one question and return the IDs they find."""
    history = {"records": list(records), "docs": [DOCS_PAGE], "questions": [question]}
    results = search_all(question, history, embed_history(history, count_words), limit=0.9)
    return {name: found and found["id"] for name, found in results.items()}


@pytest.mark.parametrize("question, record, expected", [
    ({}, {}, "old"),
    ({"versions": {"uploader": "2.0"}}, {}, None),
    ({"versions": {}}, {}, None),
    ({}, {"withdrawn": "2026-02-20"}, None),
    ({}, {"withdrawn": "2026-03-20"}, "old"),
    ({}, {"reviewed": "2026-03-20"}, None),
    ({"symptom": "disk is full"}, {}, None),
], ids=[
    "same version", "changed version", "unknown version", "withdrawn", "withdrawn later",
    "not reviewed yet", "other error",
])
def test_version_aware_search(question, record, expected):
    """An old fix is offered only if it's reviewed, not withdrawn, similar and for this version."""
    assert search(QUESTION | question, RECORD | record)[VERSIONS] == expected


def test_newer_fix_is_offered_after_an_upgrade():
    """When both versions have a fix, the one for the current version is offered."""
    newer = RECORD | {"id": "new", "versions": {"uploader": "2.0"}, "reviewed": "2026-02-10"}

    found = search(QUESTION | {"versions": {"uploader": "2.0"}}, RECORD, newer)

    assert found[VERSIONS] == "new"


def test_most_similar_search_offers_an_old_fix():
    """Without the version check, the old fix is offered and graded as such."""
    question = QUESTION | {"versions": {"uploader": "2.0"}, "right": []}

    assert search(question, RECORD)[SIMILAR] == "old"
    assert grade(question, SIMILAR, RECORD) == OLD_FIX


def test_the_history_in_the_repository_is_valid():
    """The incidents can be loaded and cover the two cases that matter most."""
    kinds = [question["kind"] for question in load_history()["questions"]]

    assert "changed version" in kinds
    assert "withdrawn fix" in kinds


@pytest.mark.parametrize("records, right", [
    ([RECORD | {"evidence": []}], []),
    ([RECORD, RECORD], []),
    ([RECORD], ["unknown"]),
    ([RECORD | {"reviewed": "2026-03-20"}], ["old"]),
    ([RECORD | {"withdrawn": "2026-02-20"}], ["old"]),
], ids=["no evidence", "duplicate", "unknown record", "not reviewed yet", "withdrawn"])
def test_invalid_history_is_rejected(tmp_path, records, right):
    """Mistakes in the incidents stop the run instead of changing the numbers."""
    path = tmp_path / "history.json"
    history = {"records": records, "docs": [], "questions": [QUESTION | {"right": right}]}
    path.write_text(json.dumps(history), encoding="utf-8")

    with pytest.raises(ValueError):
        load_history(path)


def test_report_counts_the_grades_and_explains_a_missed_fix():
    """The report covers only the test jobs and says why nothing was offered."""
    updated = {"id": "q2", "kind": "harmless update", "versions": {"uploader": "1.5"}}
    history = {
        "tuning_jobs": ["site"],
        "records": [RECORD],
        "docs": [DOCS_PAGE],
        "questions": [QUESTION, QUESTION | updated, QUESTION | {"id": "q3", "job": "site"}],
    }

    report = build_report(*compare(history, count_words))

    assert report.startswith("2 questions, similarity limit 0.95")
    assert "| Most similar incident | 2 | 0 | 0 | 0 |" in report
    assert "| Version-aware | 1 | 0 | 0 | 1 |" in report
    assert "- q2 (harmless update), missed: no match, the closest is old, " \
        "but it's for uploader 1.4, not 1.5" in report


def test_an_unrelated_incident_is_not_graded_as_an_old_fix():
    """An incident about a plugin that the job doesn't use is simply wrong."""
    question = QUESTION | {"versions": {"builder": "1.0"}, "right": []}

    assert search(question, RECORD)[SIMILAR] == "old"
    assert grade(question, SIMILAR, RECORD) == "wrong"
