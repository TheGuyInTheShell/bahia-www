---
okf_version: "0.2"
---

# BAH IA — base de conocimiento

Bundle OKF del backend activo de `bah-ia/backend`. Describe el estado **verificado**
del código: los módulos que existen, los que no, los contratos HTTP reales, la UI
server-rendered, el runtime y los bloqueos de ejecución.

Este bundle **no** describe `finance-frontiers-app`. Ese repositorio es el
baseline de comparación (`c4d47a2`) y se usa solo como referencia de delta en
[Migración y delta](./migration.md).

## Lectura rápida

- [Arquitectura](./architecture.md) - capas, arranque, auto-registro y regla de dependencia.
- [Conceptos](./concepts.md) - vocabulario real del sistema y límites de lo implementado.
- [Módulos](./modules/) - catálogo de los 7 módulos de `src/modules/`.
- [Dominio](./domain/) - los dos services transversales que existen hoy.
- [API](./api/) - los 8 controllers y sus 39 rutas registradas.
- [Frontend](./frontend/) - 7 templates, 6 partials y los assets TypeScript.
- [Runtime y seguridad](./runtime/) - Shield, lifecycle, plugins y providers.
- [Persistencia](./data.md) - modelos, Turso, soft-delete y migraciones.
- [Addons](./addons.md) - el addon `automations` y el middleware de sesión.
- [Pruebas y validación](./testing.md) - organización de la suite y estado real de ejecución.

## Estado de ejecución

El bundle distingue tres situaciones, y cada catálogo las marca explícitamente:

| Situación | Significado |
|---|---|
| **Implementado** | El código existe y es importable. |
| **Ausente** | El concepto no existe en `bah-ia`; se documenta solo como delta contra el baseline. |
| **Bloqueado** | El código existe pero no es utilizable en runtime por un import roto. |

Ver [Validación](./validation.md) para la evidencia de arranque y de tests.

## Conocimiento heredado de la migración

- [Migración y delta](./migration.md) - qué se portó, qué se perdió contra `c4d47a2`.
- [Decisiones](./decisions.md) - criterios confirmados y correcciones aplicadas.
- [Validación](./validation.md) - evidencia ejecutada y bloqueos pendientes.

