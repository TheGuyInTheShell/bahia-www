"""Parseo determinista de los comandos explícitos de Knowledge.

La extensión envía la burbuja completa que empieza con un marcador ``$[...]``.
Este módulo decide, sin ningún modelo, si el comando ya tiene la forma
parseable y, cuando no la tiene, describe el problema exacto para que el
refinador lo corrija. El resultado del refinador se vuelve a validar aquí.
"""

import re
from dataclasses import dataclass

#: Marcadores que ejecutan una búsqueda en Knowledge global.
SEARCH_COMMANDS: dict[str, str] = {
    "$[search]": "search",
    "$[search:one]": "search:one",
    "$[find]": "find",
}

#: Marcador en la primera línea, sin texto adicional.
_MARKER = re.compile(r"^\s*(\$\[[^\]\r\n]+\])\s*$")

#: Marcador que abre la primera línea aunque le siga texto.
_MARKER_PREFIX = re.compile(r"^\s*(\$\[[^\]\r\n]+\])")

#: Bloque de consulta con área opcional.
_QUERY = re.compile(
    r'^\s*<query((?:\s+[a-z_]+="[^"]*")*)>([\s\S]*?)</query>'
)
_ATTRIBUTE = re.compile(r'([a-z_]+)="([^"]*)"')
OUTPUT_FORMATS = frozenset(
    {"references", "raw", "summary", "synthesis", "mixed"}
)

#: Relleno invisible que Gemini inserta durante el streaming.
_INVISIBLE = " \t\r\n\u200b\u200c\u200d\ufeff"

MAX_QUERY_CHARS = 4000


@dataclass(frozen=True)
class KnowledgeCommand:
    """Comando explícito ya validado."""

    mode: str
    query: str
    area: str | None = None
    output_format: str = "references"


def _lines(text: str) -> list[str]:
    return text.strip(_INVISIBLE).splitlines()


def command_mode(text: str) -> str | None:
    """Modo del marcador que abre el texto, aunque falte la consulta."""
    lines = _lines(text)
    if not lines:
        return None
    match = _MARKER_PREFIX.match(lines[0])
    if match is None:
        return None
    return SEARCH_COMMANDS.get(match.group(1))


def parse_command(text: str) -> KnowledgeCommand | None:
    """Comando válido, o ``None`` cuando necesita refinarse."""
    mode = command_mode(text)
    if mode is None:
        return None
    body = "\n".join(_lines(text)[1:])
    match = _QUERY.match(body)
    if match is None:
        return None
    attributes = _attributes(match.group(1))
    if attributes is None:
        return None
    query = match.group(2).strip()
    if not query or len(query) > MAX_QUERY_CHARS:
        return None
    return KnowledgeCommand(
        mode=mode,
        query=query,
        area=attributes.get("area"),
        output_format=attributes.get(
            "format", "synthesis" if mode == "find" else "references"
        ),
    )


def _attributes(raw: str) -> dict[str, str] | None:
    attributes = _ATTRIBUTE.findall(raw)
    if "".join(f' {name}="{value}"' for name, value in attributes) != raw:
        return None
    values = dict(attributes)
    if len(values) != len(attributes) or set(values) - {"area", "format"}:
        return None
    if values.get("area") and not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,80}", values["area"]
    ):
        return None
    if values.get("format") and values["format"] not in OUTPUT_FORMATS:
        return None
    return values


def command_problem(text: str) -> str:
    """Motivo accionable que explica por qué el comando no es parseable.

    Devuelve una cadena vacía cuando el comando ya es válido. El texto se
    reenvía al refinador, así que está en inglés y nombra la corrección.
    """
    lines = _lines(text)
    if not lines:
        return "The reply is empty."

    first_line = lines[0]
    marker = _MARKER.match(first_line)
    if marker is None or marker.group(1) not in SEARCH_COMMANDS:
        if any(first_line.strip().startswith(known) for known in SEARCH_COMMANDS):
            return (
                "The command must be alone on its first line; never put the "
                "query on the same line as the command."
            )
        return (
            "The reply must start with exactly one of `$[search]`, "
            "`$[search:one]` or `$[find]` on its own first line."
        )

    body = "\n".join(lines[1:])
    match = _QUERY.match(body)
    if match is None:
        return (
            "The next line must be a well-formed `<query>...</query>` block "
            "with the search text; never omit it."
        )
    attributes = _attributes(match.group(1))
    if attributes is None:
        return (
            'The `<query>` block accepts only `area="slug"` and '
            '`format="references|raw|summary|synthesis|mixed"` attributes.'
        )
    query = match.group(2).strip()
    if not query:
        return "The `<query>` block must contain a non-empty search text."
    if len(query) > MAX_QUERY_CHARS:
        return "The search text is longer than the accepted maximum."
    return ""
