"""Focused tests for Jenkins error-context extraction."""

from api.tools.log_parser import (
    extract_error_context,
    extract_relevant_log_lines,
    is_pasted_build_log,
    shorten_log,
)
from api.tools.sanitizer import sanitize_logs

def test_extracts_error_with_surrounding_context():
    """Include the configured lines around a meaningful error."""
    log = "\n".join(["checkout", "build", "deploy", "[ERROR] failed", "HTTP 401", "retrying"])

    assert extract_error_context(log, context_lines=2, context_after=2) == "\n".join(
        ["2: build", "3: deploy", "4: [ERROR] failed", "5: HTTP 401", "6: retrying"]
    )


def test_deduplicates_overlapping_context_and_marks_gaps():
    """Deduplicate nearby sections and mark omitted ranges between errors."""
    log = "\n".join(
        ["first", "shared", "[ERROR] early", "middle", "middle", "FATAL: late"]
    )
    result = extract_error_context(log, context_lines=0, context_after=0)

    assert result == "\n".join(
        [
            "3: [ERROR] early",
            "[... unrelated log lines omitted ...]",
            "6: FATAL: late",
        ]
    )

    nearby = extract_error_context("start\nshared\n[ERROR] one\n[FATAL] two", context_lines=2)
    assert nearby.count("shared") == 1
    assert nearby.count("[ERROR] one") == 1


def test_wrapper_error_is_fallback_anchor_but_can_be_context():
    """Use Jenkins wrapper errors as anchors only without meaningful errors."""
    meaningful = "\n".join(
        ["start", "[ERROR] failed", "details", "ERROR: script returned exit code 1"]
    )
    fallback = "\n".join(
        ["start", "build output", "ERROR: script returned exit code 1", "Finished: FAILURE"]
    )

    assert extract_error_context(meaningful, context_lines=0, context_after=3) == "\n".join(
        ["2: [ERROR] failed", "3: details", "4: ERROR: script returned exit code 1"]
    )
    assert extract_error_context(fallback, context_lines=1, context_after=1) == "\n".join(
        ["2: build output", "3: ERROR: script returned exit code 1", "4: Finished: FAILURE"]
    )


def test_plain_jenkins_error_is_kept_when_a_long_stack_trace_follows():
    """An "ERROR:" line from Jenkins is the anchor without a stronger marker."""
    log = "\n".join(
        ["Started by timer", "Parsing POMs", "ERROR: Failed to parse POMs"]
        + ["\tat hudson.maven.MavenModuleSetBuild.run"] * 30
        + ["Finished: FAILURE"]
    )

    result = extract_relevant_log_lines(log)

    assert "3: ERROR: Failed to parse POMs" in result
    assert result.endswith("34: Finished: FAILURE")


def test_plain_jenkins_error_does_not_replace_a_meaningful_error():
    """Logs with a stronger marker keep the same anchors as before."""
    log = "\n".join(["ERROR: Could not set variables", "build", "[ERROR] failed", "end"])

    assert extract_error_context(log, context_lines=0, context_after=0) == "3: [ERROR] failed"


def test_keeps_the_error_that_ends_the_build_after_a_failed_test():
    """A failed test does not always stop the build, a later "ERROR:" does."""
    failed_test = "[ERROR] Tests run: 5, Failures: 1, Errors: 0, Skipped: 0"
    cause = "ERROR: Could not find credentials entry with ID 'docker-hub'"
    log = "\n".join(
        [failed_test, "[INFO] BUILD SUCCESS"]
        + ["[Pipeline] echo"] * 30
        + [cause, "Finished: FAILURE"]
    )

    result = extract_relevant_log_lines(log)

    assert f"1: {failed_test}" in result
    assert result.endswith(f"33: {cause}\n34: Finished: FAILURE")


def test_keeps_failure_footer_after_meaningful_error():
    """Include Jenkins wrapper failure lines after a meaningful error section."""
    log = "\n".join(
        [
            "start",
            "[ERROR] deployment failed",
            "stack trace line",
            "[Pipeline] }",
            "[Pipeline] // stage",
            "ERROR: script returned exit code 1",
            "Finished: FAILURE",
        ]
    )

    assert extract_relevant_log_lines(
        log,
        context_before=0,
        context_after=0,
    ) == "\n".join(
        [
            "2: [ERROR] deployment failed",
            "[... unrelated log lines omitted ...]",
            "6: ERROR: script returned exit code 1",
            "7: Finished: FAILURE",
        ]
    )


def test_returns_configured_tail_when_no_error_matches():
    """Return the configured tail when the log has no recognized error."""
    log = "\n".join(["line 1", "line 2", "line 3"])

    assert extract_relevant_log_lines(log, context_before=2, tail_lines=2) == "line 2\nline 3"
    assert extract_relevant_log_lines(log, tail_lines=0) == ""


def test_sanitizes_selected_error_context():
    """Sanitize secrets after extracting a small error context."""
    log = "\n".join(
        [
            "start",
            "GITHUB_TOKEN=ghp_fakeFakeFakeFakeFakeFakeFakeFakeFakeFake",
            "[ERROR] failed",
            "HTTP 401",
            "end",
        ]
    )
    result = sanitize_logs(extract_error_context(log, context_lines=1, context_after=1))

    assert "GITHUB_TOKEN=[REDACTED]" in result
    assert "[ERROR] failed" in result
    assert "ghp_fake" not in result


def test_is_pasted_build_log_detects_pasted_failure():
    """A multi-line paste with a Jenkins failure marker is a log."""
    log = "\n".join(["Started by user admin", "[Pipeline] sh", "+ make", "[ERROR] compile failed"])

    assert is_pasted_build_log(log)


def test_is_pasted_build_log_detects_failure_footer_only():
    """The 'Finished: FAILURE' footer alone marks a pasted log."""
    log = "\n".join(["Started by timer", "+ ./run.sh", "Finished: FAILURE"])

    assert is_pasted_build_log(log)


def test_is_pasted_build_log_ignores_one_line_question():
    """A short question that mentions BUILD FAILURE is not a log."""
    assert not is_pasted_build_log("What does BUILD FAILURE mean in Maven?")


def test_is_pasted_build_log_ignores_a_script_that_prints_an_error():
    """A pasted pipeline script with an "ERROR:" message is not a log."""
    script = "\n".join(["Why does this fail?", "steps {", "  echo 'ERROR: no tag'", "}"])

    assert not is_pasted_build_log(script)


def test_is_pasted_build_log_ignores_text_without_markers():
    """Multi-line text with no failure marker is not a log."""
    assert not is_pasted_build_log("How do I\nconfigure a\nmultibranch pipeline?")


def test_colored_maven_marker_is_detected_without_changing_the_log():
    """Maven colors the text inside the square brackets."""
    error = "[\x1b[1;31mERROR\x1b[0m] Compilation failure"
    log = "\n".join(["building", error, "cleanup"])
    assert is_pasted_build_log(log)
    assert extract_relevant_log_lines(log, context_before=0, context_after=0) == f"2: {error}"


def test_timestamped_failure_footer_marks_a_pasted_log():
    """A console timestamp should not hide the only failure marker."""
    for prefix in ("12:34:56  ", "[2026-01-02T12:34:56.123Z] ", "3: 12:34:56  "):
        assert is_pasted_build_log(f"building\ncleanup\n{prefix}Finished: FAILURE")
    assert not is_pasted_build_log("building\ncleanup\nexpected Finished: FAILURE")


def test_timestamped_failure_footer_survives_context_extraction():
    """Keep the original timestamp when the footer falls outside error context."""
    footer = "[2026-01-02T12:34:56.123Z] Finished: FAILURE"
    log = f"[ERROR] compilation failed\ncleanup\n{footer}"
    assert extract_relevant_log_lines(log, context_after=0).endswith(f"3: {footer}")


def test_colored_failure_footer_is_detected():
    """Color codes surrounding the failure footer should not hide it."""
    assert is_pasted_build_log("building\ncleanup\n\x1b[31mFinished: FAILURE\x1b[0m")


def test_colored_footer_is_kept_after_omitted_lines():
    """Keep the original wrapper and footer even outside the error context."""
    wrapper = "\x1b[31mERROR: script returned exit code 1\x1b[0m"
    footer = "\x1b[31mFinished: FAILURE\x1b[0m"
    log = "\n".join(["[ERROR] failed", "cleanup", wrapper, footer])

    assert extract_relevant_log_lines(log, context_before=0, context_after=0) == "\n".join(
        [
            "1: [ERROR] failed",
            "[... unrelated log lines omitted ...]",
            f"3: {wrapper}",
            f"4: {footer}",
        ]
    )


def test_extract_from_an_excerpt_keeps_the_original_line_numbers():
    """The lines of an excerpt already have the numbers of the full log."""
    log = "\n".join(["build output"] * 40 + ["[ERROR] Tests failed", "Finished: FAILURE"])
    excerpt = extract_relevant_log_lines(log)

    result = extract_relevant_log_lines(excerpt, context_before=0, context_after=0)

    assert result == "41: [ERROR] Tests failed\n42: Finished: FAILURE"


def test_shorten_log_fills_the_limit_and_not_more():
    """The end of the log fills the room that the errors leave."""
    log = "\n".join(["[ERROR] early", *["x"] * 5000])

    result = shorten_log(log, 1000)

    assert result.startswith("1: [ERROR] early\n2: x")
    assert result.endswith("\n5001: x")
    assert 990 < len(result) <= 1000


def test_shorten_log_keeps_an_excerpt_readable():
    """The lines and markers of an excerpt don't get a second number."""
    log = "\n".join((["build output"] * 40 + ["[ERROR] Tests failed"]) * 3)
    excerpt = extract_relevant_log_lines(log)

    result = shorten_log(excerpt, len(excerpt) - 1)

    assert result.count("[ERROR] Tests failed") == 3
    assert "[... unrelated log lines omitted ...]" in result
    assert set(result.splitlines()) <= set(excerpt.splitlines())
