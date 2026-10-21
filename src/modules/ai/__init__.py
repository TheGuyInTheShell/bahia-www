"""Módulo: AI.

Runtime de operaciones del backend: clasificación de intención, selección y
ejecución de herramientas allowlisted, síntesis y embeddings.

Cada concepto vive en su propio submódulo. Los contratos de provider
(`providers/contracts.py`) son la frontera sustituible: el grafo y el
dominio no conocen el formato de ningún proveedor.
"""

from .errors import (
    AIError,
    ClarificationRequiredError,
    InvalidProviderOutputError,
    OperationTimeoutError,
    PathNotAllowedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
    ToolArgumentError,
    ToolNotAllowedError,
)

__all__ = [
    "AIError",
    "ClarificationRequiredError",
    "InvalidProviderOutputError",
    "OperationTimeoutError",
    "PathNotAllowedError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RateLimitedError",
    "ToolArgumentError",
    "ToolNotAllowedError",
]
