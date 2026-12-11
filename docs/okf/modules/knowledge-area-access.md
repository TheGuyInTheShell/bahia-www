---
type: Application Module
title: Knowledge area access
description: Asigna áreas del corpus global de Knowledge a roles y limita el catálogo, las búsquedas y las lecturas MCP a esas asignaciones.
resource: src/modules/knowledge/area_access/
tags: [module, knowledge, access-control, roles, mcp]
status: stable
generated: { by: openai/gpt-6-luna, at: 2026-12-11T00:00:00Z }
sources:
  - id: area-access-service
    resource: src/modules/knowledge/area_access/
    title: Servicio y persistencia de acceso por área
  - id: knowledge-mcp
    resource: src/mcp/knowledge/controller.py
    title: Enforcement del acceso en herramientas MCP
  - id: role-area-editor
    resource: src/app/web/pages/settings/roles.html
    title: Editor de áreas en la administración de Roles
---

# Knowledge area access

El acceso a Knowledge se concede por combinación de categoría y área. La
asignación pertenece al rol Bahía del User autenticado; la disponibilidad de
herramientas MCP es igual para todos los usuarios autenticados.

## Comportamiento

- Los roles no tienen áreas asignadas por defecto.
- Una vista independiente de Settings administra las áreas por rol, separada
  tanto del editor general de Roles como de sus permisos de herramientas.
- `context` expone únicamente el catálogo autorizado para el rol actual.
- `search`, `find` y `get` aplican la autorización actual en cada operación.
- Una referencia previamente emitida no conserva acceso después de cambiar la
  asignación del rol.
