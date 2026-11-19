"""Evidencia autorizada para fundamentar un borrador de promoción.

La recuperación reutiliza la búsqueda de Knowledge y el presupuesto de
búsqueda ya configurado. Solo devuelve documentos de destinos que el backend
autorizó para esta operación: un resultado fuera del catálogo se descarta y
nunca amplía destinos ni permisos. El contenido se lee del corpus canónico,
no del fragmento indexado, para que el borrador vea el documento completo.
"""

from pathlib import Path
from collections.abc import Sequence

from core.lib.register.container import resolve
from core.lib.register.service import Service

from ...ai.configuration import AIConfigurationService
from ...ai.providers.contracts import KnowledgeEvidence
from ...documents.errors import DocumentNotFoundError
from ...documents.search.services import DocumentService, document_title
from ..search.services import KnowledgeSearchService
from .schemas import AreaChoice


class PromotionEvidenceService(Service):
    """Recupera documentos similares dentro del catálogo ya autorizado."""

    def __init__(
        self,
        search: KnowledgeSearchService | None = None,
        configuration: AIConfigurationService | None = None,
    ) -> None:
        self._search = search or resolve(KnowledgeSearchService)
        self._configuration = configuration or resolve(AIConfigurationService)

    async def gather(
        self,
        *,
        perspective: str,
        content: str,
        destinations: Sequence[AreaChoice],
        git,
        db=None,
        limit: int | None = None,
    ) -> tuple[KnowledgeEvidence, ...]:
        """Documentos similares de áreas autorizadas; nunca falla el paso."""
        budget = limit
        if budget is None:
            configuration, error = await self._configuration.get_openrouter_settings(
                db=db
            )
            if error or configuration is None:
                return ()
            budget = configuration.search_budget
        if budget <= 0:
            return ()

        results, error = await self._search.search(
            f"{perspective} {content}".strip(),
            limit=budget,
            db=db,
        )
        if error or results is None:
            return ()

        allowed = {(choice.category, choice.area) for choice in destinations}
        reader = DocumentService(git)
        evidence: list[KnowledgeEvidence] = []
        seen: set[str] = set()
        for hit in results.hits:
            parts = Path(hit.path).parts
            if len(parts) < 3 or (parts[0], parts[1]) not in allowed:
                continue
            path = "/".join(parts)
            if path in seen:
                continue
            try:
                body = reader.read_content(path)
            except DocumentNotFoundError:
                continue
            seen.add(path)
            evidence.append(
                KnowledgeEvidence(
                    reference=hit.reference or path,
                    path=path,
                    title=document_title(body, fallback=path),
                    content=body,
                    perspective=perspective,
                )
            )
        return tuple(evidence)
