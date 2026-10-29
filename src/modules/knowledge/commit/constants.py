"""Tipos OKF que un commit explícito puede promover a Knowledge."""

from ...documents.constants import CATEGORY_TYPES, PROMOTABLE_CATEGORIES

#: Tipos que pueden terminar en una categoría promocionable de Knowledge.
PROMOTABLE_TYPES = tuple(
    CATEGORY_TYPES[category] for category in PROMOTABLE_CATEGORIES
)

#: Tipo reservado a manifiestos de recursos no textuales (imagen, audio, video).
ARTIFACT_TYPE = CATEGORY_TYPES["artifacts"]

# --- Estado de la operación de commit ----------------------------------------

#: Documento normalizado y clasificado, a la espera de aprobación.
COMMIT_READY = "ready"
#: El destino necesita que la persona elija el tipo o el área.
COMMIT_NEEDS_CLARIFICATION = "needs_clarification"
#: Aprobado y escrito en Git.
COMMIT_COMMITTED = "committed"
#: Rechazado por la persona; el documento preparado se conserva en la traza.
COMMIT_REJECTED = "rejected"
#: Falló la normalización, la clasificación o la escritura.
COMMIT_FAILED = "failed"

# --- Acciones del flujo -------------------------------------------------------

COMMIT_ACTION_PREPARE = "prepare"
COMMIT_ACTION_APPROVE = "approve"
COMMIT_ACTION_REJECT = "reject"

