"""Contratos de una consulta operativa explícita."""

from dataclasses import dataclass, field

from ..providers.contracts import (
    AuthorizedDestination,
    DestinationSelection,
    DestinationSelectionInput,
    DestinationSelectorProvider,
)
from ...documents.search.schemas import SearchHit


@dataclass(frozen=True)
class QueryOperationResult:
    """Resultado de una consulta: completada o pendiente de aclaración."""

    status: str
    answer: str | None = None
    citations: tuple[str, ...] = field(default_factory=tuple)
    destinations: tuple[AuthorizedDestination, ...] = field(default_factory=tuple)
    hits: tuple[SearchHit, ...] = field(default_factory=tuple)
    clarification: str | None = None


__all__ = [
    "AuthorizedDestination",
    "DestinationSelection",
    "DestinationSelectionInput",
    "DestinationSelectorProvider",
    "QueryOperationResult",
]
