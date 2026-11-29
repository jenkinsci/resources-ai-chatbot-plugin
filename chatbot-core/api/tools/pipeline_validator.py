"""Best-effort structural checks for Jenkins Declarative and Scripted pipelines."""

import re
from dataclasses import asdict, dataclass, field
from typing import Iterator


POST_CONDITIONS = frozenset({
    "always", "changed", "fixed", "regression", "aborted", "failure", "success",
    "unstable", "unsuccessful", "cleanup",
})
STAGE_SECTIONS = frozenset({"steps", "stages", "parallel", "matrix"})

_OPENERS = {"{": "}", "(": ")", "[": "]", "${": "}"}
_CLOSERS = frozenset(_OPENERS.values())
_EXPRESSION_PREFIXES = frozenset({"=", "~", ",", ":", "?", ";", "return"})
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
            # A division operator follows a value. Treat slash as a string
            # opener only where the surrounding tokens clearly expect a value.
            previous = frame.tokens[-1] if frame.tokens else None
            if previous is None or (
                previous.kind in ("symbol", "identifier")
                and previous.value in _EXPRESSION_PREFIXES
            ):
                return "/"
        return None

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
            frame.opener not in ("/", "$/") or (frame.opener == "/" and next_char == "/")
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


def _literal_stage_name(args: _Token | None) -> str | None:
    if args and len(args.children) == 1 and args.children[0].kind == "string":
        return args.children[0].value
    return None


def _check_post(tokens: list[_Token], result: PipelineValidationResult) -> bool:
    found = False
    for _, conditions in _directive_blocks(tokens, {"post"}):
        found = True
        for name, _ in _directive_blocks(conditions):
            if name not in POST_CONDITIONS:
                supported = ", ".join(sorted(POST_CONDITIONS))
                result.warnings.append(
                    f"Unknown post-condition '{name}'. Standard conditions are: {supported}."
                )
    return found


def _check_stage_sections(
    tokens: list[_Token], label: str, result: PipelineValidationResult,
) -> list[list[_Token]]:
    sections = list(_directive_blocks(tokens, STAGE_SECTIONS))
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
            _check_post(contents, result)
            matrix_stages = list(_directive_blocks(contents, {"stages"}))
            if not matrix_stages:
                result.errors.append(f"{label} has a matrix without a 'stages' block.")
            nested.extend(children for _, children in matrix_stages)
    return nested


def _has_agent(tokens: list[_Token]) -> bool:
    return any(
        directive.kind == "identifier" and directive.value == "agent" and (
            value.kind == "identifier" or (value.kind == "group" and value.value == "{")
        )
        for directive, value in zip(tokens, tokens[1:])
    )


def _check_declarative(tokens: list[_Token], result: PipelineValidationResult) -> None:
    if not _has_agent(tokens):
        result.errors.append(
            "Missing required 'agent' directive (e.g. 'agent any' or 'agent none')."
        )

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
        real_stages = [
            (stage, args, body)
            for stage, args, body in _calls(stage_groups.pop(), {"stage"})
            if args and body
        ]
        if not real_stages:
            result.errors.append("The stages section must contain at least one stage with a body.")
        for stage, args, body in real_stages:
            name = _literal_stage_name(args)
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
            elif (name := _literal_stage_name(args)) is not None:
                stages.append((token.offset, name))
        scopes.extend(token.children for token in scope if token.children)
    return has_node, [name for _, name in sorted(stages)]


def validate_pipeline_syntax(pipeline_script: str) -> PipelineValidationResult:
    """Check common Jenkinsfile structures without invoking Jenkins or Groovy."""
    if not pipeline_script or not pipeline_script.strip():
        return PipelineValidationResult(False, "unknown", errors=["Pipeline script is empty."])

    tokens, error = _Tokenizer(pipeline_script).scan()
    declarative = next(_directive_blocks(tokens, {"pipeline"}), None)
    if declarative is not None:
        result = PipelineValidationResult(error is None, "declarative")
        if error is None:
            _check_declarative(declarative[1], result)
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
