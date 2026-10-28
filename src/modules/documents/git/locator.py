"""Localizador de repositorios del corpus.

Traduce la referencia lógica de un repositorio —``workspace/<slug>`` o
``knowledge``— a su raíz física, y sólo a ella. Cualquier referencia que no
esté declarada se rechaza: es la frontera de seguridad que permite al panel
de administración explorar archivos sin abrir el sistema de archivos.
"""

from pathlib import Path

from core.config.settings import settings

from ..errors import PathNotAllowedError

#: Prefijo de los repositorios por workspace.
WORKSPACE_REF_PREFIX = "workspace/"


class RepositoryLocator:
    """Resuelve referencias de repositorio dentro de la raíz del corpus."""

    def __init__(self, root: Path | None = None, knowledge_ref: str | None = None):
        self._root_override = Path(root) if root is not None else None
        self._knowledge_ref_override = knowledge_ref

    @property
    def root(self) -> Path:
        """Raíz física de los repositorios del corpus.

        Se lee de la configuración en el momento de uso: un servicio puede
        construirse antes de que el entorno de ejecución esté resuelto.
        """
        if self._root_override is not None:
            return self._root_override
        return Path(settings.WORKSPACE_REPOS_ROOT)

    def resolve(self, repo_ref: str) -> Path:
        """Raíz física del repositorio referenciado.

        La referencia nunca se usa tal cual: se valida contra las
        referencias declaradas y la ruta resultante se comprueba contra la
        raíz, de modo que un ``..`` o un symlink no puede salir.
        """
        if not repo_ref or not repo_ref.strip():
            raise PathNotAllowedError("The repository reference is empty.")

        candidate = repo_ref.strip().replace("\\", "/").strip("/")
        if ".." in Path(candidate).parts:
            raise PathNotAllowedError("The repository reference escapes the corpus.")

        if candidate == self.knowledge_ref():
            resolved = self.root / self.knowledge_ref()
        elif candidate.startswith(WORKSPACE_REF_PREFIX):
            slug = candidate[len(WORKSPACE_REF_PREFIX) :]
            if not slug or "/" in slug:
                raise PathNotAllowedError("The repository reference is not declared.")
            resolved = self.root / slug
        else:
            raise PathNotAllowedError("The repository reference is not declared.")

        root = self.root.resolve()
        try:
            target = resolved.resolve()
        except OSError as exc:  # pragma: no cover — ruta no resoluble
            raise PathNotAllowedError("The repository reference is not resolvable.") from exc

        if target != root and root not in target.parents:
            raise PathNotAllowedError("The repository reference escapes the corpus.")

        return target

    def workspace_ref(self, slug: str) -> str:
        """Referencia lógica del repositorio de un workspace."""
        return f"{WORKSPACE_REF_PREFIX}{slug}"

    def knowledge_ref(self) -> str:
        """Referencia lógica del repositorio global de Knowledge."""
        if self._knowledge_ref_override is not None:
            return self._knowledge_ref_override
        return settings.KNOWLEDGE_REPO_REF
