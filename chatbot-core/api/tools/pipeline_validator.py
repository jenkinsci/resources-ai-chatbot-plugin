"""Best-effort structural checks for Jenkins Declarative and Scripted pipelines."""

import re
from dataclasses import asdict, dataclass, field
from typing import Iterator


POST_CONDITIONS = frozenset({
    "always", "changed", "fixed", "regression", "aborted", "failure", "success",
    "unstable", "unsuccessful", "cleanup",
})
STAGE_SECTIONS = frozenset({"steps", "stages", "parallel", "matrix"})
_STAGE_BLOCKS = STAGE_SECTIONS | {"environment", "input", "options", "post", "tools", "when"}
_PIPELINE_BLOCKS = frozenset({
    "stages", "post", "environment", "options", "parameters", "triggers", "tools", "libraries",
})
_MATRIX_BLOCKS = (_STAGE_BLOCKS - STAGE_SECTIONS) | {"axes", "excludes", "stages"}
_SIMPLE_AGENTS = frozenset({"any", "none"})

_OPENERS = {"{": "}", "(": ")", "[": "]", "${": "}"}
_CLOSERS = frozenset(_OPENERS.values())
_EXPRESSION_PREFIXES = frozenset("=~,:?;+-*/%&|^!<>") | {"return", "throw", "case", "in"}
_SLASHY_COMMANDS = frozenset({
    "echo", "sh", "bat", "powershell", "pwsh", "error", "print", "println",
})
_IDENTIFIER = re.compile(r"[^\W\d][\w$]*|\$[\w$]*")
_NUMBER = re.compile(r"\d[\w.]*")
_NEWLINE = re.compile(r"\r\n|\r|\n")
_LINE_COMMENT = re.compile(r"[^\r\n]*")
_INTERPOLATING = frozenset({'"', '"""', "/", "$/"})
_QUOTED_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", "s": " "}
_QUOTED_ESCAPE = re.compile(r"""\\(u[0-9A-Fa-f]{4}|[btnfrs'"\\$]|\r\n|\r|\n)""")


@dataclass
class PipelineValidationResult:
    """Outcome of the structural checks."""

    is_valid: bool
    pipeline_type: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    stages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Serialize the validation report."""
        return asdict(self)


@dataclass
class _Token:
    kind: str
    value: str
    offset: int
    children: list["_Token"] = field(default_factory=list)


@dataclass
class _Code:
    tokens: list[_Token]
    opener: str = ""
    offset: int = 0


@dataclass
class _String:
    opener: str
    offset: int
    interpolated: bool = False

    @property
    def closer(self) -> str:
        """Return the matching closing delimiter."""
        return "/$" if self.opener == "$/" else self.opener


def _diagnostic(source: str, offset: int, message: str) -> str:
    breaks = list(_NEWLINE.finditer(source, 0, offset))
    line_start = breaks[-1].end() if breaks else 0
    return f"{message} at line {len(breaks) + 1}, col {offset - line_start + 1}."


def _decode_string(value: str, opener: str) -> str:
    if opener == "$/":
        return re.sub(r"\$([$/])", r"\1", value)
    if opener == "/":
        return value.replace(r"\/", "/")

    def decode(match: re.Match) -> str:
        escape = match[1]
        if escape.startswith("u"):
            # Keep isolated surrogate escapes printable and JSON serializable.
            codepoint = int(escape[1:], 16)
            return chr(codepoint) if not 0xD800 <= codepoint <= 0xDFFF else match[0]
        if escape.startswith(("\r", "\n")):
            return ""
        return _QUOTED_ESCAPES.get(escape, escape)

    return _QUOTED_ESCAPE.sub(decode, value)


class _Tokenizer:  # pylint: disable=too-few-public-methods
    """Scan nested code and strings with explicit frames and shared lexical rules."""

    def __init__(self, source: str):
        self.source = source
        self.offset = 0
        self.tokens: list[_Token] = []
        self.frames: list[_Code | _String] = [_Code(self.tokens)]

    def scan(self) -> tuple[list[_Token], str | None]:
        """Return the tokens collected and the first structural diagnostic."""
        while self.offset < len(self.source):
            frame = self.frames[-1]
            if isinstance(frame, _String):
                error = self._read_string(frame)
            else:
                error = self._read_code(frame)
            if error:
                return self.tokens, error

        frame = self.frames[-1]
        if isinstance(frame, _String):
            return self.tokens, self._error(frame.offset, "Unterminated string")
        if frame.opener:
            return self.tokens, self._error(frame.offset, f"Unclosed '{frame.opener}'")
        return self.tokens, None

    def _error(self, offset: int, message: str) -> str:
        return _diagnostic(self.source, offset, message)

    def _read_code(self, frame: _Code) -> str | None:
        start = self.offset
        char = self.source[start]
        if char.isspace():
            self.offset += 1
        elif self.source.startswith("//", start) or (start == 0 and self.source.startswith("#!")):
            self.offset = _LINE_COMMENT.match(self.source, start).end()
        elif self.source.startswith("/*", start):
            end = self.source.find("*/", start + 2)
            if end == -1:
                return self._error(start, "Unterminated block comment")
            self.offset = end + 2
        elif opener := self._string_opener(frame, char):
            self.frames.append(_String(opener, start))
            self.offset += len(opener)
        elif char in _OPENERS:
            group = _Token("group", char, start)
            frame.tokens.append(group)
            self.frames.append(_Code(group.children, char, start))
            self.offset += 1
        elif char in _CLOSERS:
            if _OPENERS.get(frame.opener) != char:
                return self._error(start, f"Unexpected '{char}'")
            self.frames.pop()
            self.offset += 1
        else:
            match = _IDENTIFIER.match(self.source, start)
            if match:
                frame.tokens.append(_Token("identifier", match[0], start))
                self.offset = match.end()
            else:
                number = _NUMBER.match(self.source, start)
                self.offset = number.end() if number else start + 1
                frame.tokens.append(_Token("symbol", self.source[start:self.offset], start))
        return None

    def _string_opener(self, frame: _Code, char: str) -> str | None:
        if char in ("'", '"'):
            triple = char * 3
            return triple if self.source.startswith(triple, self.offset) else char
        if self.source.startswith("$/", self.offset):
            return "$/"
        if char == "/" and not self.source.startswith("/=", self.offset):
            previous = frame.tokens[-1] if frame.tokens else None
            if previous is None or (
                previous.kind in ("symbol", "identifier")
                and previous.value in _EXPRESSION_PREFIXES
            ) or self._starts_slashy_command_argument(frame.tokens):
                return "/"
        return None

    def _starts_slashy_command_argument(self, tokens: list[_Token]) -> bool:
        """Recognize common Jenkins and Groovy commands at statement boundaries."""
        command = tokens[-1] if tokens else None
        if (
            not command or command.kind != "identifier" or command.value not in _SLASHY_COMMANDS
            or command.offset + len(command.value) == self.offset
            or _NEWLINE.search(self.source, command.offset, self.offset)
        ):
            return False
        if len(tokens) == 1:
            return True
        before = tokens[-2]
        if before.kind == "group" and before.value == "(" and len(tokens) >= 3:
            if tokens[-3].value in {"if", "while", "for"}:
                return True
        return _is_separator(before) or before.value == "else" or bool(
            _NEWLINE.search(self.source, before.offset, command.offset)
        )

    def _read_string(self, frame: _String) -> str | None:
        start = self.offset
        char = self.source[start]
        next_char = self.source[start + 1:start + 2]
        if self.source.startswith(frame.closer, start):
            self.frames.pop()
            parent = self.frames[-1]
            if not frame.interpolated:
                value = self.source[frame.offset + len(frame.opener):start]
                parent.tokens.append(
                    _Token("string", _decode_string(value, frame.opener), frame.offset)
                )
            else:
                parent.tokens.append(_Token("interpolated", "", frame.offset))
            self.offset += len(frame.closer)
        elif frame.opener == "$/" and char == "$" and next_char in ("$", "/"):
            self.offset += 2
        elif char == "\\" and (
            frame.opener not in ("/", "$/")
            or (frame.opener == "/" and next_char == "/")
        ):
            self.offset += 3 if self.source.startswith("\r\n", start + 1) else 2
        elif frame.opener in _INTERPOLATING and char == "$" and next_char == "{":
            frame.interpolated = True
            self.frames.append(_Code([], "${", start))
            self.offset += 2
        elif frame.opener in ('"', "'") and char in "\r\n":
            return self._error(frame.offset, "Unterminated string")
        else:
            if frame.opener in _INTERPOLATING and char == "$":
                if _IDENTIFIER.match(self.source, start + 1):
                    frame.interpolated = True
            self.offset += 1
        return None


def _following_group(tokens: list[_Token], index: int, opener: str) -> _Token | None:
    if index < len(tokens):
        token = tokens[index]
        if token.kind == "group" and token.value == opener:
            return token
    return None


def _is_separator(token: _Token) -> bool:
    return token.kind == "symbol" and token.value == ";"


def _calls(
    tokens: list[_Token], names: set[str] | frozenset[str] | None = None,
) -> Iterator[tuple[_Token, _Token | None, _Token | None]]:
    """Yield unqualified identifiers followed by arguments or a closure."""
    for index, token in enumerate(tokens):
        if token.kind != "identifier" or (names is not None and token.value not in names):
            continue
        if index and tokens[index - 1].kind in ("symbol", "identifier"):
            if tokens[index - 1].value in (".", "def"):
                continue
        args = _following_group(tokens, index + 1, "(")
        body = _following_group(tokens, index + (2 if args else 1), "{")
        if args or body:
            yield token, args, body


def _directive_blocks(
    tokens: list[_Token], names: set[str] | frozenset[str] | None = None,
) -> Iterator[tuple[str, list[_Token]]]:
    for token, args, body in _calls(tokens, names):
        if args is None and body is not None:
            yield token.value, body.children


def _stage_name(args: _Token | None) -> _Token | None:
    """Keep GStrings opaque. Only literal names can be listed without running Groovy."""
    if not args or len(args.children) != 1:
        return None
    name = args.children[0]
    if name.kind == "interpolated" or (name.kind == "string" and name.value.strip()):
        return name
    return None


def _matches(tokens: list[_Token], index: int, kind: str, value: str | None = None) -> bool:
    """Match syntax by token kind as well as value so quoted keywords stay opaque."""
    return index < len(tokens) and tokens[index].kind == kind and (
        value is None or tokens[index].value == value
    )


def _import_end(tokens: list[_Token], index: int) -> int | None:
    """Read one import path, including optional static, wildcard, or alias syntax."""
    if _matches(tokens, index, "identifier", "static"):
        index += 1
    if not _matches(tokens, index, "identifier"):
        return None
    index += 1
    while _matches(tokens, index, "symbol", "."):
        if _matches(tokens, index + 1, "symbol", "*"):
            return index + 2
        if not _matches(tokens, index + 1, "identifier"):
            return None
        index += 2
    if _matches(tokens, index, "identifier", "as"):
        return index + 2 if _matches(tokens, index + 1, "identifier") else None
    return index


def _check_headers(tokens: list[_Token]) -> tuple[bool, bool]:
    """Check the import and @Library syntax before pipeline, and report any other code."""
    index = 0
    has_other_code = False
    while index < len(tokens):
        if _is_separator(tokens[index]):
            index += 1
        elif _matches(tokens, index, "identifier", "import"):
            end = _import_end(tokens, index + 1)
            if end is None or _following_group(tokens, end, "("):
                return False, has_other_code
            index = end
        elif _matches(tokens, index, "symbol", "@") and _matches(
            tokens, index + 1, "identifier", "Library"
        ):
            args = _following_group(tokens, index + 2, "(")
            if not args or not args.children:
                return False, has_other_code
            index += 3
            if _matches(tokens, index, "identifier", "_"):
                index += 1
        else:
            has_other_code = True
            index += 1
    return True, has_other_code


def _check_top_level(
    tokens: list[_Token], pipeline_index: int, result: PipelineValidationResult,
) -> None:
    """Jenkins runs code around the pipeline block, so report it without rejecting it."""
    trailing = tokens[pipeline_index + 2:]
    valid_headers, has_other_code = _check_headers(tokens[:pipeline_index])
    if not valid_headers:
        result.errors.append("Invalid import or @Library declaration before the 'pipeline' block.")
    if has_other_code or any(not _is_separator(token) for token in trailing):
        result.warnings.append("Code outside the 'pipeline' block is not checked.")


def _check_post(tokens: list[_Token], result: PipelineValidationResult) -> bool:
    found = False
    for _, conditions in _directive_blocks(tokens, {"post"}):
        found = True
        if all(_is_separator(token) for token in conditions):
            result.errors.append("A post block requires at least one condition with a body.")
        seen = set()
        index = 0
        while index < len(conditions):
            condition = conditions[index]
            index += 1
            if _is_separator(condition):
                continue
            name = condition.value
            if condition.kind != "identifier":
                result.errors.append("Expected a post-condition name followed by a body.")
                break
            args = _following_group(conditions, index, "(")
            if args and not args.children:
                index += 1
            if not _following_group(conditions, index, "{"):
                result.errors.append(f"Expected a body for post-condition '{name}'.")
                continue
            index += 1
            if name in seen:
                result.errors.append(f"Duplicate post-condition '{name}'.")
                continue
            seen.add(name)
            if name not in POST_CONDITIONS:
                supported = ", ".join(sorted(POST_CONDITIONS))
                result.warnings.append(
                    f"Unknown post-condition '{name}'. Standard conditions are: {supported}."
                )
    return found


def _fail_fast_value(tokens: list[_Token], index: int) -> bool:
    """Accept a boolean directive, never a quoted boolean or a closure."""
    args = _following_group(tokens, index, "(")
    if args:
        if len(args.children) != 1:
            return False
        tokens, index = args.children, 0
    return _matches(tokens, index, "identifier") and tokens[index].value in {"true", "false"}


def _check_sections(
    tokens: list[_Token], label: str, allowed: frozenset[str], result: PipelineValidationResult,
    *, concurrent: bool = False,
) -> None:
    """Consume only direct directives, leaving steps and plugin-specific contents opaque."""
    seen = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _is_separator(token):
            index += 1
            continue
        if token.kind == "identifier" and token.value == "agent":
            index += 1 + bool(_agent_argument(tokens, index + 1))
            continue
        if concurrent and _matches(tokens, index, "identifier", "failFast"):
            if not _fail_fast_value(tokens, index + 1):
                result.errors.append(f"{label} requires 'failFast true' or 'failFast false'.")
                break
        elif not (
            token.kind == "identifier" and token.value in allowed
            and _following_group(tokens, index + 1, "{")
        ):
            result.errors.append(
                f"{label} has an unexpected section '{token.value}'. Put build steps in 'steps'."
            )
            break
        if token.value in seen:
            result.errors.append(f"{label} contains duplicate '{token.value}' sections.")
        seen.add(token.value)
        index += 2


def _check_stage_sections(
    tokens: list[_Token], label: str, result: PipelineValidationResult,
) -> list[list[_Token]]:
    _check_agents(tokens, label, result)
    sections = list(_directive_blocks(tokens, STAGE_SECTIONS))
    concurrent = any(name in {"parallel", "matrix"} for name, _ in sections)
    _check_sections(tokens, label, _STAGE_BLOCKS, result, concurrent=concurrent)
    if not sections:
        result.errors.append(
            f"{label} is missing a 'steps {{ ... }}', stages, parallel, or matrix block."
        )
    elif len(sections) > 1:
        result.errors.append(
            f"{label} must have exactly one of steps, stages, parallel, or matrix."
        )
    _check_post(tokens, result)

    nested = []
    for section, contents in sections:
        if section in ("stages", "parallel"):
            nested.append(contents)
        elif section == "matrix":
            _check_agents(contents, "Matrix", result)
            _check_sections(contents, "Matrix", _MATRIX_BLOCKS, result, concurrent=True)
            _check_post(contents, result)
            matrix_stages = list(_directive_blocks(contents, {"stages"}))
            if not matrix_stages:
                result.errors.append(f"{label} has a matrix without a 'stages' block.")
            nested.extend(children for _, children in matrix_stages)
    return nested


def _agent_argument(tokens: list[_Token], index: int) -> _Token | None:
    block = _following_group(tokens, index, "{")
    if block is not None:
        return block
    if index < len(tokens):
        value = tokens[index]
        if value.kind == "identifier" and value.value in _SIMPLE_AGENTS:
            return value
    return None


def _check_agents(
    tokens: list[_Token], label: str, result: PipelineValidationResult, *, required: bool = False,
) -> None:
    agents = [
        _agent_argument(tokens, index + 1)
        for index, token in enumerate(tokens)
        if token.kind == "identifier" and token.value == "agent"
    ]
    if required and not agents:
        result.errors.append(
            "Missing required 'agent' directive (e.g. 'agent any' or 'agent none')."
        )
    if len(agents) > 1:
        result.errors.append(f"{label} contains duplicate 'agent' directives.")
    if any(
        agent is None or (
            agent.kind == "group"
            and not any(child.kind == "identifier" for child in agent.children)
        )
        for agent in agents
    ):
        result.errors.append(
            f"{label} has an invalid 'agent' directive. Use 'any', 'none', or a nonempty block."
        )


def _read_stages(
    tokens: list[_Token], result: PipelineValidationResult,
) -> Iterator[tuple[_Token, str | None, _Token]]:
    index = 0
    if not any(not _is_separator(token) for token in tokens):
        result.errors.append("The stages section must contain at least one stage with a body.")
    while index < len(tokens):
        stage = tokens[index]
        index += 1
        if _is_separator(stage):
            continue
        if stage.kind != "identifier" or stage.value != "stage":
            result.errors.append("Expected a stage declaration inside stages or parallel.")
            break
        args = _following_group(tokens, index, "(")
        if args is not None:
            index += 1
        body = _following_group(tokens, index, "{")
        if body is not None:
            index += 1
        name = _stage_name(args)
        if name is None:
            result.errors.append("A stage requires exactly one nonempty string name.")
        if body is None:
            result.errors.append("A stage requires a body.")
        elif name is not None:
            yield stage, name.value if name.kind == "string" else None, body


def _check_declarative(tokens: list[_Token], result: PipelineValidationResult) -> None:
    _check_agents(tokens, "Pipeline", result, required=True)

    _check_sections(tokens, "Pipeline", _PIPELINE_BLOCKS, result)
    stage_groups = [body for _, body in _directive_blocks(tokens, {"stages"})]
    if not stage_groups:
        result.errors.append("Missing required 'stages' block.")
    if not _check_post(tokens, result):
        result.suggestions.append(
            "Consider adding a 'post { failure { ... } }' block to clean up "
            "the workspace or notify your team on failures."
        )

    stage_names = []
    while stage_groups:
        for stage, name, body in _read_stages(stage_groups.pop(), result):
            if name is not None:
                stage_names.append((stage.offset, name))
            label = f"Stage '{name}'" if name is not None else "Stage"
            stage_groups.extend(_check_stage_sections(body.children, label, result))

    result.stages = [name for _, name in sorted(stage_names)]


def _find_scripted(tokens: list[_Token]) -> tuple[bool, list[str]]:
    has_node = False
    stages = []
    scopes = [tokens]
    while scopes:
        scope = scopes.pop()
        for token, args, body in _calls(scope, {"node", "stage"}):
            if token.value == "node":
                has_node = has_node or body is not None
            elif (name := _stage_name(args)) is not None and name.kind == "string":
                stages.append((token.offset, name.value))
        scopes.extend(token.children for token in scope if token.children)
    return has_node, [name for _, name in sorted(stages)]


def validate_pipeline_syntax(pipeline_script: str) -> PipelineValidationResult:
    """Check common Jenkinsfile structures without invoking Jenkins or Groovy."""
    if not pipeline_script or not pipeline_script.strip():
        return PipelineValidationResult(False, "unknown", errors=["Pipeline script is empty."])

    tokens, error = _Tokenizer(pipeline_script).scan()
    pipelines = [
        (token, body) for token, args, body in _calls(tokens, {"pipeline"})
        if args is None and body is not None
    ]
    if pipelines:
        result = PipelineValidationResult(error is None, "declarative")
        if error is None:
            header, body = pipelines[0]
            if len(pipelines) > 1:
                result.errors.append("Expected a single 'pipeline' block.")
            else:
                _check_top_level(tokens, tokens.index(header), result)
            _check_declarative(body.children, result)
    else:
        scripted, stages = _find_scripted(tokens)
        if scripted:
            result = PipelineValidationResult(error is None, "scripted", stages=stages)
            result.suggestions.append(
                "Consider Declarative Pipeline syntax for pipelines with simple control flow."
            )
        else:
            result = PipelineValidationResult(False, "unknown")
            if error is None:
                result.errors.append(
                    "Not a recognizable Jenkins pipeline. Expected "
                    "'pipeline { ... }' or 'node { ... }'."
                )

    if error:
        result.errors.append(error)
    result.is_valid = not result.errors
    return result
