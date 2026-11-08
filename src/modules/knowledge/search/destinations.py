"""Catálogo autorizado de destinos del corpus global de Knowledge.

La carpeta de área con su ``index.md`` es el catálogo canónico (la fila
de la base de datos es un índice derivado). Los destinos se derivan del
corpus: si ninguna carpeta de área existe, solo queda ``shared``, como
en el resto de superficies de Knowledge. Nunca se inventan nombres: un
destino fuera del corpus no existe.
"""

import inspect
import re

from core.config.settings import settings

from ...documents.constants import KNOWLEDGE_CATEGORIES, KNOWLEDGE_SHARED_AREA
from ...ai.providers.contracts import AuthorizedDestination

_INDEX_PATH = re.compile(r"^([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)/index\.md$")
_DESCRIPTION = re.compile(r"^description:\s*(.+?)\s*$")


def _description_of(content: str) -> str:
    """Descripción declarada en el frontmatter del índice (si existe)."""
    lines = content.splitlines()
    try:
        start = lines.index("---")
        end = lines.index("---", start + 1)
    except ValueError:
        return ""
    for raw in lines[start + 1 : end]:
        line = raw.strip()
        match = _DESCRIPTION.match(line)
        if match:
            raw_value = match.group(1).strip()
            try:
                import json

                return str(json.loads(raw_value))
            except (ValueError, TypeError):
                return raw_value.strip("\"'")
    return ""


def _destination(
    category: str, area: str, description: str, repo_ref: str
) -> AuthorizedDestination:
    return AuthorizedDestination(
        id=f"knowledge:{category}:{area}",
        scope="knowledge",
        repo_ref=repo_ref,
        workspace_id=None,
        category=category,
        area=area,
        description=description,
    )


def knowledge_destinations(git, *, area: str | None = None) -> list[AuthorizedDestination]:
    """Destinos autorizados sobre el corpus global.

    Con área explícita: todos los destinos de esa área (la persona ya
    declaró el ámbito); la descripción de cada índice, si existe, guía al
    planificador. Sin área: una carpeta de área por cada ``index.md`` del
    corpus (la carpeta es canónica); si no existe ninguna, solo queda
    ``shared`` por categoría, que es la única área que el backend
    provisiona automáticamente.
    """
    area_slug = (area or "").strip()
    if area_slug:
        return _explicit_area_destinations(git, area_slug)
    destinations: list[AuthorizedDestination] = []
    for path in git.list_documents():
        match = _INDEX_PATH.match(path)
        if match is None:
            continue
        category, slug = match.groups()
        if category not in KNOWLEDGE_CATEGORIES:
            continue
        try:
            description = _description_of(git.read(path))
        except Exception:  # noqa: BLE001 — un índice ilegible no oculta el destino
            description = ""
        destinations.append(_destination(category, slug, description, git.repo_id))
    if not destinations:
        destinations = [
            _destination(category, KNOWLEDGE_SHARED_AREA, "", git.repo_id)
            for category in KNOWLEDGE_CATEGORIES
        ]
    return destinations


async def resolve_destinations(
    area: str | None = None,
    db=None,
    catalog=None,
    fallback=None,
) -> list[AuthorizedDestination]:
    """Resuelve el catálogo de destinos autorizados para una investigación.

    ``catalog`` inyecta el catálogo (p. ej. en pruebas); sin catálogo se
    delega en ``fallback``, el proveedor que deriva el catálogo del corpus
    (``knowledge_destinations`` sobre el repositorio canónico). El catálogo
    inyectado puede ser síncrono o async y recibe ``area`` y ``db``.
    """
    provider = catalog if catalog is not None else fallback
    if provider is None:
        return []
    result = provider(area, db)
    if inspect.isawaitable(result):
        result = await result
    return list(result or ())


def _explicit_area_destinations(git, area_slug: str) -> list[AuthorizedDestination]:
    ref = git.repo_id if hasattr(git, "repo_id") else settings.KNOWLEDGE_REPO_REF
    return [
        _destination(
            category,
            area_slug,
            _area_description(git, category, area_slug),
            ref,
        )
        for category in KNOWLEDGE_CATEGORIES
    ]


def _area_description(git, category: str, area: str) -> str:
    try:
        return _description_of(git.read(f"{category}/{area}/index.md"))
    except Exception:  # noqa: BLE001 — un índice ilegible no oculta el destino
        return ""
