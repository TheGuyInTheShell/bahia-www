"""Módulo: autorización del Workspace.

Resuelve la identidad y las capacidades del **User autenticado**. El Actor
aporta contexto al modelo y nunca concede permisos: su descripción no
cambia el resultado de ninguna comprobación, y un Actor que pertenece a otro
User o a otro Workspace se rechaza como suplantación.

- `schemas.py` — `CapabilityState`, `KnowledgeEditorState`
- `services.py` — `AuthorizationService`
"""
