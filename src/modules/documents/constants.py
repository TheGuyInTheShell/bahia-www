"""Constantes del dominio de documentos.

El Markdown canónico vive en repositorios Git: uno por workspace y otro
compartido para Knowledge. Las categorías separan el corpus global del
corpus de cada workspace.
"""

# --- Ámbitos -----------------------------------------------------------------

SCOPE_WORKSPACE = "workspace"
SCOPE_KNOWLEDGE = "knowledge"

# --- Categorías --------------------------------------------------------------

#: Categorías del corpus global de Knowledge. Cada una se subdivide por área.
KNOWLEDGE_CATEGORIES = (
    "definitions",
    "workflows",
    "jobs",
    "reports",
    "decisions",
    "artifacts",
)

#: Carpetas de un workspace. Comparten la misma taxonomía que Knowledge.
WORKSPACE_CATEGORIES = KNOWLEDGE_CATEGORIES

#: Tipo OKF que corresponde al índice y a los documentos de cada categoría.
CATEGORY_TYPES = {
    "definitions": "definition",
    "workflows": "workflow",
    "jobs": "job",
    "reports": "report",
    "decisions": "decision",
    "artifacts": "artifact",
}

#: Categoría transversal que existe en todas las categorías de Knowledge.
KNOWLEDGE_SHARED_AREA = "shared"

#: Categorías que pueden recibir una promoción desde un workspace.
PROMOTABLE_CATEGORIES = (
    "definitions",
    "workflows",
    "reports",
    "decisions",
    "artifacts",
)

#: Fichero que define el alcance de un área.
INDEX_FILENAME = "index.md"

# --- Identidad del commit ----------------------------------------------------

#: Identidad del servicio que firma los commits. El autor efectivo es el
#: usuario autenticado y viaja en los trailers.
SERVICE_AUTHOR_NAME = "bah-ia"
SERVICE_AUTHOR_EMAIL = "commits@bah-ia.local"

#: Trailers de auditoría que acompañan a cada commit.
TRAILER_USER = "Bah-ia-User"
TRAILER_ACTOR = "Bah-ia-Actor"
TRAILER_SESSION = "Bah-ia-Session"
TRAILER_OPERATION = "Bah-ia-Operation"
TRAILER_SOURCE = "Bah-ia-Source"

#: Extensiones de archivo admitidas como contenido canónico.
ALLOWED_SUFFIXES = (".md",)

# --- Estado del índice -------------------------------------------------------

#: Estados del índice de embeddings de un documento.
INDEX_READY = "ready"
INDEX_STALE = "stale"
INDEX_REINDEXING = "reindexing"
