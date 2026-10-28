"""Schemas del servicio de Git."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CommitResult:
    """Commit creado por una operación."""

    commit: str
    short_commit: str
    paths: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class DiffResult:
    """Diff unificado entre dos revisiones."""

    path: str
    diff: str
    base_commit: str
    head_commit: str
    changed: bool


@dataclass(frozen=True)
class MergeResult:
    """Resultado de una fusión de tres vías."""

    path: str
    merged: str
    conflict: bool
    conflict_diff: str = ""
    base_commit: str = ""
    current_commit: str = ""


@dataclass(frozen=True)
class CommitBundle:
    """Contenido derivado de un commit ya creado.

    ``memo`` es el mensaje sin los trailers de auditoría; ``diff`` es el
    parche consolidado frente al primer parent y ``paths`` las rutas que
    tocó el commit. Los trailers se conservan aparte para no duplicarlos
    en el memo indexado.
    """

    commit: str
    memo: str
    diff: str
    paths: tuple[str, ...]
    trailers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CommitContext:
    """Procedencia de una mutación.

    El autor efectivo es el usuario autenticado. El Actor, la sesión y la
    operación viajan en los trailers del commit: la auditoría se puede
    reconstruir desde el propio repositorio.
    """

    user_id: int
    user_label: str
    actor_profile_id: int | None = None
    actor_title: str = ""
    session_id: int | None = None
    operation_id: str = ""
    source: str = ""
    extra: dict[str, str] = field(default_factory=dict)
