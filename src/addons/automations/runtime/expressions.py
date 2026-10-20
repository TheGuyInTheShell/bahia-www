"""Small, safe expression language for node configuration templates.

The language is intentionally smaller than Python or JavaScript.  User input is
tokenized, parsed into a private AST and evaluated by explicit dispatch; it is
never passed to ``eval``, ``exec`` or a general-purpose template engine.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable, cast

from src.addons.automations.domain.types import JsonObject, JsonValue, NodeEnvelope

EXPRESSION_KEY = "$expression"
MAX_SOURCE_CHARS = 4_096
MAX_TOKENS = 256
MAX_DEPTH = 32
MAX_INTERPOLATIONS = 32


class ExpressionError(ValueError):
    """Base class for stable expression failures."""


class ExpressionSyntaxError(ExpressionError):
    """The source is not part of the supported grammar."""


class ExpressionEvaluationError(ExpressionError):
    """The syntax is valid but cannot be evaluated for this envelope."""


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    position: int


@dataclass(frozen=True)
class _Literal:
    value: JsonValue


@dataclass(frozen=True)
class _Scope:
    name: str


@dataclass(frozen=True)
class _Member:
    source: object
    name: str


@dataclass(frozen=True)
class _Index:
    source: object
    key: int | str


@dataclass(frozen=True)
class _Call:
    source: object
    arguments: tuple[object, ...]


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")


def _decode_string(raw: str, position: int) -> str:
    result: list[str] = []
    index = 0
    escapes = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"'}
    while index < len(raw):
        char = raw[index]
        if char != "\\":
            result.append(char)
            index += 1
            continue
        index += 1
        if index >= len(raw) or raw[index] not in escapes:
            raise ExpressionSyntaxError(f"expression_escape_invalid:{position + index}")
        result.append(escapes[raw[index]])
        index += 1
    return "".join(result)


def _tokenize(source: str) -> list[_Token]:
    if len(source) > MAX_SOURCE_CHARS:
        raise ExpressionSyntaxError("expression_too_large")
    tokens: list[_Token] = []
    index = 0
    while index < len(source):
        char = source[index]
        if char.isspace():
            index += 1
            continue
        if char in ".[],()":
            tokens.append(_Token(char, char, index))
            index += 1
        elif char == "$":
            match = _IDENTIFIER.match(source, index + 1)
            if match is None:
                raise ExpressionSyntaxError(f"expression_scope_invalid:{index}")
            tokens.append(_Token("scope", match.group(0), index))
            index = match.end()
        elif char in "'\"":
            quote = char
            start = index
            index += 1
            content: list[str] = []
            while index < len(source) and source[index] != quote:
                if source[index] == "\\" and index + 1 < len(source):
                    content.extend((source[index], source[index + 1]))
                    index += 2
                else:
                    content.append(source[index])
                    index += 1
            if index >= len(source):
                raise ExpressionSyntaxError(f"expression_string_unclosed:{start}")
            tokens.append(_Token("string", _decode_string("".join(content), start), start))
            index += 1
        else:
            number = _NUMBER.match(source, index)
            if number is not None:
                tokens.append(_Token("number", number.group(0), index))
                index = number.end()
                continue
            identifier = _IDENTIFIER.match(source, index)
            if identifier is not None:
                tokens.append(_Token("identifier", identifier.group(0), index))
                index = identifier.end()
                continue
            raise ExpressionSyntaxError(f"expression_character_invalid:{index}")
        if len(tokens) > MAX_TOKENS:
            raise ExpressionSyntaxError("expression_too_many_tokens")
    tokens.append(_Token("eof", "", len(source)))
    return tokens


class _Parser:
    def __init__(self, source: str) -> None:
        self.tokens = _tokenize(source)
        self.index = 0
        self.depth = 0

    def current(self) -> _Token:
        return self.tokens[self.index]

    def take(self, kind: str) -> _Token:
        token = self.current()
        if token.kind != kind:
            raise ExpressionSyntaxError(f"expression_expected:{kind}:{token.position}")
        self.index += 1
        return token

    def parse(self) -> object:
        value = self.primary()
        if self.current().kind != "eof":
            token = self.current()
            raise ExpressionSyntaxError(f"expression_unexpected:{token.position}")
        return value

    def primary(self) -> object:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ExpressionSyntaxError("expression_too_deep")
        try:
            token = self.current()
            if token.kind == "scope":
                self.index += 1
                if token.value not in {"data", "error", "functions"}:
                    raise ExpressionSyntaxError(f"scope_unknown:{token.value}")
                value: object = _Scope(token.value)
            elif token.kind == "string":
                self.index += 1
                value = _Literal(token.value)
            elif token.kind == "number":
                self.index += 1
                value = _Literal(
                    float(token.value) if "." in token.value else int(token.value)
                )
            elif token.kind == "identifier" and token.value in {"true", "false", "null"}:
                self.index += 1
                value = _Literal({"true": True, "false": False, "null": None}[token.value])
            else:
                raise ExpressionSyntaxError(f"expression_primary_expected:{token.position}")

            while True:
                token = self.current()
                if token.kind == ".":
                    self.index += 1
                    name = self.take("identifier").value
                    if name.startswith("__"):
                        raise ExpressionSyntaxError("member_forbidden")
                    value = _Member(value, name)
                elif token.kind == "[":
                    self.index += 1
                    key_token = self.current()
                    if key_token.kind == "number":
                        self.index += 1
                        key: int | str = int(key_token.value)
                    elif key_token.kind == "string":
                        self.index += 1
                        key = key_token.value
                    else:
                        raise ExpressionSyntaxError(f"index_key_expected:{key_token.position}")
                    self.take("]")
                    value = _Index(value, key)
                elif token.kind == "(":
                    if not isinstance(value, _Member) or not isinstance(value.source, _Scope):
                        raise ExpressionSyntaxError("call_forbidden")
                    if value.source.name != "functions":
                        raise ExpressionSyntaxError("call_forbidden")
                    self.index += 1
                    args: list[object] = []
                    if self.current().kind != ")":
                        while True:
                            args.append(self.primary())
                            if self.current().kind != ",":
                                break
                            self.index += 1
                    self.take(")")
                    value = _Call(value, tuple(args))
                else:
                    break
            return value
        finally:
            self.depth -= 1


def _parse(source: str) -> object:
    return _Parser(source.strip()).parse()


@dataclass(frozen=True)
class FunctionSpec:
    name: str
    callback: Callable[[list[JsonValue]], JsonValue]
    minimum_args: int
    maximum_args: int | None = None
    description: str = ""

    def invoke(self, arguments: list[JsonValue]) -> JsonValue:
        if len(arguments) < self.minimum_args:
            raise ExpressionEvaluationError(f"function_arguments:{self.name}")
        if self.maximum_args is not None and len(arguments) > self.maximum_args:
            raise ExpressionEvaluationError(f"function_arguments:{self.name}")
        try:
            return self.callback(arguments)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ExpressionEvaluationError(f"function_type_invalid:{self.name}") from exc


def _to_number(arguments: list[JsonValue]) -> JsonValue:
    value = arguments[0]
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and value.strip():
        converted = float(value)
        return int(converted) if converted.is_integer() else converted
    raise ValueError


def _to_string(arguments: list[JsonValue]) -> JsonValue:
    value = arguments[0]
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if value is None:
        return ""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _coalesce(arguments: list[JsonValue]) -> JsonValue:
    for value in arguments:
        if value is not None:
            return value
    return None


def _default(arguments: list[JsonValue]) -> JsonValue:
    return arguments[1] if arguments[0] is None else arguments[0]


def _text_transform(arguments: list[JsonValue], method: str) -> JsonValue:
    value = arguments[0]
    if not isinstance(value, str):
        raise ValueError
    return getattr(value, method)()


def _length(arguments: list[JsonValue]) -> JsonValue:
    value = arguments[0]
    if not isinstance(value, (str, list, dict)):
        raise ValueError
    return len(value)


DEFAULT_FUNCTIONS: dict[str, FunctionSpec] = {
    "coalesce": FunctionSpec("coalesce", _coalesce, 1),
    "default": FunctionSpec("default", _default, 2, 2),
    "to_number": FunctionSpec("to_number", _to_number, 1, 1),
    "to_string": FunctionSpec("to_string", _to_string, 1, 1),
    "trim": FunctionSpec("trim", lambda args: _text_transform(args, "strip"), 1, 1),
    "lower": FunctionSpec("lower", lambda args: _text_transform(args, "lower"), 1, 1),
    "upper": FunctionSpec("upper", lambda args: _text_transform(args, "upper"), 1, 1),
    "length": FunctionSpec("length", _length, 1, 1),
}


def function_catalog() -> list[dict[str, object]]:
    """Return stable metadata for expression help and autocomplete."""
    descriptions = {
        "coalesce": "Devuelve el primer valor no nulo.",
        "default": "Usa un valor alternativo cuando el primero es nulo.",
        "length": "Devuelve la longitud de texto, lista u objeto.",
        "lower": "Convierte texto a minúsculas.",
        "to_number": "Convierte un valor a número.",
        "to_string": "Convierte un valor a texto.",
        "trim": "Quita espacios al inicio y al final.",
        "upper": "Convierte texto a mayúsculas.",
    }
    return [
        {
            "name": name,
            "minimum_args": spec.minimum_args,
            "maximum_args": spec.maximum_args,
            "description": descriptions.get(name, ""),
        }
        for name, spec in sorted(DEFAULT_FUNCTIONS.items())
    ]


@dataclass(frozen=True)
class _EvaluationContext:
    envelope: NodeEnvelope
    functions: dict[str, FunctionSpec]


def _lookup(source: object, key: int | str, context: _EvaluationContext) -> JsonValue:
    if isinstance(source, _DataRoot):
        if isinstance(key, int):
            try:
                return source.items[key]
            except IndexError as exc:
                raise ExpressionEvaluationError("path_missing") from exc
        if len(source.items) != 1:
            raise ExpressionEvaluationError("data_path_ambiguous")
        source = source.items[0]
    if isinstance(source, dict):
        if key not in source:
            raise ExpressionEvaluationError("path_missing")
        if not isinstance(key, str):
            raise ExpressionEvaluationError("path_not_indexable")
        mapping = cast(dict[str, object], source)
        return cast(JsonValue, mapping[key])
    if isinstance(source, list) and isinstance(key, int):
        try:
            return cast(JsonValue, source[key])
        except IndexError as exc:
            raise ExpressionEvaluationError("path_missing") from exc
    raise ExpressionEvaluationError("path_not_indexable")


@dataclass(frozen=True)
class _DataRoot:
    items: list[JsonObject]


def _evaluate(node: object, context: _EvaluationContext) -> JsonValue:
    if isinstance(node, _Literal):
        return node.value
    if isinstance(node, _Scope):
        if node.name == "data":
            return cast(JsonValue, _DataRoot(context.envelope["data"]))  # type: ignore[return-value]
        if node.name == "error":
            return context.envelope["error"]
        raise ExpressionEvaluationError("functions_namespace_not_value")
    if isinstance(node, _Member):
        source = _evaluate(node.source, context)
        if isinstance(source, _DataRoot):
            return _lookup(source, node.name, context)
        if isinstance(source, dict):
            if node.name not in source:
                raise ExpressionEvaluationError("path_missing")
            return cast(JsonValue, source[node.name])
        raise ExpressionEvaluationError("path_not_object")
    if isinstance(node, _Index):
        source = _evaluate(node.source, context)
        return _lookup(source, node.key, context)
    if isinstance(node, _Call):
        if not isinstance(node.source, _Member):
            raise ExpressionEvaluationError("call_forbidden")
        function = context.functions.get(node.source.name)
        if function is None:
            raise ExpressionEvaluationError(f"function_unknown:{node.source.name}")
        arguments = [_evaluate(argument, context) for argument in node.arguments]
        return function.invoke(arguments)
    raise ExpressionEvaluationError("expression_node_invalid")


def _format_value(value: JsonValue) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _parts(source: str) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    cursor = 0
    count = 0
    while cursor < len(source):
        start = source.find("{{", cursor)
        close = source.find("}}", cursor)
        if start < 0:
            if close >= 0:
                raise ExpressionSyntaxError("expression_delimiter_unexpected")
            if cursor < len(source):
                parts.append(("text", source[cursor:]))
            break
        if close >= 0 and close < start:
            raise ExpressionSyntaxError("expression_delimiter_unexpected")
        if start > cursor:
            parts.append(("text", source[cursor:start]))
        end = source.find("}}", start + 2)
        if end < 0:
            raise ExpressionSyntaxError("expression_delimiter_unclosed")
        count += 1
        if count > MAX_INTERPOLATIONS:
            raise ExpressionSyntaxError("expression_too_many_interpolations")
        parts.append(("expression", source[start + 2 : end]))
        cursor = end + 2
    return parts


def evaluate_template(
    source: str,
    envelope: NodeEnvelope,
    *,
    functions: dict[str, FunctionSpec] | None = None,
) -> JsonValue:
    """Evaluate a literal/template and preserve native type for lone expressions."""
    parts = _parts(source)
    if not any(kind == "expression" for kind, _ in parts):
        return source
    context = _EvaluationContext(envelope, functions or DEFAULT_FUNCTIONS)
    values: list[tuple[str, JsonValue]] = []
    for kind, value in parts:
        values.append((kind, _evaluate(_parse(value), context) if kind == "expression" else value))
    if len(values) == 1 and values[0][0] == "expression":
        return values[0][1]
    return "".join(_format_value(value) for _, value in values)


def resolve_config_expressions(
    value: JsonValue | dict[str, object],
    envelope: NodeEnvelope,
    *,
    functions: dict[str, FunctionSpec] | None = None,
) -> JsonValue:
    """Resolve ``{"$expression": source}`` values recursively."""
    if isinstance(value, dict):
        expression = value.get(EXPRESSION_KEY)
        if set(value) == {EXPRESSION_KEY} and isinstance(expression, str):
            return evaluate_template(expression, envelope, functions=functions)
        return {
            str(key): resolve_config_expressions(cast(JsonValue, item), envelope, functions=functions)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [resolve_config_expressions(item, envelope, functions=functions) for item in value]
    return value


def validate_expression_templates(value: JsonValue | dict[str, object]) -> None:
    """Parse every expression wrapper without executing it."""
    if isinstance(value, dict):
        expression = value.get(EXPRESSION_KEY)
        if set(value) == {EXPRESSION_KEY} and isinstance(expression, str):
            for kind, source in _parts(expression):
                if kind == "expression":
                    _parse(source)
            return
        for item in value.values():
            validate_expression_templates(cast(JsonValue, item))
    elif isinstance(value, list):
        for item in value:
            validate_expression_templates(item)


__all__ = [
    "DEFAULT_FUNCTIONS",
    "EXPRESSION_KEY",
    "ExpressionError",
    "ExpressionEvaluationError",
    "ExpressionSyntaxError",
    "FunctionSpec",
    "evaluate_template",
    "function_catalog",
    "resolve_config_expressions",
    "validate_expression_templates",
]
