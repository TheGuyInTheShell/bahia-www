"""Comandos explícitos ``$[...]``.

El contrato define siete comandos: ``conversation``, ``search``,
``search:one``, ``workspace``, ``find``, ``commit`` y ``actor:<id>``.

Un comando explícito **prevalece** sobre cualquier clasificación: si el
mensaje trae un marcador, no se pregunta al modelo qué quiere decir. El
regex es un respaldo y solo se usa cuando el clasificador no está
disponible; nunca sustituye a un clasificador que funciona.
"""

import re

# Acciones del contrato.
ACTION_CONVERSATION = "conversation"
ACTION_SEARCH = "search"
ACTION_SEARCH_ONE = "search:one"
ACTION_WORKSPACE = "workspace"
ACTION_FIND = "find"
ACTION_COMMIT = "commit"
ACTION_ACTOR = "actor"

#: Comandos sin argumentos.
SIMPLE_COMMANDS = (
    ACTION_CONVERSATION,
    ACTION_SEARCH,
    ACTION_SEARCH_ONE,
    ACTION_WORKSPACE,
    ACTION_FIND,
    ACTION_COMMIT,
)

#: Todos los comandos, incluidos los parametrizados.
ALLOWED_ACTIONS = SIMPLE_COMMANDS + (ACTION_ACTOR,)

#: Marcador de comando explícito.
COMMAND_PATTERN = re.compile(r"\[\s*([^\]]+?)\s*\]")


class CommandMatch:
    """Comando explícito detectado en un texto."""

    __slots__ = ("action", "argument", "raw")

    def __init__(self, action: str, argument: str | None = None, raw: str = ""):
        self.action = action
        self.argument = argument
        self.raw = raw

    @property
    def is_known(self) -> bool:
        """¿El comando pertenece al contrato?"""
        if self.action == ACTION_ACTOR:
            return bool(self.argument)
        return self.action in SIMPLE_COMMANDS

    def __repr__(self) -> str:  # pragma: no cover — ayuda de depuración
        return f"CommandMatch(action={self.action!r}, argument={self.argument!r})"


def extract_command(text: str) -> CommandMatch | None:
    """Busca el primer comando explícito del contrato en un texto.

    El contenido del marcador se resuelve en este orden: primero como
    comando simple —``search`` o ``search:one``, que lleva dos puntos
    dentro del nombre— y después como ``actor:<id>``, donde los dos
    puntos separan el comando de su argumento.

    Devuelve ``None`` cuando no hay marcador o cuando el marcador no
    pertenece al contrato: en ese caso decide el clasificador.
    """
    for match in COMMAND_PATTERN.finditer(text or ""):
        content = match.group(1).strip()
        if not content:
            continue

        lowered = content.lower()
        if lowered in SIMPLE_COMMANDS:
            return CommandMatch(action=lowered, raw=match.group(0))

        if lowered.startswith(f"{ACTION_ACTOR}:"):
            argument = content[len(ACTION_ACTOR) + 1 :].strip()
            if argument:
                return CommandMatch(
                    action=ACTION_ACTOR, argument=argument, raw=match.group(0)
                )

    return None
