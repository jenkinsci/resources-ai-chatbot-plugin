"""Tests for the Jenkins incident recovery check."""

import json
import subprocess
import time

import pytest

from tests.eval.incidents import recovery_check
from tests.eval.incidents.recovery_check import (
    INCIDENTS_DIR,
    Build,
    Jenkins,
    Run,
    find_problems,
    fresh_jenkins,
    render,
    wait_for,
)

SPEC = json.loads((INCIDENTS_DIR / "cases.json").read_text(encoding="utf-8"))
ERROR = SPEC["error"] + ' "reports/*.xml". Configuration error?'
FIXED = Build("SUCCESS", "Finished: SUCCESS")


def failed(cause="Test suite finished", error=ERROR):
    """Build that ends with the given error."""
    return Build("FAILURE", f"{cause}\n{error}\nFinished: FAILURE")


def make_runs(**after):
    """Runs of a pair that holds, with some builds after the fix replaced."""
    missing = failed("xunit-runner: not found")
    results = {
        "missing_runner": FIXED,
        "missing_pattern": missing,
        "wrong_runner": failed(),
        "wrong_pattern": FIXED,
        **after,
    }
    return [
        Run("runner-missing", "runner", missing, results["missing_runner"]),
        Run("runner-missing", "pattern", missing, results["missing_pattern"]),
        Run("pattern-wrong", "runner", failed(), results["wrong_runner"]),
        Run("pattern-wrong", "pattern", failed(), results["wrong_pattern"]),
    ]


def test_accepts_a_pair_where_only_the_right_fix_works():
    """No problems when each case recovers with its own fix only."""
    assert not find_problems(SPEC, make_runs())


@pytest.mark.parametrize(("after", "problem"), [
    ({"wrong_runner": FIXED}, "pattern-wrong + runner: the wrong fix recovered the build"),
    ({"missing_runner": failed()}, "runner-missing + runner: the right fix did not recover"),
    ({"missing_pattern": failed(error="ERROR: syntax")}, "failed for another reason"),
    ({"missing_pattern": Build("ABORTED", ERROR)}, "failed for another reason"),
])
def test_reports_an_unexpected_result_after_a_fix(after, problem):
    """Every unexpected result after a fix should be reported."""
    problems = find_problems(SPEC, make_runs(**after))

    assert len(problems) == 1
    assert problem in problems[0]


def test_reports_cases_that_can_be_told_apart_by_the_error():
    """The two cases must end with the same error."""
    other = failed("xunit-runner: not found", ERROR.replace("reports", "out"))
    runs = [
        run._replace(before=other) if run.case == "runner-missing" else run
        for run in make_runs()
    ]

    problems = find_problems(SPEC, runs)

    assert "the two cases do not end with the same error" in problems
    assert "the two consoles differ in 2 lines instead of 1" in problems


def test_reports_an_incident_that_did_not_happen():
    """A build that passes before the fix is not an incident."""
    runs = make_runs()
    runs[0] = runs[0]._replace(before=FIXED)

    assert any("the incident did not happen" in problem for problem in find_problems(SPEC, runs))


def test_pipeline_has_no_placeholder_left():
    """The settings of each case should fill the whole Pipeline."""
    template = (INCIDENTS_DIR / "Jenkinsfile").read_text(encoding="utf-8")

    for case in SPEC["cases"].values():
        assert "@" not in render(template, case["settings"])


def test_build_waits_until_the_console_has_the_result(monkeypatch):
    """A build that is still running should not be returned."""
    done = f"Running test suite\n{ERROR}\nFinished: FAILURE\n"
    consoles = iter(["Running test suite\n", "Running test suite\nFinished: FAIL", done])
    monkeypatch.setattr(
        Jenkins, "call", lambda self, path, body=None: next(consoles) if body is None else ""
    )

    build = Jenkins("http://localhost").build("node {}")

    assert build == Build("FAILURE", done)
    assert build.last_error == ERROR


def test_wait_for_counts_the_time_a_slow_probe_takes():
    """The timeout is in seconds, however long each attempt takes."""
    attempts = []

    def slow_probe():
        attempts.append(1)
        time.sleep(0.6)

    with pytest.raises(TimeoutError):
        wait_for("Jenkins", slow_probe, 1)

    assert len(attempts) == 1


def test_removes_the_container_when_docker_run_times_out(monkeypatch):
    """Docker can create the container although the command never returned."""
    calls = []

    def fake_docker(*args):
        calls.append(args)
        if args[0] == "run":
            raise subprocess.TimeoutExpired("docker", 60)
        return ""

    monkeypatch.setattr(recovery_check, "docker", fake_docker)

    with pytest.raises(subprocess.TimeoutExpired), fresh_jenkins():
        pass

    name = calls[0][calls[0].index("--name") + 1]
    assert calls[1:] == [("rm", "-f", "-v", name)]
