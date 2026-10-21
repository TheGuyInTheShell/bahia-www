"""Módulo: documents.

Corpus canónico en Git: un repositorio por workspace y otro compartido
para Knowledge. La base de datos guarda referencias, metadatos e índices
derivados; Git es la fuente de verdad.

Cada concepto vive en su propio submódulo con sus `models.py`,
`schemas.py`, `repository.py` y `services.py`.
"""

from .errors import (
    DocumentError,
    DocumentNotFoundError,
    IndexStaleError,
    MergeConflictError,
    OkfValidationError,
    PathNotAllowedError,
    RevisionConflictError,
    ValidationFailedError,
)

__all__ = [
    "DocumentError",
    "DocumentNotFoundError",
    "IndexStaleError",
    "MergeConflictError",
    "OkfValidationError",
    "PathNotAllowedError",
    "RevisionConflictError",
    "ValidationFailedError",
]
