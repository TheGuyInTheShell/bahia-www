# Plan de implementación: onboarding de Actors en la extensión

> Plan basado en el diseño aprobado en [`../specs/2026-10-23-extension-actor-onboarding-design.md`](../specs/2026-10-23-extension-actor-onboarding-design.md). Ejecutar en orden; cada tarea deja tests pasando antes de avanzar.

## Alcance y límites

- Join público e invitación privada crean Actor contextual + membresía como una sola operación.
- Owners recién creados y miembros existentes sin Actor quedan bloqueados para operaciones normales del Workspace hasta completar su perfil.
- Los perfiles contextuales nuevos guardan `entry_requirements=""`; los valores existentes se conservan y no se envían desde la extensión.
- Knowledge obtiene un perfil global por User en su propia persistencia, con API de lectura/guardado y unicidad por User. No se inventa búsqueda/chat.
- La extensión aún no tiene una superficie de Knowledge. Este plan deja el contrato backend y el cliente preparados; conectar el prompt al primer punto de entrada de Knowledge queda expresamente fuera hasta que exista esa superficie.
- Los cambios de esquema siguen el flujo de modelos/migraciones vigente de la base afectada; no alterar datos heredados de `actor_profiles`.

## Contratos que se implementarán

- `ActorProfileWrite`: solo `title` y `knowledge_description`; al guardar en `ActorProfile` se asigna vacío al campo legado `entry_requirements` únicamente para perfiles nuevos.
- `POST /api/v1/workspaces/{workspace_id}/join`: recibe el payload contextual junto a la solicitud de join.
- `POST /api/v1/invitations/redeem`: recibe token y payload contextual; consumir invitación, crear membresía y crear Actor en una transacción indivisible.
- `GET /api/v1/workspaces/{workspace_id}/membership` continúa disponible aunque falte Actor; `PUT /api/v1/workspaces/{workspace_id}/actor-profile` permite completar el onboarding propio.
- Knowledge expone `GET`/`PUT /api/v1/knowledge/actor-profile`; el User se deriva de la sesión y no del payload. La unicidad por User evita perfiles globales duplicados.
- El bloqueo backend del Workspace se aplica a toda operación normal, no solo a navegación en la extensión. No cambia capacidades ni usa Actor como permiso.

## Tareas

### Tarea 1 — Fijar contratos y pruebas del perfil contextual

**Archivos**

- Modificar `backend/src/modules/workspaces/actor/schemas.py`.
- Modificar `backend/src/modules/workspaces/actor/services.py`.
- Modificar pruebas en `backend/src/tests/unitaries/workspaces/` para Actor.
- Actualizar los contratos OpenAPI/integration afectados bajo `backend/src/tests/integration/workspaces/`.

**Pasos**

1. Añadir/ajustar primero pruebas para que el payload de escritura acepte solo título y descripción, y rechace valores vacíos según las reglas actuales.
2. Probar que `upsert_actor_profile` no requiere ni recibe `entry_requirements` y que pasa `""` al repository al crear perfiles nuevos.
3. Probar que lectura de perfiles existentes aún expone su valor heredado sin modificarlo.
4. Ejecutar las pruebas específicas de Actor; luego el subconjunto de workspace.

**Criterio de salida**: tests prueban el nuevo contrato sin migración destructiva ni pérdida de valores heredados.

### Tarea 2 — Unir creación de Actor y membresía en join público

**Archivos**

- Modificar `backend/src/modules/workspaces/membership/services.py`.
- Modificar `backend/src/modules/workspaces/membership/repository.py` y/o `backend/src/modules/workspaces/actor/repository.py` para permitir la escritura coordinada con una misma `AsyncSession`.
- Modificar `backend/src/api/workspaces/controller.py` y tipos/schemas de solicitud necesarios.
- Modificar `backend/src/tests/unitaries/workspaces/test_membership.py` (o el archivo existente equivalente) y pruebas de API/contrato.

**Pasos**

1. Escribir pruebas: join válido entrega Actor; perfil inválido no crea membresía; fallo al guardar perfil revierte también la membresía; miembro ya existente no genera una segunda membresía.
2. Cambiar el schema de request de join para incluir únicamente `title` y `knowledge_description`.
3. Coordinar creación de membresía y Actor usando una transacción/sesión común; no hacer commit parcial en los repositorios.
4. Conservar las validaciones actuales de visibilidad pública, estado archivado y rol/capacidades iniciales.
5. Actualizar el contrato de endpoint y ejecutar pruebas unitarias/integration específicas.

**Criterio de salida**: no existe estado parcial en join; el endpoint sigue rechazando Workspace privado o archivado conforme al contrato actual.

### Tarea 3 — Hacer atómico el canje de invitaciones con Actor

**Archivos**

- Modificar `backend/src/modules/workspaces/invitation/schemas.py`.
- Modificar `backend/src/modules/workspaces/invitation/services.py` y los repositories de invitación/membresía/Actor que deban compartir la sesión.
- Modificar `backend/src/api/invitations/controller.py`.
- Actualizar `backend/src/tests/unitaries/workspaces/test_invitations.py` y contrato API.

**Pasos**

1. Escribir pruebas para payload Actor válido, inválido y error de persistencia después de reclamar invitación.
2. Verificar que el fallo revierte tanto `redeemed_at` como membresía y Actor; repetir/redimir una invitación válida una sola vez.
3. Añadir al request de canje los dos campos del Actor contextual.
4. Ejecutar claim, creación de membresía y creación de Actor en la misma transacción, preservando vencimiento, revocación, hash del token y reglas de un solo uso.
5. Ejecutar la suite focalizada de invitaciones y las pruebas de endpoint.

**Criterio de salida**: fallo de canje no consume la invitación y no crea membresía ni Actor huérfanos.

### Tarea 4 — Gate central backend para Workspaces sin Actor

**Archivos**

- Modificar `backend/src/modules/workspaces/authorization/services.py` y el error de dominio apropiado.
- Auditar y modificar los servicios de `backend/src/modules/workspaces/` que autoricen acciones por capacidades.
- Revisar `backend/src/api/workspaces/controller.py`, `backend/src/sockets/workspaces/socket.py` y handlers de operaciones/sesiones si son rutas de acceso al Workspace.
- Añadir pruebas en `backend/src/tests/unitaries/workspaces/test_authorization.py`, pruebas de servicios/socket y `backend/src/tests/integration/workspaces/`.

**Pasos**

1. Enumerar las rutas HTTP y eventos socket que permiten leer/editar/participar en un Workspace; separar explícitamente las excepciones de onboarding: estado de membresía, lectura necesaria y guardado del Actor propio.
2. Añadir pruebas que demuestren que una membresía sin Actor recibe una denegación de onboarding en las operaciones normales, incluso en llamada directa al backend.
3. Añadir pruebas que demuestren que estado de membresía y guardado del perfil propio siguen disponibles, y que un miembro con Actor conserva su comportamiento anterior.
4. Implementar el gate en el punto de autorización común cuando sea posible; donde existan caminos que no pasan por él, añadir validación explícita sin duplicar lógica de permisos.
5. Comprobar que la autorización continúa basada en User/capacidades y no en título, descripción o propiedad del Actor.

**Criterio de salida**: owner recién creado y miembro legado sin Actor no pueden usar ninguna operación normal; ambos pueden completar el perfil sin perder su membership/capabilities.

### Tarea 5 — Persistencia y API del Actor global de Knowledge

**Archivos**

- Crear submódulo de concepto en `backend/src/modules/knowledge/actor/` con `models.py`, `schemas.py`, `repository.py`, `services.py` y `__init__.py`, siguiendo los patrones del módulo `knowledge/area/`.
- Modificar el registro/ruta `backend/src/api/knowledge/controller.py` y wiring de servicios.
- Añadir/actualizar el modelo y migración de la base de Knowledge según la configuración vigente de esa base.
- Añadir pruebas unitarias e integration de Knowledge.
- Documentar el concepto/API en `backend/docs/okf/` si existe o inicializar el bundle conforme a la skill OKF; incluirlo como artefacto de documentación de la feature.

**Pasos**

1. Primero verificar qué engine, metadata y cadena de migraciones posee la base de Knowledge para no registrar el modelo en la base de Workspaces/identidad.
2. Escribir pruebas para obtener perfil inexistente, crear/editar el perfil del User autenticado, rechazar campos extra como `user_id` y preservar aislamiento entre dos usuarios.
3. Añadir entidad con `user_id` único y campos `title`, `knowledge_description`; no incluir `workspace_id` ni requisitos de entrada.
4. Implementar repository (único acceso a datos), service y `GET`/`PUT /api/v1/knowledge/actor-profile`; derivar User de JWT en controller.
5. Probar solicitudes concurrentes/repetidas para que la unicidad no produzca perfiles duplicados y que un error de conflicto se maneje de forma controlada.
6. Ejecutar pruebas Knowledge y comprobar migración/schema en la base de Knowledge.

**Criterio de salida**: cada User tiene como máximo un Actor global, independiente de Actors contextuales; solo su propia sesión puede leer/editarlo.

### Tarea 6 — Cliente y onboarding contextual de la extensión

**Archivos**

- Modificar `extension-bahia/src/lib/backend.ts` y `backend.test.ts`.
- Modificar `extension-bahia/src/sidepanel/index.vue`.
- Ajustar mensajes en `extension-bahia/src/entrypoints/sidepanel/main.ts`.
- Ajustar pruebas unitarias/componentes existentes de la extensión.

**Pasos**

1. Cambiar tipos `ActorProfileWrite` y llamadas HTTP para omitir `entry_requirements`; añadir el payload contextual a `joinWorkspace` y al canje privado si la extensión ya contiene ese flujo.
2. Cambiar la acción de unirse para abrir el formulario primero; confirmar envía join + Actor en una llamada y solo entonces refresca/selecciona el Workspace.
3. Cancelar no llama al backend ni crea membresía; errores mantienen el texto ingresado y permiten reintentar.
4. Al seleccionar owner o miembro existente con `actor_profile_required`, mostrar el mismo formulario obligatorio y ocultar/deshabilitar las funciones normales hasta guardar.
5. Quitar del formulario y del estado editable el control `actorEntryRequirements`; seguir mostrando/transportando solo los campos admitidos por el nuevo contrato.
6. Añadir pruebas de validación, cancelación, envío, retry y restauración del Workspace; ejecutar unit tests y `typecheck`.

**Criterio de salida**: los casos join, owner y miembro legado siguen el gate sin enviar requisitos de entrada ni perder el formulario ante errores.

### Tarea 7 — Verificación integrada y documentación final

**Archivos**

- Revisar `backend/docs/okf/` y el diseño aprobado; actualizar solo los conceptos afectados.
- No añadir funcionalidades de Knowledge UI/búsqueda/chat en esta tarea.

**Pasos**

1. Ejecutar las pruebas focalizadas backend, después las suites relevantes de Workspaces y Knowledge.
2. Ejecutar pruebas de extensión, `typecheck` y build.
3. Revisar OpenAPI para request actualizado de join/redeem y endpoints del Actor global.
4. Validar migraciones y estado de ambas bases implicadas; preservar `actor_profiles.entry_requirements` heredado.
5. Ejecutar `graphify update .` desde backend tras los cambios de implementación y validar el bundle OKF.
6. Confirmar que no hay regressions en mensajes dirigidos, permisos, roles, ni persistencia local de sesión.

**Criterio de salida**: suites relevantes pasan, contratos documentados reflejan la implementación y el Actor nunca actúa como permiso.

## Orden de ejecución sugerido

1. Tarea 1 (contrato del Actor contextual).
2. Tarea 2 (join público atómico).
3. Tarea 3 (invitación atómica).
4. Tarea 4 (gate de backend, incluyendo sockets y rutas directas).
5. Tarea 5 (Actor global en la base de Knowledge).
6. Tarea 6 (cliente/UI contextual).
7. Tarea 7 (verificación y documentación).

## Riesgos y límites conocidos

- El gate puede abarcar más servicios y sockets que los puntos listados; la auditoría de autorización debe completarse antes de declarar la tarea 4 terminada.
- La base de Knowledge es independiente; no asumir que una migración de Workspace crea la tabla global.
- El diseño no especifica todavía una pantalla/acción de Knowledge dentro de la extensión. Por ello este plan implementa el perfil global y su contrato backend, pero no inventa un trigger UI para una superficie inexistente. Antes de añadir dicha superficie, definir dónde aparece el primer acceso y cómo continúa la acción original después de guardar.
- `backend/docs/okf/` puede no existir todavía; comprobar el árbol antes de crear o inicializar un bundle para evitar duplicar conocimiento existente.
