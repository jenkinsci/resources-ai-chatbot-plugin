"""
Compare three ways to find an old fix for a Jenkins failure.

This is an experiment on made-up incidents and isn't connected to the chatbot.
See docs/chatbot-core/eval/incident-memory.md.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from api.config.loader import CONFIG
from rag.embedding.embedding_utils import load_embedding_model
from utils import LoggerFactory

HISTORY = Path(__file__).with_name("history.json")
RECORD_FIELDS = (
    "id", "job", "symptom", "versions", "evidence", "fix", "outcome", "reviewed_by", "reviewed",
)
DOCS = "Docs only"
SIMILAR = "Most similar incident"
VERSIONS = "Version-aware"
RIGHT, OLD_FIX, WRONG, MISSED = "right", "old fix", "wrong", "missed"
LIMITS = [step / 20 for step in range(6, 20)]


def load_history(path=HISTORY):
    """Load the incidents, docs and questions, and check that they fit together."""
    history = json.loads(Path(path).read_text(encoding="utf-8"))
    records = {}
    for record in history["records"]:
        missing = [field for field in RECORD_FIELDS if not record.get(field)]
        if missing or record["id"] in records:
            raise ValueError(f"Record {record.get('id')} is a duplicate or lacks: {missing}")
        records[record["id"]] = record

    for question in history["questions"]:
        for record_id in question["right"]:
            record = records.get(record_id)
            if not record or not is_known(record, question) or is_withdrawn(record, question):
                raise ValueError(f"{question['id']} can't expect {record_id} on that day")
    return history


def is_known(record, question):
    """Tell whether the record was already reviewed when the question was asked."""
    return record["reviewed"] <= question["asked"]


def is_withdrawn(record, question):
    """Tell whether the fix was already withdrawn when the question was asked."""
    return "withdrawn" in record and record["withdrawn"] <= question["asked"]


def reason_to_skip(record, question):
    """Say why an old fix can't be trusted for this question, or return an empty string."""
    if is_withdrawn(record, question):
        return f"it was withdrawn on {record['withdrawn']}"

    for name, old in record["versions"].items():
        new = question["versions"].get(name, "unknown")
        if new != old:
            return f"it's for {name} {old}, not {new}"
    return ""


def embed_history(history, embed):
    """Map every symptom and docs text to its vector, scaled to length 1."""
    passages = history["records"] + history["docs"] + history["questions"]
    texts = sorted({text_of(passage) for passage in passages})
    vectors = np.asarray(embed(texts), dtype=float)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return dict(zip(texts, vectors))


def text_of(passage):
    """Get the text that is searched."""
    return passage.get("symptom") or passage["text"]


def closest(question, passages, vectors, limit=-1.0):
    """
    Get the passage closest to the question, or None if nothing is similar enough.
    If two are equally close, the later one in the list wins.
    """
    symptom = vectors[text_of(question)]
    best, best_score = None, limit
    for passage in passages:
        score = float(symptom @ vectors[text_of(passage)])
        if score >= best_score:
            best, best_score = passage, score
    return best


def search_all(question, history, vectors, limit):
    """Run the three searches. Each returns one passage, or None for "no match"."""
    known = [record for record in history["records"] if is_known(record, question)]
    usable = [record for record in known if not reason_to_skip(record, question)]
    return {
        DOCS: closest(question, history["docs"], vectors),
        SIMILAR: closest(question, known, vectors),
        VERSIONS: closest(question, usable, vectors, limit),
    }


def explain_no_match(question, history, vectors):
    """Say what is wrong with the closest incident."""
    known = [record for record in history["records"] if is_known(record, question)]
    nearest = closest(question, known, vectors)
    if nearest is None:
        return "no match, no incident was reviewed yet"
    reason = reason_to_skip(nearest, question) or "it isn't similar enough"
    return f"no match, the closest is {nearest['id']}, but {reason}"


def is_outdated(record, question):
    """Tell whether the fix was withdrawn or is for another version of a plugin the job uses."""
    uses_the_plugins = record["versions"].keys() <= question["versions"].keys()
    return uses_the_plugins and bool(reason_to_skip(record, question))


def grade(question, search, found):
    """Grade one result as right, old fix, wrong or missed."""
    right = question["right_docs" if search == DOCS else "right"]
    if found is None:
        return MISSED if right else RIGHT
    if found["id"] in right:
        return RIGHT
    if search != DOCS and is_outdated(found, question):
        return OLD_FIX
    return WRONG


def pick_limit(questions, history, vectors):
    """Pick the similarity limit with the most right answers, the stricter one on a tie."""
    def right_answers(limit):
        found = [search_all(question, history, vectors, limit)[VERSIONS] for question in questions]
        grades = [grade(question, VERSIONS, item) for question, item in zip(questions, found)]
        return grades.count(RIGHT)

    return max(LIMITS, key=lambda limit: (right_answers(limit), limit))


def compare(history, embed):
    """Pick the limit on the tuning jobs, then grade every search on the other jobs."""
    vectors = embed_history(history, embed)
    tuning, test = [], []
    for question in history["questions"]:
        (tuning if question["job"] in history["tuning_jobs"] else test).append(question)

    limit = pick_limit(tuning, history, vectors)
    results = []
    for question in test:
        for search, found in search_all(question, history, vectors, limit).items():
            results.append({
                "question": question,
                "search": search,
                "found": found["id"] if found else explain_no_match(question, history, vectors),
                "grade": grade(question, search, found),
            })
    return limit, results


def build_report(limit, results):
    """Write the results as Markdown tables."""
    searches = [DOCS, SIMILAR, VERSIONS]
    grades = [RIGHT, OLD_FIX, WRONG, MISSED]

    def count(**wanted):
        return sum(
            all((row["question"]["kind"] if key == "kind" else row[key]) == value
                for key, value in wanted.items())
            for row in results
        )

    total = count(search=VERSIONS)
    lines = [f"{total} questions, similarity limit {limit:.2f}", ""]
    lines += ["| Search | Right | Old fix | Wrong | Missed |", "|---|---|---|---|---|"]
    for search in searches:
        numbers = [str(count(search=search, grade=value)) for value in grades]
        lines.append(f"| {search} | {' | '.join(numbers)} |")

    lines += ["", f"| Right answers by kind | {' | '.join(searches)} |", "|---|---|---|---|"]
    for kind in dict.fromkeys(row["question"]["kind"] for row in results):
        of = count(search=VERSIONS, kind=kind)
        numbers = [f"{count(search=s, kind=kind, grade=RIGHT)} of {of}" for s in searches]
        lines.append(f"| {kind} | {' | '.join(numbers)} |")

    lines += ["", f"{VERSIONS} search, not right:", ""]
    for row in results:
        if row["search"] == VERSIONS and row["grade"] != RIGHT:
            question = row["question"]
            lines.append(f"- {question['id']} ({question['kind']}), {row['grade']}: {row['found']}")
    return "\n".join(lines)


def main():
    """Run the comparison with the chatbot's embedding model."""
    parser = argparse.ArgumentParser(description="Compare three searches for an old fix")
    parser.add_argument("--history", type=Path, default=HISTORY)
    args = parser.parse_args()

    history = load_history(args.history)
    logger = LoggerFactory.instance().get_logger("incident-memory")
    model = load_embedding_model(CONFIG["retrieval"]["embedding_model_name"], logger)
    print(build_report(*compare(history, model.encode)))


if __name__ == "__main__":
    main()
