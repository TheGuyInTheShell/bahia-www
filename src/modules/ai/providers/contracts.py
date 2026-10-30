"""Contratos de los adaptadores de proveedor.

Las interfaces son internas del backend y asíncronas. El grafo y el
dominio no conocen el formato de ningún proveedor: un adapter se sustituye
sin cambiar el contrato del flujo.

Ninguno de estos adapters autoriza usuarios ni decide rutas del sistema de
archivos: la autorización se aplica antes, en código determinista.

Regla de idioma: **el prompt de sistema siempre está en inglés** y la
**respuesta sigue el idioma de la persona**. El idioma viaja explícito en
la petición, de modo que el provider no tiene que adivinarlo y el
backend no depende de que el modelo acierte.
"""

import re
from dataclasses import dataclass, field
from typing import Protocol, Sequence


#: Idioma por defecto cuando no se puede determinar el de la persona.
DEFAULT_LANGUAGE = "en"

#: Idiomas con una marca distintiva suficiente para detectarlos.
_LANGUAGE_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("es", (" el ", " la ", " los ", " las ", " de ", " que ", " por ", " para ")),
    ("pt", (" o ", " os ", " das ", " que ", " para ", " não ")),
    ("en", (" the ", " and ", " of ", " to ", " for ", " is ")),
    ("fr", (" le ", " la ", " les ", " des ", " que ", " pour ")),
    ("de", (" der ", " die ", " das ", " und ", " für ", " ist ")),
    ("it", (" il ", " la ", " che ", " per ", " non ")),
)

_WORD_PATTERN = re.compile(r"[^\W\d_]+", re.UNICODE)


def detect_language(text: str, fallback: str = DEFAULT_LANGUAGE) -> str:
    """Detecta el idioma de un texto.

    Es una heurística simple por palabras marcadoras: sirve para decidir
    el idioma de la respuesta cuando la persona no lo pide de forma
    explícita. Si no hay señal, se devuelve el respaldo.
    """
    if not text or not text.strip():
        return fallback

    words = [word.lower() for word in _WORD_PATTERN.findall(text)]
    if not words:
        return fallback

    sample = " " + " ".join(words[:60]) + " "
    scores: dict[str, int] = {}
    for language, markers in _LANGUAGE_MARKERS:
        hits = sum(1 for marker in markers if marker in sample)
        if hits:
            scores[language] = hits

    if not scores:
        return fallback

    best = max(scores.items(), key=lambda item: item[1])
    if best[1] < 2:
        return fallback
    return best[0]


def resolve_language(
    requested: str | None,
    text: str = "",
    fallback: str = DEFAULT_LANGUAGE,
) -> str:
    """Idioma de la respuesta.

    Precedencia: lo que la persona pide explícitamente, luego el idioma
    detectado en su texto y por último el respaldo del servidor.
    """
    if requested:
        normalized = requested.strip().lower()
        if normalized:
            return normalized
    return detect_language(text, fallback=fallback)


# --- Clasificación ----------------------------------------------------------


@dataclass(frozen=True)
class ClassifierInput:
    """Petición de clasificación de intención.

    ``locale`` es el idioma de la persona: sirve para que la aclaración
    que el modelo proponga esté en su idioma, no en el del prompt.
    """

    instruction: str
    explicit_command: str | None
    allowed_actions: tuple[str, ...]
    locale: str
    operation_id: str


@dataclass(frozen=True)
class ClassifierResult:
    """Intención clasificada.

    ``action`` siempre pertenece a ``allowed_actions``: una salida fuera del
    enum se descarta y se convierte en un error de proveedor.
    """

    action: str
    confidence: float
    recipient_id: str | None = None
    reason_codes: tuple[str, ...] = field(default_factory=tuple)


class ClassifierProvider(Protocol):
    """Clasifica la intención del usuario."""

    async def classify(self, input: ClassifierInput) -> ClassifierResult: ...


class CommandRefinementProvider(Protocol):
    """Normaliza un comando explícito sin decidir su intención ni permisos."""

    async def refine(
        self,
        content: str,
        problem: str,
        *,
        locale: str = "",
        operation_id: str = "",
    ) -> str: ...


@dataclass(frozen=True)
class ChoiceClassificationInput:
    """Elección entre opciones que el backend ya construyó.

    ``choices`` es cerrado: un valor fuera de la lista invalida la salida.
    ``descriptions`` explica el alcance de cada opción al proveedor.
    """

    instruction: str
    choices: tuple[str, ...]
    descriptions: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    system_instructions: str = ""
    locale: str = ""
    operation_id: str = ""


@dataclass(frozen=True)
class ChoiceClassificationResult:
    """Opción elegida y certeza declarada por el proveedor."""

    choice: str
    confidence: float


# --- Síntesis ----------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """Fragmento de contexto con su procedencia estable."""

    reference: str
    path: str
    commit: str
    excerpt: str
    score: float = 0.0


@dataclass(frozen=True)
class SynthesisInput:
    """Petición de síntesis.

    ``system_prompt`` siempre está en inglés. ``language`` es el idioma de
    la respuesta, no del prompt.
    """

    system_prompt: str
    user_prompt: str
    context: tuple[Source, ...]
    language: str
    token_budget: int
    operation_id: str
    tool_names: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class SynthesisResult:
    """Respuesta sintetizada a partir del contexto recuperado."""

    text: str
    citations: tuple[str, ...]
    model: str
    language: str


class SynthesisProvider(Protocol):
    """Genera una respuesta a partir del contexto permitido."""

    async def generate(self, input: SynthesisInput) -> SynthesisResult: ...


# --- Embeddings --------------------------------------------------------------


@dataclass(frozen=True)
class Vector:
    """Vector de un fragmento, con el modelo y la versión que lo produjo."""

    chunk_id: str
    chunk_text_hash: str
    values: tuple[float, ...]
    model_id: str
    model_version: str
    dimensions: int


@dataclass(frozen=True)
class EmbeddingInput:
    """Textos a vectorizar con su hash de contenido."""

    texts: tuple[str, ...]
    content_hash: str
    model_version: str


class EmbeddingProvider(Protocol):
    """Vectoriza fragmentos de documento."""

    async def embed(self, input: EmbeddingInput) -> list[Vector]: ...


# --- Utilidades --------------------------------------------------------------


def chunk_text(text: str, max_chars: int) -> list[str]:
    """Trocea el texto de forma determinista.

    El corte es por límites de línea y, si una línea es más larga que el
    límite, por caracteres. Es determinista: el mismo texto produce siempre
    los mismos fragmentos.
    """
    if not text:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_length = 0

    for line in text.splitlines():
        if len(line) > max_chars:
            if current:
                chunks.append("\n".join(current))
                current = []
                current_length = 0
            for start in range(0, len(line), max_chars):
                chunks.append(line[start : start + max_chars])
            continue

        extra = len(line) + (1 if current else 0)
        if current_length + extra > max_chars:
            chunks.append("\n".join(current))
            current = [line]
            current_length = len(line)
        else:
            current.append(line)
            current_length += extra

    if current:
        chunks.append("\n".join(current))
    return chunks


def chunk_id_for(content_hash: str, index: int, text: str) -> str:
    """Identificador estable de un fragmento.

    Depende del hash del contenido, del índice y del hash del texto: el
    mismo contenido produce los mismos identificadores.
    """
    import hashlib

    digest = hashlib.sha256(
        f"{content_hash}:{index}:{text}".encode("utf-8")
    ).hexdigest()
    return digest[:32]


def text_hash(text: str) -> str:
    """Hash del texto de un fragmento."""
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()

# --- Selección de destinos autorizados --------------------------------------


@dataclass(frozen=True)
class AuthorizedDestination:
    """Destino que el backend ha autorizado para esta petición."""

    id: str
    scope: str
    repo_ref: str
    workspace_id: int | None
    category: str
    area: str
    description: str = ""


@dataclass(frozen=True)
class DestinationSelectionInput:
    """Catálogo cerrado que el selector puede elegir."""

    instruction: str
    destinations: tuple[AuthorizedDestination, ...]
    locale: str
    operation_id: str


@dataclass(frozen=True)
class DestinationSelection:
    """IDs elegidos del catálogo, con confianza y aclaración opcional."""

    target_ids: tuple[str, ...] = field(default_factory=tuple)
    confidence: float = 0.0
    clarification: str | None = None


class DestinationSelectorProvider(Protocol):
    """Elige destinos del catálogo; nunca inventa IDs ni permisos."""

    async def select_destinations(
        self, input: DestinationSelectionInput
    ) -> DestinationSelection: ...
