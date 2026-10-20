# Update Log

## 2026-10-05

- **Update**: Documentada la implementación híbrida real de Inventory Elements:
  carga de imágenes, altas inline tipadas, árbol recursivo accesible, proyección
  de lista agrupada y verificación de atomicidad/rendimiento.
- **Validation**: Suite targeted, Playwright de componentes y lista, build y
  actualización del grafo registrados en `specs/022-inventory-elements-bom-costs/checklists/implementation.md`.
- **Scope**: Se mantienen las tablas y módulos existentes; no se creó un módulo
  de persistencia `inventory_elements` ni una migración paralela.

## 2026-10-04

- **Creation**: Documentados los contratos de elementos de inventario y el módulo
  `measurements` en el bundle OKF.
- **Correction**: Retirada la propuesta de módulo/tablas `inventory_elements`;
  el dominio reutiliza Value, jerarquías, decoradores y metadata existentes.

## 2026-10-04

- **Creation**: Añadido el bundle OKF completo basado en `src/`, con catálogo de
  módulos, dominio, API, frontend, runtime, persistencia, addons y pruebas.
- **Enrichment**: Actualizada la arquitectura para reflejar los 22 módulos reales
  y el auto-registro de `main.py`.
- **Validation**: Ejecutada validación OKF v0.1 con `okflint` después de generar
  los nuevos conceptos.

## 2026-10-01

- **Creation**: Publicado el bundle OKF de la migración de arquitectura.
- **Validation**: Suite completa en verde con 608 pruebas exitosas y 1 omitida.
- **Scope**: Confirmado que `banks`, `media`, `session`, plugins y `automations` permanecen en el destino.
- **Exclusion**: Retirado el Binance standalone; permanece únicamente la referencia P2P perteneciente al módulo bancario.
