"""Módulo: Knowledge.

Base de Knowledge: catálogo de áreas, referencias a documentos globales,
relaciones de procedencia e índice de embeddings del corpus global.

Cada concepto vive en su propio submódulo con sus `models.py`,
`schemas.py`, `repository.py` y `services.py`. El padre guarda lo
transversal: los errores base del dominio.
"""

from .exceptions import KnowledgeError, ValidationFailedError

__all__ = ["KnowledgeError", "ValidationFailedError"]
