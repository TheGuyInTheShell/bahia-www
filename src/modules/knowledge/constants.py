"""Constantes de estado del dominio de Knowledge."""

# Estado de un área de conocimiento.
AREA_ACTIVE = "active"
AREA_ARCHIVED = "archived"

# Ámbitos de documento.
SCOPE_KNOWLEDGE = "knowledge"

# Estados del índice de embeddings de un documento.
INDEX_READY = "ready"
INDEX_STALE = "stale"
INDEX_REINDEXING = "reindexing"

# Tipos de relación entre documentos.
RELATION_DERIVED_FROM = "derived_from"
RELATION_PROMOTED_FROM = "promoted_from"
RELATION_RELATES_TO = "relates_to"
