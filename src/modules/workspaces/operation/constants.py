"""Constantes de estado del concepto Operation."""

# Estados de una operación.
OPERATION_ACCEPTED = "accepted"
OPERATION_PROCESSING = "processing"
OPERATION_SUCCEEDED = "succeeded"
OPERATION_REJECTED = "rejected"
OPERATION_CONFLICT = "conflict"
OPERATION_FAILED = "failed"
OPERATION_TIMED_OUT = "timed_out"

# Tipos de operación.
OPERATION_KIND_MESSAGE = "message"
OPERATION_KIND_EDIT = "edit"
OPERATION_KIND_PROMOTE = "promote"
OPERATION_KIND_SEARCH = "search"
OPERATION_KIND_REINDEX = "reindex"
