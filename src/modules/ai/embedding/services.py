"""Embeddings locales multilingües.

El adapter por defecto es determinista y sin dependencias pesadas: un
hash proyectado a un vector de dimensión fija. No pretende ser semántico,
pero cumple el contrato —dimensión constante, modelo y versión por
vector, fragmentación determinista ligada al hash del contenido— y permite
sustituirlo por un modelo multilingüe real detrás de la misma interfaz.

La elección del modelo es una decisión de despliegue: el backend solo
exige que el vector declare su modelo y su versión.
"""

import math
from typing import Any

from core.config.settings import settings
from loguru import logger

from ..errors import InvalidProviderOutputError, ProviderUnavailableError
from ..providers.contracts import (
    EmbeddingInput,
    Vector,
    chunk_id_for,
    chunk_text,
    text_hash,
)


class LocalEmbeddingProvider:
    """Provider de embeddings local, determinista y sin red."""

    def __init__(
        self,
        model_id: str | None = None,
        model_version: str | None = None,
        dimensions: int | None = None,
        max_chars: int | None = None,
    ):
        self._model_id = model_id if model_id is not None else settings.EMBEDDING_MODEL_ID
        self._model_version = (
            model_version if model_version is not None else settings.EMBEDDING_MODEL_VERSION
        )
        self._dimensions = (
            dimensions if dimensions is not None else settings.EMBEDDING_DIMENSIONS
        )
        self._max_chars = max_chars if max_chars is not None else settings.EMBEDDING_MAX_CHARS

    @property
    def available(self) -> bool:
        """El provider local siempre está disponible."""
        return True

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def chunk(self, text: str, content_hash: str) -> list[tuple[str, str]]:
        """Fragmenta el texto y devuelve ``(chunk_id, chunk_text)``.

        La fragmentación es determinista y depende del hash del contenido:
        el mismo contenido produce siempre los mismos identificadores.
        """
        chunks = chunk_text(text, self._max_chars)
        return [
            (chunk_id_for(content_hash, index, chunk), chunk)
            for index, chunk in enumerate(chunks)
        ]

    async def embed(self, input: EmbeddingInput) -> list[Vector]:
        """Vectoriza los textos de una petición."""
        if not input.texts:
            return []

        vectors: list[Vector] = []
        for index, text in enumerate(input.texts):
            chunk_id = chunk_id_for(input.content_hash, index, text)
            values = self._project(text)
            vectors.append(
                Vector(
                    chunk_id=chunk_id,
                    chunk_text_hash=text_hash(text),
                    values=values,
                    model_id=self._model_id,
                    model_version=input.model_version or self._model_version,
                    dimensions=self._dimensions,
                )
            )
        return vectors

    def _project(self, text: str) -> tuple[float, ...]:
        """Proyecta un texto a un vector de dimensión fija y normalizado."""
        if not text:
            return tuple([0.0] * self._dimensions)

        values: list[float] = []
        for index in range(self._dimensions):
            digest = 0.0
            seed = index + 1
            for char in text:
                seed = (seed * 131 + ord(char)) % 1_000_003
                digest += math.sin((seed + index) * 0.0001)
            values.append(digest / max(1, len(text)))

        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        return tuple(round(value / norm, 8) for value in values)

    def validate(self, vectors: list[Vector], expected: int) -> None:
        """Comprueba cantidad, dimensión y finitud antes de escribir."""
        if len(vectors) != expected:
            raise InvalidProviderOutputError(
                f"The provider returned {len(vectors)} vectors for {expected} texts."
            )
        for vector in vectors:
            if vector.dimensions != self._dimensions:
                raise InvalidProviderOutputError(
                    "The provider returned a vector with an unexpected dimension."
                )
            if len(vector.values) != vector.dimensions:
                raise InvalidProviderOutputError(
                    "The provider returned a vector whose length does not match its dimension."
                )
            if not all(math.isfinite(value) for value in vector.values):
                raise InvalidProviderOutputError(
                    "The provider returned a vector with non-finite values."
                )


class SentenceTransformerEmbeddingProvider:
    """Provider sobre un modelo multilingüe local.

    Requiere ``sentence-transformers`` y el modelo en disco. Si no está
    disponible, el backend lo dice de forma explícita en lugar de degradar
    la búsqueda a un vector que no significa nada.
    """

    def __init__(
        self,
        model_id: str | None = None,
        model_version: str | None = None,
        dimensions: int | None = None,
        max_chars: int | None = None,
    ):
        self._model_id = model_id if model_id is not None else settings.EMBEDDING_MODEL_ID
        self._model_version = (
            model_version if model_version is not None else settings.EMBEDDING_MODEL_VERSION
        )
        self._dimensions = (
            dimensions if dimensions is not None else settings.EMBEDDING_DIMENSIONS
        )
        self._max_chars = max_chars if max_chars is not None else settings.EMBEDDING_MAX_CHARS
        self._model: Any = None

    @property
    def available(self) -> bool:
        try:
            import sentence_transformers  # noqa: F401
        except ImportError:
            return False
        return True

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ProviderUnavailableError(
                "sentence-transformers is not installed."
            ) from exc
        logger.info(f"[embedding] loading model {self._model_id}")
        self._model = SentenceTransformer(self._model_id)
        return self._model

    def chunk(self, text: str, content_hash: str) -> list[tuple[str, str]]:
        chunks = chunk_text(text, self._max_chars)
        return [
            (chunk_id_for(content_hash, index, chunk), chunk)
            for index, chunk in enumerate(chunks)
        ]

    async def embed(self, input: EmbeddingInput) -> list[Vector]:
        if not input.texts:
            return []
        model = self._load()
        raw = model.encode(list(input.texts), normalize_embeddings=True)

        vectors: list[Vector] = []
        for index, (values, text) in enumerate(zip(raw, input.texts)):
            vector_values = tuple(float(value) for value in values)
            vectors.append(
                Vector(
                    chunk_id=chunk_id_for(input.content_hash, index, text),
                    chunk_text_hash=text_hash(text),
                    values=vector_values,
                    model_id=self._model_id,
                    model_version=input.model_version or self._model_version,
                    dimensions=len(vector_values),
                )
            )
        return vectors

    def validate(self, vectors: list[Vector], expected: int) -> None:
        if len(vectors) != expected:
            raise InvalidProviderOutputError(
                f"The provider returned {len(vectors)} vectors for {expected} texts."
            )
        for vector in vectors:
            if len(vector.values) != vector.dimensions:
                raise InvalidProviderOutputError(
                    "The provider returned a vector whose length does not match its dimension."
                )
            if not all(math.isfinite(value) for value in vector.values):
                raise InvalidProviderOutputError(
                    "The provider returned a vector with non-finite values."
                )


def cosine_similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Similitud del coseno entre dos vectores."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left)) or 1.0
    right_norm = math.sqrt(sum(b * b for b in right)) or 1.0
    return dot / (left_norm * right_norm)
