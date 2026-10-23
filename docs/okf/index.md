---
okf_version: "0.2"
---

# BAH IA — base de conocimiento

Bundle OKF del backend activo de `bah-ia/backend`. Describe el estado **verificado**
del código: los módulos que existen, los que no, los contratos HTTP reales, la UI
server-rendered, el runtime y los bloqueos de ejecución.

Este bundle documenta **solo** `bah-ia`. No compara con ningún sistema anterior:
el backend se documenta por lo que hace, no por su delta.

## Lectura rápida
- [Arquitectura](./architecture.md) - capas, arranque, auto-registro, convención de submódulos y regla de dependencia.
- [Conceptos](./concepts.md) - vocabulario real del sistema y límites de lo implementado.
- [Módulos](./modules/) - catálogo de los módulos de `src/modules/`.
- [Dominio](./domain/) - los dos services transversales que existen hoy.
- [API](./api/) - los 12 controllers y sus 69 rutas registradas.
- [Frontend](./frontend/) - 6 templates, 4 partials y los assets TypeScript.
- [Runtime y seguridad](./runtime/) - Shield, lifecycle, plugins y providers.
- [Persistencia](./data.md) - base unificada, modelos, Turso, soft-delete y migraciones.
- [Addons](./addons.md) - el addon `automations` y el middleware de sesión.
- [Pruebas y validación](./testing.md) - organización de la suite y estado real de ejecución.

## Estado de ejecución

El bundle distingue tres situaciones, y cada catálogo las marca explícitamente:

| Situación | Significado |
|---|---|
| **Implementado** | El código existe y es importable. |
| **Ausente** | El concepto no existe en `bah-ia` y no se documenta porque no forma parte del producto. |
| **Bloqueado** | El código existe pero no es utilizable en runtime por un import roto. |

Ver [Validación](./validation.md) para la evidencia de arranque y de tests.

## Alcance vigente

`bah-ia` es una plataforma de identidad, administración, personalización y
automatizaciones, y la base backend de colaboración y conocimiento: workspaces,
actores contextuales, mensajería dirigida, documentos Markdown con
trazabilidad y promoción a Knowledge. Los submódulos `workspaces`,
`knowledge`, `documents` y `ai` cubren esa base; el runtime de IA dirige las
operaciones con LangGraph y sin cola ni checkpoint durable.
