## Reglas del proyecto

Este proyecto sigue las convenciones definidas en `AGENTS.md`. Consulta ese archivo para las reglas completas de:
- graphify (exploración del codebase)
- Estructura del proyecto (usuarios y permisos)
- Layering (Controller → Service → Repository)
- ServiceResult pattern
- Convención de módulos
- Shield (permisos)
- Testing
- Migraciones
- Frontend

La versión corta: nunca toques la BD fuera de un repository, nunca rompas el flujo Controller→Service→Repository, y usa graphify para explorar el codebase antes que grep/read.
