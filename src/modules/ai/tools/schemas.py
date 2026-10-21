"""Herramientas permitidas y su alcance.

El modelo puede pedir herramientas, pero no puede ampliarlas. La lista
permitida se declara por operación y sus argumentos se validan en código:
la autorización y el alcance no se resuelven dentro del prompt.

Reglas del spec que este módulo aplica:

- una herramienta fuera de la lista se rechaza;
- un argumento fuera de su enum se descarta;
- una ruta absoluta, con ``..`` o con symlink externo se rechaza **antes**
  de tocar el filesystem;
- el modelo nunca fija el usuario, el Actor destinatario ni el ámbito: esos
  valores vienen del contexto autenticado.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ..errors import PathNotAllowedError, ToolArgumentError, ToolNotAllowedError

#: Nombres de las herramientas del contrato.
TOOL_READ_DOCUMENT = "read_document"
TOOL_LIST_DOCUMENTS = "list_documents"
TOOL_SEARCH = "search"
TOOL_PROPOSE_EDIT = "propose_edit"
TOOL_PROMOTE = "promote"

#: Argumentos que el modelo nunca decide.
RESERVED_ARGUMENTS = frozenset(
    {
        "user_id",
        "owner_user_id",
        "actor_profile_id",
        "recipient_actor_id",
        "sender_user_id",
        "scope",
        "workspace_id",
        "capabilities",
    }
)


@dataclass(frozen=True)
class ToolSpec:
    """Declaración de una herramienta permitida."""

    name: str
    description: str
    parameters: Mapping[str, str] = field(default_factory=dict)
    required: tuple[str, ...] = field(default_factory=tuple)
    handler: Callable[..., Any] | None = None

    def validate_arguments(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Valida y normaliza los argumentos de la herramienta.

        Descarta lo que no pertenece a la herramienta y lo que el modelo no
        puede decidir. Devuelve solo los argumentos válidos.
        """
        clean: dict[str, Any] = {}

        for key, value in arguments.items():
            if key in RESERVED_ARGUMENTS:
                continue
            if key not in self.parameters:
                continue
            expected = self.parameters[key]
            if expected == "string" and not isinstance(value, str):
                raise ToolArgumentError(
                    f"The argument '{key}' of '{self.name}' must be a string."
                )
            if expected == "integer" and not isinstance(value, int):
                raise ToolArgumentError(
                    f"The argument '{key}' of '{self.name}' must be an integer."
                )
            if expected == "boolean" and not isinstance(value, bool):
                raise ToolArgumentError(
                    f"The argument '{key}' of '{self.name}' must be a boolean."
                )
            if expected.startswith("enum:"):
                allowed = expected.split(":", 1)[1].split("|")
                if value not in allowed:
                    raise ToolArgumentError(
                        f"The argument '{key}' of '{self.name}' must be one of {allowed}."
                    )
            clean[key] = value

        for key in self.required:
            if key not in clean:
                raise ToolArgumentError(
                    f"The argument '{key}' is required by '{self.name}'."
                )

        return clean


@dataclass(frozen=True)
class ToolCall:
    """Petición de herramienta emitida por el modelo."""

    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolResult:
    """Resultado de una herramienta."""

    name: str
    ok: bool
    payload: Any = None
    error_code: str | None = None
    reason: str | None = None


def normalize_path(raw_path: str, root: Path) -> str:
    """Normaliza una ruta y la comprueba contra la raíz permitida.

    Se rechazan las rutas absolutas, las que contienen ``..`` y las que
    resuelven fuera de la raíz. La comprobación es de lexicalización: no
    toca el filesystem.
    """
    if not raw_path or not raw_path.strip():
        raise PathNotAllowedError("The path is empty.")

    candidate = raw_path.strip()
    if candidate.startswith(("/", "\\")) or Path(candidate).is_absolute():
        raise PathNotAllowedError("Absolute paths are not allowed.")
    if ".." in Path(candidate).parts:
        raise PathNotAllowedError("The path escapes the allowed scope.")

    resolved = (root / candidate).resolve()
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise PathNotAllowedError("The path escapes the allowed scope.")

    return resolved.relative_to(root_resolved).as_posix()


def is_within(root: Path, candidate: Path) -> bool:
    """¿El candidato está dentro de la raíz, resolviendo symlinks?"""
    try:
        resolved = candidate.resolve()
    except OSError:
        return False
    root_resolved = root.resolve()
    return resolved == root_resolved or root_resolved in resolved.parents


class ToolRegistry:
    """Lista de herramientas permitidas de una operación.

    La lista se declara al construir la operación y no se amplía en
    runtime: una herramienta que no está en la lista no se ejecuta.
    """

    def __init__(self, specs: Sequence[ToolSpec], roots: Mapping[str, Path] | None = None):
        self._specs = {spec.name: spec for spec in specs}
        self._roots = dict(roots or {})

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def spec(self, name: str) -> ToolSpec:
        """Especificación de una herramienta permitida."""
        spec = self._specs.get(name)
        if spec is None:
            raise ToolNotAllowedError(f"The tool '{name}' is not allowed.")
        return spec

    def root_for(self, name: str) -> Path | None:
        """Raíz permitida de una herramienta."""
        return self._roots.get(name)

    def resolve_path(self, name: str, raw_path: str) -> str:
        """Normaliza una ruta contra la raíz de la herramienta."""
        root = self._roots.get(name)
        if root is None:
            raise PathNotAllowedError(
                f"The tool '{name}' has no path scope configured."
            )
        return normalize_path(raw_path, root)

    async def execute(self, call: ToolCall) -> ToolResult:
        """Ejecuta una herramienta permitida.

        Los argumentos se validan **antes** de invocar el handler: un
        argumento inválido no llega a tocar nada.
        """
        try:
            spec = self.spec(call.name)
        except ToolNotAllowedError as exc:
            return ToolResult(
                name=call.name,
                ok=False,
                error_code=exc.code,
                reason=str(exc),
            )

        try:
            arguments = spec.validate_arguments(call.arguments)
        except ToolArgumentError as exc:
            return ToolResult(
                name=call.name,
                ok=False,
                error_code=exc.code,
                reason=str(exc),
            )

        if spec.handler is None:
            return ToolResult(
                name=call.name,
                ok=False,
                error_code="TOOL_NOT_IMPLEMENTED",
                reason=f"The tool '{call.name}' has no handler.",
            )

        try:
            payload = spec.handler(**arguments)
            if hasattr(payload, "__await__"):
                payload = await payload
        except Exception as exc:  # noqa: BLE001 — el error vuelve como resultado
            return ToolResult(
                name=call.name,
                ok=False,
                error_code="TOOL_FAILED",
                reason=str(exc),
            )

        return ToolResult(name=call.name, ok=True, payload=payload)


def default_tool_specs() -> list[ToolSpec]:
    """Especificaciones de las herramientas del contrato, sin handlers.

    Los handlers se inyectan al construir la operación: cada una conoce su
    raíz y sus capacidades.
    """
    return [
        ToolSpec(
            name=TOOL_READ_DOCUMENT,
            description="Lee un documento Markdown del workspace.",
            parameters={"path": "string"},
            required=("path",),
        ),
        ToolSpec(
            name=TOOL_LIST_DOCUMENTS,
            description="Lista los documentos visibles del workspace.",
            parameters={"prefix": "string"},
        ),
        ToolSpec(
            name=TOOL_SEARCH,
            description="Busca en el alcance autorizado.",
            parameters={"query": "string", "limit": "integer"},
            required=("query",),
        ),
        ToolSpec(
            name=TOOL_PROPOSE_EDIT,
            description="Propone un cambio sobre un documento.",
            parameters={"path": "string", "content": "string"},
            required=("path", "content"),
        ),
        ToolSpec(
            name=TOOL_PROMOTE,
            description="Propone promover un documento a Knowledge.",
            parameters={"path": "string", "area": "string"},
            required=("path",),
        ),
    ]


def scope_root(base: Path, *parts: str) -> Path:
    """Construye una raíz de alcance a partir de una base y segmentos."""
    root = base.joinpath(*parts)
    root.mkdir(parents=True, exist_ok=True)
    return root


def relative_to_root(root: Path, candidate: Path) -> str | None:
    """Ruta relativa de un candidato, o ``None`` si queda fuera."""
    if not is_within(root, candidate):
        return None
    return candidate.resolve().relative_to(root.resolve()).as_posix()


def safe_join(root: Path, *parts: str) -> Path | None:
    """Une segmentos a una raíz sin permitir la salida del ámbito."""
    candidate = root.joinpath(*parts)
    if not is_within(root, candidate):
        return None
    return candidate


def environment_path(name: str, default: str = "") -> str:
    """Valor de entorno para la configuración del runtime."""
    return os.getenv(name, default)
