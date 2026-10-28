"""Constantes del índice de commits."""

#: Tipos de registro derivado de un commit.
COMMIT_KIND_MEMO = "memo"
COMMIT_KIND_DIFF = "diff"

COMMIT_KINDS = (COMMIT_KIND_MEMO, COMMIT_KIND_DIFF)

#: Estados del registro de commit.
COMMIT_INDEX_READY = "ready"
COMMIT_INDEX_STALE = "stale"

#: Motivo explícito de un registro que no se puede indexar como contenido.
REASON_EMPTY_DIFF = "empty_diff"
