---
type: Domain
title: Dominio transversal
description: Los dos services de src/domain/ que coordinan más de un módulo: menú y personalización del sistema.
resource: src/domain/
tags: [domain, menu, personalization, orchestration]
status: stable
generated: { by: cline/cline, at: 2026-10-20T00:00:00Z }
sources:
  - id: domain-tree
    resource: src/domain/
    title: Árbol de src/domain/ de bah-ia
    author: human:elies
---

# Dominio transversal

`src/domain/` contiene la lógica que coordina más de un módulo. En `bah-ia`
existen **dos services**:

| Service | Archivo | Responsabilidad |
|---|---|---|
| `MenuService` | `services/menu.py` | construye el menú de la UI filtrado por permisos del usuario |
| `SystemPersonalizationService` | `services/system_personalization.py` | lee y guarda la configuración de apariencia del sistema |

## Estructura del directorio

```text
src/domain/
  __init__.py
  schemas/
    __init__.py      # reexporta .decorators y .inventory_elements (ambos ausentes)
  services/
    menu.py
    system_personalization.py
  types/
    __init__.py
```

Hay además directorios `conectors/`, `exceptions/`, `hooks/` y `repository/`
que **contienen únicamente `__pycache__`**: no hay código fuente en ellos.

## MenuService

`MenuService` consulta `Permission` y `RolePermission` para saber qué permisos
tiene el usuario, los cruza con el árbol declarado en
[`src/app/context/menu.py`](../../src/app/context/menu.py) y con las extensiones
de menú de los addons (`merge_menu_extensions`), y devuelve el menú filtrado.
Está decorado con `func_cached` e inyecta `UsersService`.

## SystemPersonalizationService

`SystemPersonalizationService` depende de `OptionsRepository` para leer y
guardar la personalización. Los valores por defecto son:

```python
DEFAULT_PERSONALIZATION = {
    "theme": "light",
    "palette": "default",
    "palette_colors": {},
    "custom_palettes": [],
}
```

La configuración se inyecta en cada request por
`SystemPersonalizationMiddleware` (`src/lifespan/system_personalization.py`) y se
expone a Jinja mediante `personalization_context_processor`.

## Regla de dependencia

Los módulos no importan `src/domain`. El dominio puede importar módulos y
combinar sus services/repositories mediante las decoraciones de inyección.

## Bloqueos

`src/domain/schemas/__init__.py` reexporta nombres de dos módulos que **no
existen**: `src/domain/schemas/decorators.py` y
`src/domain/schemas/inventory_elements.py`. Cualquier `import src.domain.schemas`
falla con `ModuleNotFoundError`, lo que rompe la recolección de los tests de
dominio y de opciones. Ver [Validación](../validation.md).

