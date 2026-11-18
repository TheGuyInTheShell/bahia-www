"""Lectura y búsqueda del corpus.

El alcance se decide antes de leer: un Actor sin acceso al workspace no
ve sus documentos, y un documento fuera del ámbito no se revela. Cada
resultado lleva su procedencia —ruta, commit y hash— para que el origen
sea reconstruible.
"""

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Iterable, Sequence

from ..constants import INDEX_FILENAME
from ..errors import DocumentNotFoundError
from ..git.services import GitService
from .schemas import DocumentSummary, SearchHit

#: Frontmatter OKF mínimo que exige el contrato.
OKF_REQUIRED_FIELDS = ("type", "title", "description")

_FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---[ \t]*(?:\n|$)", re.DOTALL)

#: Palabras vacías (español e inglés). No distinguen un documento de otro:
#: filtrarlas evita que ``"de la"`` devuelva el corpus entero.
_STOPWORDS = frozenset(
    {
        "a",
        "al",
        "and",
        "are",
        "con",
        "de",
        "del",
        "el",
        "en",
        "es",
        "for",
        "in",
        "is",
        "la",
        "las",
        "los",
        "of",
        "on",
        "para",
        "por",
        "que",
        "se",
        "su",
        "the",
        "to",
        "un",
        "una",
        "with",
        "y",
    }
)

#: Token de palabra: caracteres de palabra Unicode (letras y dígitos) sin
#: guion bajo, de modo que la puntuación no cree términos fantasma ni los
#: números —versiones, normas, años— desaparezcan de la consulta.
_WORD_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)


def _normalize(text: str) -> str:
    """Texto sin acentos y en minúsculas, para comparar sin ambigüedad."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    ).lower()


def _words(text: str) -> list[str]:
    """Palabras normalizadas de un texto."""
    return _WORD_PATTERN.findall(_normalize(text))


def _content_terms(query: str) -> list[str]:
    """Términos de contenido de una consulta, sin palabras vacías."""
    return [word for word in _words(query) if word not in _STOPWORDS]


def read_frontmatter(content: str) -> dict[str, str]:
    """Lee el frontmatter de un documento OKF."""
    match = _FRONTMATTER_PATTERN.match(content)
    if not match:
        return {}
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields


def body_of(content: str) -> str:
    """Markdown sin el bloque de frontmatter.

    Un documento sin frontmatter se devuelve íntegro: el cuerpo es el
    contenido tal cual, sin recortes.
    """
    match = _FRONTMATTER_PATTERN.match(content)
    if not match:
        return content
    return content[match.end() :]


def document_title(content: str, fallback: str = "") -> str:
    """Título de un documento: el del frontmatter o el primer encabezado."""
    fields = read_frontmatter(content)
    if fields.get("title"):
        return fields["title"]
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def stable_reference(path: str, content_hash: str) -> str:
    """Referencia estable de un documento.

    Es la cita que aparece en la respuesta y en la auditoría: misma ruta y
    mismo contenido, misma referencia.
    """
    digest = hashlib.sha256(f"{path}:{content_hash}".encode("utf-8")).hexdigest()
    return f"{path}@{digest[:12]}"


def excerpt_of(content: str, query: str, window: int = 240) -> str:
    """Fragmento alrededor de la primera aparición de la consulta.

    La comparación ignora mayúsculas y acentos, y el corte se hace sobre el
    contenido original: el fragmento se centra en la aparición real aunque la
    consulta llegue normalizada.
    """
    if not query:
        return content[:window]
    position = _normalize(content).find(_normalize(query))
    if position < 0:
        return content[:window]
    start = max(0, position - window // 3)
    return content[start : start + window]


class DocumentService:
    """Lectura y búsqueda sobre un repositorio de corpus."""

    def __init__(self, git: GitService):
        self._git = git

    @property
    def git(self) -> GitService:
        return self._git

    # --- Lectura ----------------------------------------------------------

    def read_document(self, path: str) -> DocumentSummary:
        """Lee un documento y devuelve su procedencia."""
        content = self._git.read(path)
        relative = self._git.relative_path(path)
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        return DocumentSummary(
            id=stable_reference(relative, content_hash),
            path=relative,
            title=document_title(content, fallback=relative),
            head_commit=self._git.head_commit_for(relative),
            content_hash=content_hash,
            area=self._area_of(relative),
            category=self._category_of(relative),
        )

    def read_content(self, path: str) -> str:
        """Contenido íntegro de un documento."""
        return self._git.read(path)

    def read_index(self, area: str) -> str:
        """Contenido del ``index.md`` de un área.

        El índice define el alcance del área: es lo que el backend
        compara con la propuesta.
        """
        index_path = f"{area.rstrip('/')}/{INDEX_FILENAME}"
        if not self._git.exists(index_path):
            raise DocumentNotFoundError(
                f"The area '{area}' has no index.md."
            )
        return self._git.read(index_path)

    def list_documents(self, prefix: str = "") -> list[DocumentSummary]:
        """Documentos del repositorio con su procedencia."""
        summaries: list[DocumentSummary] = []
        for path in self._git.list_documents(prefix):
            try:
                summaries.append(self.read_document(path))
            except DocumentNotFoundError:
                continue
        return summaries

    def _area_of(self, path: str) -> str:
        parts = Path(path).parts
        return parts[1] if len(parts) > 2 else ""

    def _category_of(self, path: str) -> str:
        parts = Path(path).parts
        return parts[0] if len(parts) > 1 else ""

    # --- Búsqueda ---------------------------------------------------------

    def search_lexical(
        self,
        query: str,
        prefix: str = "",
        limit: int = 10,
        prefixes: Sequence[str] | None = None,
    ) -> list[SearchHit]:
        """Búsqueda léxica sobre el corpus.

        Es el respaldo cuando el modelo de embeddings no está disponible.
        Los resultados conservan su procedencia y nunca se presentan como
        semánticos. ``prefixes`` permite buscar en varias carpetas de área
        a la vez; ``prefix`` se conserva para los llamadores existentes.

        La comparación ignora mayúsculas y acentos y descarta las palabras
        vacías: la puntuación es la cobertura de términos de contenido, así
        que ``score == 1.0`` significa que el documento los contiene todos.
        """
        terms = _content_terms(query or "")
        if not terms:
            return []

        roots = tuple(prefixes) if prefixes is not None else (prefix,)
        paths: list[str] = []
        seen: set[str] = set()
        for root in roots or ("",):
            for path in self._git.list_documents(root):
                if path not in seen:
                    seen.add(path)
                    paths.append(path)

        hits: list[SearchHit] = []
        for path in paths:
            try:
                content = self._git.read(path)
            except DocumentNotFoundError:
                continue

            document_terms = set(_words(content))
            matched = sum(1 for term in terms if term in document_terms)
            if not matched:
                continue

            relative = self._git.relative_path(path)
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            hits.append(
                SearchHit(
                    reference=stable_reference(relative, content_hash),
                    path=relative,
                    commit=self._git.head_commit_for(relative),
                    excerpt=excerpt_of(content, terms[0]),
                    score=matched / len(terms),
                    document_id=stable_reference(relative, content_hash),
                )
            )

        # ``-total_matched`` es redundante con ``-score``: el denominador es el
        # mismo para todos los documentos de una misma consulta.
        hits.sort(key=lambda hit: (-hit.score, hit.path))
        return hits[:limit]

    def search_semantic(
        self,
        query_vector: Sequence[float],
        vectors: Iterable[tuple[str, str, tuple[float, ...], str]],
        limit: int = 10,
    ) -> list[SearchHit]:
        """Búsqueda semántica sobre vectores ya calculados.

        Los vectores llevan su ruta, su contenido y su commit, de modo que
        el resultado conserva la procedencia aunque el índice se haya
        reconstruido.
        """
        from ...ai.embedding.services import cosine_similarity

        hits: list[SearchHit] = []
        for path, content, values, commit in vectors:
            score = cosine_similarity(tuple(query_vector), tuple(values))
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            hits.append(
                SearchHit(
                    reference=stable_reference(path, content_hash),
                    path=path,
                    commit=commit,
                    excerpt=excerpt_of(content, query_vector[0] if query_vector else ""),
                    score=score,
                    document_id=stable_reference(path, content_hash),
                )
            )

        hits.sort(key=lambda hit: (-hit.score, hit.path))
        return hits[:limit]
