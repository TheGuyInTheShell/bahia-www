"""Módulo: Embedding.

Índice de vectores del corpus de un Workspace. Es derivado: un cambio en el
documento invalida las versiones anteriores y un fallo de indexación deja
el documento committed con el índice `stale`.

- `models.py` — `Embedding`
- `repository.py` — `EmbeddingRepository`
- `services.py` — `EmbeddingService`
"""
