"""Clasificación del destino de un commit a Knowledge.

El clasificador es el modelo guardado en Options (``classifier_model``), leído
a través de la configuración OpenRouter cacheada: el código no fija un
proveedor ni un modelo. El modelo recibe solo opciones que el backend ya
construyó —los tipos OKF promocionables y las áreas existentes de una
categoría, con el alcance que declara su ``index.md``—. El backend sigue
siendo quien valida el destino y confirma el commit; este módulo no decide
permisos ni rutas.
"""

from core.lib.register.container import resolve

from ...ai.errors import ProviderUnavailableError
from ...ai.providers.contracts import (
    ChoiceClassificationInput,
    ChoiceClassificationResult,
)
from .constants import PROMOTABLE_TYPES
from .schemas import AreaChoice

#: Instrucciones del clasificador de tipo. Siempre en inglés.
TYPE_SYSTEM_PROMPT = (
    "You classify one OKF Markdown document into exactly one document type. "
    "Choose only from these types: {types}. "
    "A definition explains what something is; a workflow explains how a concept "
    "or technology is applied in the company; a report records findings; a "
    "decision records a choice and its rationale. "
    "An artifact is the manifest of a non-text resource —an image, audio or "
    "video— that declares a `resource` reference; never choose artifact for "
    "narrative or explanatory text. "
    "Never invent a type. Reason internally and answer only with the chosen type."
)

#: Instrucciones del clasificador de área. Siempre en inglés.
AREA_SYSTEM_PROMPT = (
    "You choose the Knowledge area that should receive one OKF document. "
    "Each choice is an existing area of the category '{category}' and its "
    "description states the scope that area covers. "
    "Choose the single area whose scope matches the document. "
    "Never invent an area. Reason internally and answer only with the chosen area."
)


class KnowledgeCommitClassifier:
    """Clasifica tipo y área sobre catálogos cerrados que arma el backend."""

    def __init__(self, provider=None) -> None:
        self._provider = provider
        self._provider_key: tuple[str, str] | None = None

    async def _provider_instance(self, db=None, cache=None):
        """Proveedor del modelo guardado, reutilizado entre commits.

        La configuración llega cacheada por ``AIConfigurationService``; el
        proveedor se conserva mientras el modelo y la URL base no cambien.
        """
        if self._provider is not None and self._provider_key is None:
            return self._provider

        from ...ai.configuration import AIConfigurationService

        configuration, error = await resolve(
            AIConfigurationService
        ).get_openrouter_settings(db=db, cache=cache)
        if error:
            raise error

        model = configuration.classifier_model
        if not model:
            raise ProviderUnavailableError(
                "The classifier model is not configured in Options."
            )
        key = (configuration.base_url, model)
        if self._provider is None or self._provider_key != key:
            from ...ai.classifier.openrouter import OpenRouterClassifierProvider

            self._provider = OpenRouterClassifierProvider(
                model=model, base_url=configuration.base_url
            )
            self._provider_key = key
        return self._provider

    async def classify_type(
        self,
        content: str,
        *,
        types: tuple[str, ...] | None = None,
        locale: str = "",
        operation_id: str = "",
        db=None,
        cache=None,
    ) -> ChoiceClassificationResult:
        """Elige el tipo OKF del documento entre los promocionables."""
        choices = types or PROMOTABLE_TYPES
        provider = await self._provider_instance(db=db, cache=cache)
        return await provider.classify_choice(
            ChoiceClassificationInput(
                instruction=content,
                choices=choices,
                system_instructions=TYPE_SYSTEM_PROMPT.format(
                    types=", ".join(choices)
                ),
                locale=locale,
                operation_id=operation_id,
            )
        )

    async def classify_area(
        self,
        content: str,
        *,
        category: str,
        areas: tuple[AreaChoice, ...],
        locale: str = "",
        operation_id: str = "",
        db=None,
        cache=None,
    ) -> ChoiceClassificationResult:
        """Elige el área del documento entre las existentes en la categoría."""
        if not areas:
            raise ValueError("An area classification needs at least one area.")
        provider = await self._provider_instance(db=db, cache=cache)
        return await provider.classify_choice(
            ChoiceClassificationInput(
                instruction=content,
                choices=tuple(area.area for area in areas),
                descriptions=tuple((area.area, area.description) for area in areas),
                system_instructions=AREA_SYSTEM_PROMPT.format(category=category),
                locale=locale,
                operation_id=operation_id,
            )
        )
