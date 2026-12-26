"""Module for sanitizing Jenkins logs before sending them to an LLM."""

import re


SECRET_NAME_PATTERN = (
    r"TOKEN|SECRET|PASSWORD|PASSWD|PSW|API[-_]?KEY|"
    r"ACCESS[-_]?KEY|SECRET[-_]?KEY|PRIVATE[-_]?KEY|CREDENTIALS?|CREDS"
)
SECRET_NAME_RE = re.compile(
    rf"(?:^|[_\-.])(?:{SECRET_NAME_PATTERN})(?:$|[_\-.])",
    re.IGNORECASE,
)

# Private key blocks may be complete or truncated at the end of a console log.
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r".*?"
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)

DOCKER_PASSWORD_PATTERN = re.compile(
    r"""
    (?P<prefix>
        \bdocker[ \t]+login\b
        [^\r\n]*?[ \t]
        (?:-p|--password)
        (?:[ \t]*=[ \t]*|[ \t]+)
    )
    (?P<value>
        "(?:\\.|[^"\\\r\n])*"
        |
        '(?:\\.|[^'\\\r\n])*'
        |
        [^\s;&|]+
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

# A curl command, from "curl" to the end of its line (following "\\" continuations).
CURL_COMMAND_PATTERN = re.compile(r"\bcurl(?:\.exe)?\b")
UNCONTINUED_LINE_END_PATTERN = re.compile(r"(?<!\\)\r?\n")

# curl credential options inside a curl command: -u, --user, --proxy-user, -U and grouped
# short flags such as -fsSLu. Values without a colon (curl then prompts) are left alone.
CURL_CREDENTIAL_OPTION_PATTERN = re.compile(
    r"""
    (?<![\w-])
    (?:
        --(?:proxy-)?user(?:[ \t]*=[ \t]*|[ \t]+)
        |
        -[A-Za-z]*[uU](?:[ \t]*=?[ \t]*)
    )
    (?P<value>
        "(?:\\.|[^"\\\r\n])*"
        |
        '[^'\r\n]*'
        |
        [^\s"'`;&|)]+
    )
    """,
    re.VERBOSE,
)

# A value that only refers to a variable, such as $TOKEN or ${NPM_TOKEN}, is not a secret.
VARIABLE_REFERENCE_PATTERN = re.compile(r"\$(?:\w+|\{\w+\})")

# npm registry credentials from .npmrc or npm config set, e.g.
# //registry.npmjs.org/:_authToken=npm_xxx or _auth=base64(user:password). Registry-scoped
# keys (after "/:") may use "=" or a space; an unscoped key must start a line and use "=".
NPM_CREDENTIAL_PATTERN = re.compile(
    r"""
    (?P<prefix>
        (?<=/:)_(?:authToken|auth|password)(?:[ \t]*=[ \t]*|[ \t]+)
        |
        ^[ \t]*_(?:authToken|auth|password)[ \t]*=[ \t]*
    )
    (?!\[REDACTED)
    (?P<value>
        "(?:\\.|[^"\\\r\n])*"
        |
        '[^'\r\n]*'
        |
        \$\{\w+\}
        |
        [^\s"'`;&|,)\]}]+
    )
    """,
    re.VERBOSE | re.MULTILINE,
)

# Options like --token=x and -Dpassword=x; only the "=" form, to keep chat text intact.
CLI_OPTION_SECRET_PATTERN = re.compile(
    r"""
    (?P<prefix>
        (?<![\w-])(?:--|-D)
        (?P<name>[A-Za-z][A-Za-z0-9_.-]*)
        (?<![-_.](?:file|path))
        =
    )
    (?P<value>
        "(?:\\.|[^"\\\r\n])*"
        |
        '(?:\\.|[^'\\\r\n])*'
        |
        [^\s;&|]+
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Assignments in shell, Jenkins echo, JSON-like, and config-like output.
SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"""
    (?P<prefix>
        (?:^|[\s{,])
        (?:\+\s*)?
        (?:export\s+)?
        (?:\d+:\s*)?
        (?P<name_quote>["']?)
        (?P<name>[A-Za-z_][A-Za-z0-9_.-]*)
        (?P=name_quote)
        \s*[:=]\s*
    )
    (?P<value>
        "(?:\\.|[^"\\\r\n])*"
        |
        '(?:\\.|[^'\\\r\n])*'
        |
        \${[^}\r\n]*}
        |
        [^\r\n,;&}\]\[]+
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

REDACTION_PATTERNS = (
    # HTTP authentication, API key headers, Jenkins crumbs, and cookies.
    (
        re.compile(
            r"(?im)(\b(?:Authorization|Proxy-Authorization|X-API-Key|"
            r"X-Auth-Token|Private-Token|Jenkins-Crumb|Cookie|Set-Cookie)"
            r"\s*:\s*)[^'\"\r\n]+"
        ),
        r"\1[REDACTED]",
    ),
    # Passwords embedded in URLs, for example https://user:pass@example.com.
    (
        re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)(@)"),
        r"\1[REDACTED]\3",
    ),
    # Sensitive query-string values while preserving surrounding params.
    (
        re.compile(
            r"(?i)([?&](?:token|access_token|auth_token|api_key|"
            r"client_secret|password)=)[^&#\s'\"]+"
        ),
        r"\1[REDACTED]",
    ),
    # AWS access key IDs.
    (
        re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])"),
        "[REDACTED_AWS_KEY]",
    ),
    # GitHub classic and fine-grained token formats.
    (
        re.compile(r"\b(?:github_pat_[A-Za-z0-9_]+|gh[a-z]_[A-Za-z0-9]{30,})\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    # OpenAI-style and Groq-style API keys.
    (
        re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9_-]{20,})\b"),
        "[REDACTED_API_KEY]",
    ),
    # Compact JWT-like tokens.
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]*){2,4}\b"),
        "[REDACTED_JWT]",
    ),
)


def _normalize_assignment_name(name: str) -> str:
    """
    Normalize assignment names before matching secret words.

    Args:
        name (str): Assignment key from a Jenkins log line.

    Returns:
        str: Name with camel-case boundaries converted to underscores.
    """
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)


def _is_secret_assignment_name(name: str) -> bool:
    """
    Check whether an assignment name looks secret-related.

    Args:
        name (str): Assignment key from a Jenkins log line.

    Returns:
        bool: True when the assignment should be redacted.
    """
    return bool(SECRET_NAME_RE.search(_normalize_assignment_name(name)))


def _redact_assignment(match: re.Match[str]) -> str:
    """
    Redact a secret assignment while preserving simple quote style.

    Args:
        match (re.Match[str]): Regex match for a secret assignment.

    Returns:
        str: Assignment with its value redacted.
    """
    prefix = match.group("prefix")
    value = match.group("value")
    if not _is_secret_assignment_name(match.group("name")):
        return match.group(0)

    if value.startswith('"') and value.endswith('"'):
        return f'{prefix}"[REDACTED]"'
    if value.startswith("'") and value.endswith("'"):
        return f"{prefix}'[REDACTED]'"

    return f"{prefix}[REDACTED]"


def _redact_docker_password(match: re.Match[str]) -> str:
    """
    Redact a Docker login password while preserving its quote style.

    Args:
        match (re.Match[str]): Regex match for a Docker password option.

    Returns:
        str: Docker login command with its password redacted.
    """
    prefix = match.group("prefix")
    value = match.group("value")
    if value.startswith('"') and value.endswith('"'):
        return f'{prefix}"[REDACTED]"'
    if value.startswith("'") and value.endswith("'"):
        return f"{prefix}'[REDACTED]'"
    return f"{prefix}[REDACTED]"


def _redact_cli_option(match: re.Match[str]) -> str:
    """
    Redact the value of a secret-related command-line option.

    Args:
        match (re.Match[str]): Regex match for a ``--name=value`` option.

    Returns:
        str: Option with its value redacted, or the original text when the
            option name is not secret-related.
    """
    if not _is_secret_assignment_name(match.group("name")):
        return match.group(0)

    return _redact_docker_password(match)


def _is_variable_reference(value: str) -> bool:
    """
    Check whether a value only refers to a shell variable.

    Args:
        value (str): Option or assignment value, without quotes.

    Returns:
        bool: True for values such as ``$TOKEN`` or ``${NPM_TOKEN}``.
    """
    return bool(VARIABLE_REFERENCE_PATTERN.fullmatch(value))


def _redact_curl_credential(match: re.Match[str]) -> str:
    """
    Redact the password of a curl ``user:password`` credential.

    Args:
        match (re.Match[str]): Regex match for a curl credential option.

    Returns:
        str: Option with only the part after the first colon redacted, or the
            original text when there is no password, it is a variable, or the
            value is a URL (scheme://...).
    """
    value = match.group("value")
    quote = value[0] if value[0] in "\"'" else ""
    inner = value[1:-1] if quote else value
    user, separator, password = inner.partition(":")
    if (
        not separator
        or not password
        or password.startswith("//")
        or _is_variable_reference(password)
    ):
        return match.group(0)

    prefix = match.group(0)[: match.start("value") - match.start()]
    return f"{prefix}{quote}{user}:[REDACTED]{quote}"


def _redact_curl_credentials(text: str) -> str:
    """
    Redact curl credential passwords, looking only inside curl commands.

    Each curl command is scanned once, from "curl" to the end of its line,
    so the cost stays linear in the length of the text.

    Args:
        text (str): Log or chat text.

    Returns:
        str: Text with curl credential passwords redacted.
    """
    parts = []
    last_end = 0
    for command in CURL_COMMAND_PATTERN.finditer(text):
        if command.start() < last_end:
            continue
        line_end = UNCONTINUED_LINE_END_PATTERN.search(text, command.end())
        command_end = line_end.start() if line_end else len(text)
        parts.append(text[last_end : command.start()])
        parts.append(
            CURL_CREDENTIAL_OPTION_PATTERN.sub(
                _redact_curl_credential, text[command.start() : command_end]
            )
        )
        last_end = command_end
    parts.append(text[last_end:])
    return "".join(parts)


def _redact_npm_credential(match: re.Match[str]) -> str:
    """
    Redact an npm registry credential unless it only refers to a variable.

    Args:
        match (re.Match[str]): Regex match for an npm credential setting.

    Returns:
        str: Setting with its value redacted.
    """
    value = match.group("value")
    if _is_variable_reference(value.strip("\"'")):
        return match.group(0)
    return _redact_docker_password(match)


def sanitize_logs(log_text: str) -> str:
    """
    Redact common secrets from Jenkins console log text.

    Args:
        log_text (str): Raw Jenkins log text.

    Returns:
        str: Sanitized log text.
    """
    if not log_text:
        return ""

    sanitized_text = PRIVATE_KEY_PATTERN.sub("[REDACTED_PRIVATE_KEY]", log_text)
    sanitized_text = SECRET_ASSIGNMENT_PATTERN.sub(
        _redact_assignment,
        sanitized_text,
    )
    sanitized_text = DOCKER_PASSWORD_PATTERN.sub(
        _redact_docker_password,
        sanitized_text,
    )
    sanitized_text = CLI_OPTION_SECRET_PATTERN.sub(
        _redact_cli_option,
        sanitized_text,
    )

    sanitized_text = _redact_curl_credentials(sanitized_text)
    sanitized_text = NPM_CREDENTIAL_PATTERN.sub(
        _redact_npm_credential,
        sanitized_text,
    )

    for pattern, replacement in REDACTION_PATTERNS:
        sanitized_text = pattern.sub(replacement, sanitized_text)

    return sanitized_text
