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
#: Rechazado por la persona. En el flujo de un solo documento se conserva el
#: preparado en la traza; la declinación multi-documento usa el mismo estado
#: terminal pero borra los cuerpos pendientes.
COMMIT_REJECTED = "rejected"
#: Falló la normalización, la clasificación o la escritura.
COMMIT_FAILED = "failed"

# --- Acciones del flujo -------------------------------------------------------

COMMIT_ACTION_PREPARE = "prepare"
COMMIT_ACTION_APPROVE = "approve"
COMMIT_ACTION_REJECT = "reject"
COMMIT_ACTION_DECLINE = "decline"

# --- Documentos de una promoción multi-documento -----------------------------

#: Etapa del especialista que produjo un documento preparado.
SPECIALIST_PENDING = "pending"
SPECIALIST_RUNNING = "running"
SPECIALIST_DONE = "done"
SPECIALIST_FAILED = "failed"

#: Rectificación única por operación: sin solicitar, en curso o resuelta.
RECTIFICATION_NONE = "none"
RECTIFICATION_PENDING = "pending"
RECTIFICATION_APPLIED = "applied"
RECTIFICATION_FAILED = "failed"

#: Falta decidir el contenido o el destino de uno o más documentos preparados.
#: Cabe en la columna ``needs`` (8 caracteres) del flujo de un solo documento.
COMMIT_NEEDS_DOCUMENT = "document"

