"""Constantes del concepto CommandLog."""

#: Origen de la intención registrada.
SOURCE_EXPLICIT = "explicit"
SOURCE_CLASSIFIED = "classified"
SOURCE_PENDING = "pending_classification"

#: Estados de una entrada del log.
COMMAND_ACCEPTED = "accepted"
COMMAND_PENDING = "pending_classification"
COMMAND_COMPLETED = "completed"
COMMAND_REJECTED = "rejected"
COMMAND_FAILED = "failed"
COMMAND_TIMED_OUT = "timed_out"
