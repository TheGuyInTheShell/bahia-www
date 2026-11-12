"""Servicio de Git para el corpus canónico.

Cada workspace tiene su propio repositorio y el corpus global de
Knowledge tiene el suyo. El Markdown vive ahí y Git es la fuente
canónica: la base de datos solo guarda referencias, metadatos e índices.

Invariantes que este servicio respeta:

- **un commit por operación**: una mutación aceptada produce exactamente
  un commit, y una fallida produce cero;
- **escritura atómica**: el contenido se escribe en un temporal dentro
  del mismo repositorio, se valida y se renombra; nunca queda a medias;
- **fusión de tres vías**: si el HEAD avanzó y los cambios no se solapan,
  se fusionan; si se solapan, se conserva el estado actual y se devuelve
  el contexto para reformular;
- **HEAD verificado**: se comprueba la revisión esperada justo antes de
  confirmar;
- **commits serializados**: una cola por repositorio evita dos escrituras
  concurrentes sobre el mismo árbol.
"""

import difflib
import hashlib
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Iterable, Sequence

from ..constants import (
    ALLOWED_SUFFIXES,
    SERVICE_AUTHOR_EMAIL,
    SERVICE_AUTHOR_NAME,
    TRAILER_ACTOR,
    TRAILER_OPERATION,
    TRAILER_SESSION,
    TRAILER_SOURCE,
    TRAILER_USER,
)
from ..errors import (
    DocumentNotFoundError,
    MergeConflictError,
    PathNotAllowedError,
    RevisionConflictError,
)
from .queue import RepositoryWriteQueue
from .schemas import CommitBundle, CommitContext, CommitResult, DiffResult, MergeResult

#: Cola por repositorio: serializa las escrituras sobre el mismo árbol.
_REPO_QUEUES: dict[str, RepositoryWriteQueue] = {}
_QUEUES_GUARD = threading.Lock()

#: Trailers de auditoría que no forman parte del memo indexado.
_TRAILER_NAMES = frozenset(
    {
        TRAILER_USER,
        TRAILER_ACTOR,
        TRAILER_SESSION,
        TRAILER_OPERATION,
        TRAILER_SOURCE,
    }
)


def _queue_for(repo_id: str) -> RepositoryWriteQueue:
    with _QUEUES_GUARD:
        queue = _REPO_QUEUES.get(repo_id)
        if queue is None:
            queue = RepositoryWriteQueue()
            _REPO_QUEUES[repo_id] = queue
        return queue


class GitService:
    """Operaciones Git sobre un repositorio de corpus."""

    def __init__(self, root: Path, repo_id: str = ""):
        self._root = Path(root)
        self._repo_id = repo_id or str(self._root)
        self._writer = _queue_for(self._repo_id)

    # --- Utilidades -------------------------------------------------------

    @property
    def root(self) -> Path:
        return self._root

    @property
    def repo_id(self) -> str:
        return self._repo_id

    @property
    def writer(self) -> RepositoryWriteQueue:
        """Cola compartida de escrituras del repositorio."""
        return self._writer

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """Ejecuta un comando Git en el repositorio."""
        result = subprocess.run(
            ["git", *args],
            cwd=str(self._root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if check and result.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} failed ({result.returncode}): {result.stderr.strip()}"
            )
        return result

    # --- Repositorio ------------------------------------------------------

    def ensure_repository(self) -> None:
        """Crea el repositorio si no existe.

        La rama por defecto es ``main`` y el repositorio no tiene remoto:
        el canónico es local y el versionado vive en el historial.
        """
        self._root.mkdir(parents=True, exist_ok=True)
        if (self._root / ".git").exists():
            return
        self._run("init", "--initial-branch=main")
        self._run("config", "user.name", SERVICE_AUTHOR_NAME)
        self._run("config", "user.email", SERVICE_AUTHOR_EMAIL)
        self._run("config", "commit.gpgsign", "false")
        # Un archivo vacío permite que el primer commit tenga una rama.
        keep = self._root / ".gitkeep"
        if not keep.exists():
            keep.write_text("", encoding="utf-8")

    def is_repository(self) -> bool:
        return (self._root / ".git").exists()

    # --- Rutas ------------------------------------------------------------

    def resolve_path(self, raw_path: str) -> Path:
        """Normaliza una ruta y la comprueba contra la raíz del repositorio.

        Se rechazan las rutas absolutas, las que suben con ``..`` y las
        que resuelven fuera de la raíz, incluidos los symlinks externos.
        """
        if not raw_path or not raw_path.strip():
            raise PathNotAllowedError("The path is empty.")

        candidate = raw_path.strip().replace("\\", "/")
        if candidate.startswith("/") or Path(candidate).is_absolute():
            raise PathNotAllowedError("Absolute paths are not allowed.")
        if ".." in Path(candidate).parts:
            raise PathNotAllowedError("The path escapes the allowed scope.")

        root = self._root.resolve()
        resolved = (self._root / candidate).resolve()
        if resolved != root and root not in resolved.parents:
            raise PathNotAllowedError("The path escapes the allowed scope.")

        return resolved

    def relative_path(self, raw_path: str) -> str:
        """Ruta relativa y normalizada dentro del repositorio."""
        resolved = self.resolve_path(raw_path)
        return resolved.relative_to(self._root.resolve()).as_posix()

    def is_allowed_document(self, raw_path: str) -> bool:
        """¿La ruta apunta a un documento Markdown admitido?"""
        try:
            resolved = self.resolve_path(raw_path)
        except PathNotAllowedError:
            return False
        if resolved.suffix not in ALLOWED_SUFFIXES:
            return False
        return resolved.name != ".gitkeep"

    # --- Lectura ----------------------------------------------------------

    def read(self, raw_path: str) -> str:
        """Lee el contenido canónico de un documento."""
        resolved = self.resolve_path(raw_path)
        if not resolved.exists():
            raise DocumentNotFoundError(f"The document '{raw_path}' does not exist.")
        return resolved.read_text(encoding="utf-8")

    def exists(self, raw_path: str) -> bool:
        try:
            return self.resolve_path(raw_path).exists()
        except PathNotAllowedError:
            return False

    def list_documents(self, prefix: str = "") -> list[str]:
        """Rutas relativas de los documentos del repositorio."""
        base = self._root.resolve()
        root = base / prefix if prefix else base
        if not root.exists():
            return []

        found: list[str] = []
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix not in ALLOWED_SUFFIXES:
                continue
            if ".git" in path.parts:
                continue
            found.append(path.relative_to(base).as_posix())
        return found

    def content_hash(self, raw_path: str) -> str:
        """Hash del contenido actual de un documento."""
        return hashlib.sha256(self.read(raw_path).encode("utf-8")).hexdigest()

    def head_commit(self) -> str:
        """SHA del HEAD actual."""
        result = self._run("rev-parse", "HEAD", check=False)
        if result.returncode != 0:
            return ""
        return result.stdout.strip()

    def head_commit_for(self, raw_path: str) -> str:
        """SHA del último commit que tocó un documento."""
        result = self._run("log", "-1", "--format=%H", "--", raw_path, check=False)
        return result.stdout.strip()

    def find_commit_for_operation(self, operation_id: str) -> str:
        """SHA del commit que registró una operación, si existe."""
        if not operation_id:
            return ""
        result = self._run(
            "log",
            "-1",
            "--format=%H",
            "--fixed-strings",
            "--grep",
            f"{TRAILER_OPERATION}: {operation_id}",
            check=False,
        )
        return result.stdout.strip()

    # --- Escritura --------------------------------------------------------

    def write_atomic(self, raw_path: str, content: str) -> str:
        """Escribe el contenido de forma atómica.

        El contenido va a un temporal dentro del mismo repositorio, se
        renombra encima del destino y solo entonces se puede confirmar.
        """
        resolved = self.resolve_path(raw_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)

        temporary = resolved.with_name(f".{resolved.name}.tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, resolved)
        return self.relative_path(raw_path)

    def stage(self, paths: Iterable[str]) -> None:
        """Prepara las rutas indicadas para el commit."""
        for path in paths:
            self._run("add", "--", path)

    def unstage(self, paths: Iterable[str]) -> None:
        """Quita del índice las rutas indicadas sin tocar el árbol de trabajo."""
        pending = tuple(paths)
        if not pending:
            return
        self._run("reset", "-q", "--", *pending, check=False)

    def commit(
        self,
        paths: Sequence[str],
        message: str,
        context: CommitContext,
        expected_head: str | None = None,
    ) -> CommitResult:
        """Crea **un** commit para la operación.

        ``expected_head`` es la revisión sobre la que se preparó el
        cambio. Si el HEAD ya avanzó, el commit se rechaza: la
        reconciliación y la fusión de tres vías se encargan del caso
        general.
        """
        with self.writer.write():
            current_head = self.head_commit()
            if expected_head is not None and current_head != expected_head:
                raise RevisionConflictError(
                    "The repository moved before the commit could be created."
                )

            self.stage(paths)
            if not self._has_staged_changes():
                raise RuntimeError("There is nothing to commit.")

            full_message = self._compose_message(message, context)
            self._run("commit", "-m", full_message, "--no-verify")
            commit = self.head_commit()
            return CommitResult(
                commit=commit,
                short_commit=commit[:8],
                paths=tuple(paths),
                message=message,
            )

    def _has_staged_changes(self) -> bool:
        result = self._run("diff", "--cached", "--name-only", check=False)
        return bool(result.stdout.strip())

    # --- Contenido derivado de un commit ----------------------------------

    def commit_bundle(self, commit_sha: str = "") -> CommitBundle:
        """Memo, diff y rutas de un commit ya creado.

        El memo es el mensaje sin los trailers de auditoría. El diff se
        toma frente al primer parent, de modo que un merge commit muestra
        lo que aportó la rama fusionada en lugar de un diff combinado vacío.
        """
        sha = (commit_sha or "").strip() or self.head_commit()
        raw_message = self._run("show", "-s", "--format=%B", sha).stdout
        memo, trailers = self._parse_trailers(raw_message)
        diff = self._run(
            "show",
            "--root",
            "--first-parent",
            "--format=",
            "--patch",
            "--no-color",
            "--find-renames",
            sha,
        ).stdout
        changed = self._run(
            "show", "--root", "--first-parent", "--name-only", "--format=", sha
        ).stdout
        paths = tuple(
            sorted({line.strip() for line in changed.splitlines() if line.strip()})
        )
        return CommitBundle(
            commit=sha, memo=memo, diff=diff, paths=paths, trailers=trailers
        )

    def _parse_trailers(self, raw_message: str) -> tuple[str, dict[str, str]]:
        """Separa el memo del mensaje y la metadata de auditoría."""
        memo_lines: list[str] = []
        trailers: dict[str, str] = {}
        for line in raw_message.splitlines():
            name, separator, value = line.partition(":")
            key = name.strip()
            if separator and (key in _TRAILER_NAMES or key.startswith("Bah-ia-")):
                trailers[key] = value.strip()
                continue
            memo_lines.append(line)
        return "\n".join(memo_lines).strip(), trailers

    def _compose_message(self, message: str, context: CommitContext) -> str:
        """Mensaje con los trailers de auditoría.

        El autor efectivo es el usuario autenticado; el resto de la
        procedencia viaja en los trailers, que Git conserva y que cualquier
        lector puede recuperar.
        """
        lines = [message.strip(), ""]
        lines.append(f"{TRAILER_USER}: {context.user_label or context.user_id}")
        if context.actor_profile_id is not None:
            lines.append(f"{TRAILER_ACTOR}: {context.actor_title or context.actor_profile_id}")
        if context.session_id is not None:
            lines.append(f"{TRAILER_SESSION}: {context.session_id}")
        if context.operation_id:
            lines.append(f"{TRAILER_OPERATION}: {context.operation_id}")
        if context.source:
            lines.append(f"{TRAILER_SOURCE}: {context.source}")
        for key, value in context.extra.items():
            lines.append(f"{key}: {value}")
        return "\n".join(lines)

    # --- Diff -------------------------------------------------------------

    def diff(
        self,
        raw_path: str,
        base_commit: str = "",
        head_commit: str = "",
    ) -> DiffResult:
        """Diff unificado de un documento entre dos revisiones."""
        path = self.relative_path(raw_path)
        if base_commit and head_commit:
            args = ["diff", "--unified=3", base_commit, head_commit, "--", path]
        elif base_commit:
            args = ["diff", "--unified=3", base_commit, "--", path]
        else:
            args = ["diff", "--unified=3", "--", path]

        result = self._run(*args, check=False)
        diff = result.stdout
        return DiffResult(
            path=path,
            diff=diff,
            base_commit=base_commit or self.head_commit_for(path),
            head_commit=head_commit or self.head_commit(),
            changed=bool(diff.strip()),
        )

    def diff_text(self, path: str, before: str, after: str) -> str:
        """Diff unificado entre dos contenidos."""
        return "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )

    # --- Fusión de tres vías ---------------------------------------------

    def merge_three_way(
        self,
        raw_path: str,
        base: str,
        current: str,
        proposed: str,
    ) -> MergeResult:
        """Fusiona un cambio propuesto sobre un HEAD que ya avanzó.

        Si las zonas tocadas no se solapan, la fusión es limpia. Si se
        solapan, se conserva el estado actual y se devuelve el diff del
        conflicto para que la persona reformule.
        """
        path = self.relative_path(raw_path)
        merged, conflict = _merge3(base, current, proposed)

        if conflict:
            conflict_diff = self.diff_text(path, current, proposed)
            return MergeResult(
                path=path,
                merged=current,
                conflict=True,
                conflict_diff=conflict_diff,
                base_commit=self.head_commit_for(path),
                current_commit=self.head_commit(),
            )

        return MergeResult(
            path=path,
            merged=merged,
            conflict=False,
            base_commit=self.head_commit_for(path),
            current_commit=self.head_commit(),
        )


# --- Fusión de tres vías -----------------------------------------------------

_CONFLICT_START = "<<<<<<<"
_CONFLICT_MIDDLE = "======="
_CONFLICT_END = ">>>>>>>"


def _edits(base_lines: list[str], other_lines: list[str]) -> list[tuple[int, int, list[str]]]:
    """Ediciones sobre la base: ``(inicio, fin, reemplazo)``.

    Cada edición dice qué tramo de la base se sustituye y por qué líneas.
    """
    matcher = difflib.SequenceMatcher(a=base_lines, b=other_lines)
    edits: list[tuple[int, int, list[str]]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            edits.append((i1, i2, other_lines[j1:j2]))
    return edits


def _merge3(base: str, current: str, proposed: str) -> tuple[str, bool]:
    """Fusión de tres vías sobre texto.

    Devuelve el texto fusionado y si hubo conflicto. La estrategia es de
    líneas: se identifican los tramos que cambiaron en cada lado y se
    comprueban los solapamientos. Dos inserciones en el mismo punto también
    son un conflicto: el orden entre ellas no es determinable.
    """
    base_lines = base.splitlines(keepends=True)
    current_lines = current.splitlines(keepends=True)
    proposed_lines = proposed.splitlines(keepends=True)

    current_edits = _edits(base_lines, current_lines)
    proposed_edits = _edits(base_lines, proposed_lines)

    pending: list[tuple[int, int, list[str], str]] = [
        (start, end, replacement, "current") for start, end, replacement in current_edits
    ] + [
        (start, end, replacement, "proposed") for start, end, replacement in proposed_edits
    ]
    pending.sort(key=lambda item: item[0])

    occupied: list[tuple[int, int, list[str], str]] = []
    for start, end, replacement, side in pending:
        for other_start, other_end, other_replacement, other_side in occupied:
            if other_side == side:
                continue
            if start < other_end and other_start < end:
                if (start, end) == (other_start, other_end) and (
                    replacement == other_replacement
                ):
                    # Ambos lados hicieron el mismo cambio: no hay conflicto.
                    continue
                return current, True
            if start == other_start and start == end and other_start == other_end:
                # Dos inserciones en el mismo punto: el orden no es determinable.
                return current, True
        occupied.append((start, end, replacement, side))

    result: list[str] = []
    cursor = 0
    for start, end, replacement, _side in pending:
        result.extend(base_lines[cursor:start])
        result.extend(replacement)
        cursor = end
    result.extend(base_lines[cursor:])
    return "".join(result), False


def looks_like_conflict(text: str) -> bool:
    """¿El texto contiene marcadores de conflicto?"""
    return _CONFLICT_START in text and _CONFLICT_MIDDLE in text and _CONFLICT_END in text


def strip_conflict_markers(text: str) -> str:
    """Elimina los marcadores de conflicto de un texto."""
    cleaned = re.sub(
        rf"^{re.escape(_CONFLICT_START)}.*{re.escape(_CONFLICT_END)}\n?",
        "",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    return cleaned


def raise_on_conflict(result: MergeResult) -> MergeResult:
    """Convierte un conflicto de fusión en el error de dominio."""
    if result.conflict:
        raise MergeConflictError("The changes overlap and cannot be merged.")
    return result
