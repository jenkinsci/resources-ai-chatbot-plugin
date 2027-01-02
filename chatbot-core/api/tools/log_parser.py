"""Extract small error sections from Jenkins console logs."""

import re


DEFAULT_CONTEXT_BEFORE = 10
DEFAULT_CONTEXT_AFTER = 5
DEFAULT_TAIL_LINES = 10
MIN_PASTED_LOG_LINES = 3

ANSI_COLOR_PATTERN = re.compile(r"\x1b\[[0-9;:]*m")
ERROR_PATTERN = re.compile(
    r"""
    \[(?:ERROR|FATAL)\]
    |
    \bFATAL:
    |
    \bBUILD\s+FAILURE\b
    |
    \bFAILURE:\s+Build\s+failed\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Printed by Jenkins and its plugins, e.g. "ERROR: Failed to parse POMs".
JENKINS_ERROR_PATTERN = re.compile(r"\bERROR:(?!\s+script\s+returned\s+exit\s+code\b)")
WRAPPER_ERROR_PATTERN = re.compile(
    r"\bERROR:\s+script\s+returned\s+exit\s+code\b",
    re.IGNORECASE,
)
FAILURE_FOOTER_PATTERN = re.compile(
    r"^\s*(?:\d+: )?"
    r"(?:(?:\d{2}:\d{2}:\d{2}|\[\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\])\s+)?"
    r"Finished:\s+FAILURE\s*$",
    re.IGNORECASE,
)
OMITTED_LINES_MARKER = "[... unrelated log lines omitted ...]"
EXCERPT_LINE_PATTERN = re.compile(rf"\d+: |{re.escape(OMITTED_LINES_MARKER)}$")


def _marker_lines(lines: list[str]) -> list[str]:
    """Ignore ANSI colors for matching, without changing the rendered excerpt."""
    if not any("\x1b" in line for line in lines):
        return lines
    return [ANSI_COLOR_PATTERN.sub("", line) for line in lines]


def extract_relevant_log_lines(
    log_text: str,
    context_before: int = DEFAULT_CONTEXT_BEFORE,
    context_after: int = DEFAULT_CONTEXT_AFTER,
    tail_lines: int = DEFAULT_TAIL_LINES,
    max_chars: int = 0,
) -> str:
    """
    Extract Jenkins error sections with nearby log lines.

    Args:
        log_text (str): Raw Jenkins console log.
        context_before (int): Lines included before each error.
        context_after (int): Lines included after each error.
        tail_lines (int): Lines returned when no error is found.
        max_chars (int): Unused; retained for compatibility.

    Returns:
        str: Extracted error sections or final log lines.
    """
    del max_chars

    if not log_text:
        return ""

    lines = log_text.splitlines()
    selected_indexes = _select_error_sections(
        _marker_lines(lines), max(0, context_before), max(0, context_after)
    )
    if not selected_indexes:
        return "\n".join(lines[-tail_lines:]) if tail_lines > 0 else ""

    return _render_selected_lines(lines, selected_indexes)


def shorten_log(log_text: str, max_chars: int) -> str:
    """
    Shorten a log to its errors, the lines around them, and its end.

    The errors come first. The lines around them only stay if all of them fit.
    The end fills the room that is left, because a failure can have no known marker.

    Args:
        log_text (str): Log that is longer than max_chars.
        max_chars (int): Length of the result, without the truncation marker.

    Returns:
        str: Selected lines, or only the end if no error is found.
    """
    lines = log_text.splitlines()
    plain_lines = _marker_lines(lines)
    selected_indexes = _select_error_sections(
        plain_lines, DEFAULT_CONTEXT_BEFORE, DEFAULT_CONTEXT_AFTER
    )
    if len(_render_selected_lines(lines, selected_indexes)) > max_chars:
        selected_indexes = _select_error_sections(plain_lines, 0, 0, compact_footer=True)

    excerpt = _render_selected_lines(lines, selected_indexes)
    if not excerpt or len(excerpt) > max_chars:
        return "[truncated] ...\n" + (excerpt or log_text)[-max_chars:]

    room = max_chars - len(excerpt) - len(f"\n{OMITTED_LINES_MARKER}")
    for index in range(len(lines) - 1, -1, -1):
        if index not in selected_indexes:
            room -= len(f"\n{index + 1}: {lines[index]}")
            if room < 0:
                break
            selected_indexes.add(index)

    return _render_selected_lines(lines, selected_indexes)


def is_pasted_build_log(text: str, min_lines: int = MIN_PASTED_LOG_LINES) -> bool:
    """
    Tell whether a message is a pasted Jenkins console log.

    Args:
        text (str): The user's message.
        min_lines (int): Fewest lines a pasted log is expected to have, so a
            one-line question that mentions "BUILD FAILURE" is not a log.

    Returns:
        bool: True if the text has enough lines and a failure marker.
    """
    if not text:
        return False

    lines = text.splitlines()
    if len(lines) < min_lines:
        return False

    # A plain "ERROR:" is left out, because scripts and questions contain it too.
    return any(
        pattern.search(line)
        for line in _marker_lines(lines)
        for pattern in (ERROR_PATTERN, WRAPPER_ERROR_PATTERN, FAILURE_FOOTER_PATTERN)
    )


def extract_error_context(
    log_text: str,
    context_lines: int = DEFAULT_CONTEXT_BEFORE,
    context_after: int = DEFAULT_CONTEXT_AFTER,
) -> str:
    """
    Keep the earlier parser helper name for existing callers.

    Args:
        log_text (str): Raw Jenkins console log.
        context_lines (int): Lines included before each error.
        context_after (int): Lines included after each error.

    Returns:
        str: Extracted error sections or final log lines.
    """
    return extract_relevant_log_lines(
        log_text,
        context_before=context_lines,
        context_after=context_after,
        tail_lines=context_lines,
    )


def _select_error_sections(
    lines: list[str], before: int, after: int, *, compact_footer: bool = False
) -> set[int]:
    """
    Select the errors, the lines around them, and the footer of a failed build.

    Args:
        lines (list[str]): Jenkins console log lines.
        before (int): Lines included before each error.
        after (int): Lines included after each error.
        compact_footer (bool): Keep only the wrapper and final status from the footer.

    Returns:
        set[int]: Zero-based indexes of the selected lines, empty without an error.
    """
    error_indexes = _find_error_indexes(lines)
    if not error_indexes:
        return set()

    selected_indexes: set[int] = set()
    for index in error_indexes:
        start = max(0, index - before)
        end = min(len(lines), index + after + 1)
        selected_indexes.update(range(start, end))

    footer_indexes = _find_failure_footer_indexes(lines)
    if footer_indexes and footer_indexes[-1] >= max(error_indexes):
        # Cleanup output between the exit code and final status can exceed the
        # entire upload budget. Let shorten_log fill from the end as space allows.
        if compact_footer:
            selected_indexes.update((footer_indexes[0], footer_indexes[-1]))
        else:
            selected_indexes.update(footer_indexes)

    return selected_indexes


def _find_error_indexes(lines: list[str]) -> list[int]:
    """
    Find meaningful error lines, falling back to plain Jenkins errors and
    then to Jenkins wrapper errors.

    Args:
        lines (list[str]): Jenkins console log lines.

    Returns:
        list[int]: Zero-based indexes of selected error anchors.
    """
    for pattern in (ERROR_PATTERN, JENKINS_ERROR_PATTERN, WRAPPER_ERROR_PATTERN):
        error_indexes = [index for index, line in enumerate(lines) if pattern.search(line)]
        if error_indexes:
            return error_indexes

    return []


def _find_failure_footer_indexes(lines: list[str]) -> list[int]:
    """
    Select the Jenkins wrapper footer section after a failure.

    Args:
        lines (list[str]): Jenkins console log lines.

    Returns:
        list[int]: Indexes from the nearest wrapper error through the footer.
    """
    footer_indexes = [
        index
        for index, line in enumerate(lines)
        if FAILURE_FOOTER_PATTERN.search(line)
    ]
    if not footer_indexes:
        return []

    footer_index = footer_indexes[-1]
    wrapper_index = next(
        (
            index
            for index in range(footer_index, -1, -1)
            if WRAPPER_ERROR_PATTERN.search(lines[index])
        ),
        None,
    )
    start_index = wrapper_index if wrapper_index is not None else footer_index
    return list(range(start_index, footer_index + 1))


def _render_selected_lines(lines: list[str], selected_indexes: set[int]) -> str:
    """
    Render selected lines with original line numbers and omission markers.
    Lines of an excerpt already have their numbers.

    Args:
        lines (list[str]): Full Jenkins console log lines.
        selected_indexes (set[int]): Selected zero-based line indexes.

    Returns:
        str: Rendered log sections.
    """
    output: list[str] = []
    previous_index: int | None = None

    for index in sorted(selected_indexes):
        if previous_index is not None and index > previous_index + 1:
            output.append(OMITTED_LINES_MARKER)

        from_excerpt = EXCERPT_LINE_PATTERN.match(lines[index])
        output.append(lines[index] if from_excerpt else f"{index + 1}: {lines[index]}")
        previous_index = index

    return "\n".join(output)
