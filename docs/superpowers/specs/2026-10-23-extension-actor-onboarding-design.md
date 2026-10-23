# Diseño: onboarding de Actors en la extensión

## Intención

La extensión debe exigir un Actor contextual antes de que una persona pueda
usar un Workspace y ofrecer un Actor global propio para su primera interacción
con Knowledge. Los Actors aportan contexto al modelo; la identidad autenticada
y la autorización siguen perteneciendo al User.

## Estado actual

- `extension-bahia/src/sidepanel/index.vue` permite unirse y, después, muestra
  un formulario cuando `actor_profile_required` está activo.
- La extensión llama primero a `POST /workspaces/{id}/join` y luego guarda el
  Actor con `PUT /workspaces/{id}/actor-profile`. Son operaciones separadas.
- `WorkspaceService.create_workspace` crea al Workspace y la membresía owner
  en la misma operación; el owner aún puede carecer de Actor.
- El backend guarda Actor contextual por `(workspace_id, user_id)`. No existe
  todavía un perfil global de Actor para Knowledge.
- La extensión no tiene actualmente una superficie de consulta de Knowledge.

## Objetivos

1. Solicitar el Actor contextual antes de confirmar el ingreso a un Workspace
   público o canjear una invitación privada.
2. Guardar el Actor y la nueva membresía de forma atómica; un error no debe
   dejar una membresía nueva sin su Actor.
3. Bloquear el uso de Workspaces para miembros existentes que todavía carezcan
   de Actor, permitiéndoles consultar el estado de onboarding y completar el
   perfil.
4. Al crear un Workspace, crear primero el Workspace y su membresía owner;
   exigir el Actor inmediatamente después y antes de permitir usarlo.
5. Crear un Actor global por User para Knowledge, separado de todos sus Actors
   contextuales, al primer acceso de ese User a Knowledge.
6. Persistir los perfiles en el backend para que sobrevivan a reinstalar la
   extensión y se compartan entre dispositivos.

## No objetivos

- No cambiar permisos, capacidades, roles ni identidad del User. Un Actor no
  autoriza acciones.
- No añadir todavía requisitos de entrada configurables al Workspace ni
  incorporarlos al formulario del Actor.
- No implementar búsqueda, chat o promoción de contenido de Knowledge como
  parte de este onboarding.
- No borrar ni reinterpretar silenciosamente los valores heredados de
  `actor_profiles.entry_requirements`.

## Conceptos y datos

### Actor de Workspace

- Sigue siendo un perfil de un User dentro de un Workspace.
- El formulario obligatorio contiene `title` y `knowledge_description`.
- Los requisitos para entrar no pertenecen al Actor y quedan fuera del
  formulario y del flujo de onboarding.
- El campo persistido heredado `entry_requirements` se conserva sin cambios
  para no perder datos existentes; los perfiles nuevos lo guardan vacío. La
  nueva UI no lo solicita ni lo trata como contexto del Actor. Su retirada o
  migración requiere una decisión de datos separada.

### Actor global de Knowledge

- Es un perfil global propiedad de un User, no un perfil compartido ni un
  Actor de Workspace reutilizado.
- Tiene `title` y `knowledge_description`; no tiene `workspace_id` ni
  `entry_requirements`.
- Se guarda en el backend en una entidad propia con unicidad por User. El
  backend deriva `user_id` de la sesión y no acepta que el cliente lo elija.
- Se solicita al primer acceso a una operación/superficie de Knowledge. No
  bloquea el acceso a Workspaces.

## Flujos

### Unirse a un Workspace público

1. La persona elige “Unirme”.
2. La extensión presenta el formulario del Actor contextual antes de enviar la
   solicitud de ingreso.
3. Al confirmar, el backend valida el Workspace y guarda membresía y Actor en
   una sola transacción.
4. Solo tras la confirmación la extensión selecciona el Workspace y permite
   usarlo.

Si la persona cancela, no se crea membresía. Si el servidor rechaza o falla, la
extensión conserva el formulario para reintentar sin crear una membresía
parcial.

### Canjear invitación privada

El canje también requiere el Actor y crea membresía + Actor atómicamente. Un
canje rechazado conserva la invitación según las reglas actuales; no se marca
como usada si no se completa la transacción de ingreso.

### Crear un Workspace

1. La persona crea el Workspace; queda registrada como owner.
2. La extensión abre inmediatamente el formulario contextual obligatorio.
3. Hasta guardar el Actor, no puede usar las funciones del Workspace. Puede
   consultar el estado de onboarding y guardar/reintentar el Actor.

### Miembros existentes sin Actor

Al seleccionar un Workspace sin perfil, la extensión presenta el formulario y
no muestra sus funciones normales. El backend aplica la misma restricción para
evitar saltarse el requisito fuera de la extensión. Solo quedan disponibles
las rutas imprescindibles para leer la membresía/onboarding y completar el
Actor propio.

### Primer acceso a Knowledge

La primera operación de Knowledge del User requiere que exista el Actor global.
La extensión solicita título y descripción, los guarda en backend y continúa
con la operación después de confirmarse el guardado. En accesos posteriores
reutiliza el perfil global y ofrece editarlo sin afectar los Actors de
Workspace.

Como hoy la extensión no tiene una superficie de Knowledge, la implementación
debe conectar el onboarding a la primera superficie/acción de Knowledge que
se incorpore; no debe inventar una función de búsqueda o chat en esta feature.

## Enfoques considerados

1. **Ingreso atómico con Actor — elegido.** La solicitud de ingreso lleva el
   formulario y el backend crea membresía + Actor juntos; los miembros
   existentes incompletos quedan bloqueados hasta terminar onboarding. Respeta
   “Actor antes de entrar” y evita estados parciales.
2. **Ingreso seguido de gate.** Reutiliza el flujo actual y deja crear la
   membresía antes de pedir el Actor. Es menos invasivo, pero contradice el
   requisito de pedir el Actor antes del ingreso.
3. **Borrador temporal de Actor.** Guarda un borrador local o global antes de
   tener membresía y lo asocia después. Evita cambiar la solicitud de join,
   pero introduce borradores huérfanos, sincronización y recuperación sin
   aportar valor frente a la transacción atómica.

Se eligió el enfoque 1. Para el owner se conserva la creación actual seguida
de onboarding inmediato, conforme a la decisión confirmada en conversación.

## Restricciones de seguridad y consistencia

- Cada ruta de creación de membresía (join público e invitación privada) debe
  exigir el payload contextual y persistirlo en la misma transacción.
- El gate del backend cubre todas las operaciones normales del Workspace;
  membership state y el guardado del Actor propio son excepciones necesarias
  para completar onboarding.
- El Actor global se resuelve solo desde la sesión autenticada y nunca confiere
  capacidades.
- Guardar o editar un Actor de Workspace no cambia el Actor global, y
  viceversa.
- El primer acceso simultáneo desde dos superficies debe converger a un único
  perfil global por User, sin duplicados.

## Criterios de aceptación

- Cancelar el formulario de join público no crea membresía.
- Un join válido persiste el Actor y la membresía juntos; un fallo no deja solo
  uno de los dos.
- No se puede invocar una función normal del Workspace si falta el Actor, ni
  desde la extensión ni mediante una llamada directa a la API.
- Un owner recién creado no puede usar el Workspace hasta completar su Actor.
- Un miembro legado sin Actor puede completar onboarding sin perder su
  membresía.
- Canjear una invitación privada solicita Actor antes de completar el ingreso.
- La primera operación de Knowledge solicita y guarda el Actor global; el
  perfil no se duplica entre Workspaces y no es necesario para operar un
  Workspace.
- El Actor sigue siendo contexto, no autorización; los permisos continúan
  dependiendo del User y de su membresía/capacidades.
- La extensión valida título y descripción no vacíos, muestra errores de
  guardado y conserva las entradas para reintento.

## Decisiones confirmadas y llamadas de diseño

- Confirmado por el usuario: Actor global propio por User para Knowledge.
- Confirmado por el usuario: se captura al primer acceso a Knowledge, no al
  iniciar sesión.
- Confirmado por el usuario: no añadir ahora requisitos de entrada al Actor
  ni al Workspace.
- Confirmado por el usuario: al crear un Workspace, crear primero y pedir el
  Actor al owner antes de permitir usarlo.
- Confirmado por el usuario: seleccionar el enfoque de ingreso atómico
  recomendado.
- Llamada de diseño: mantener intactos temporalmente los datos de la columna
  heredada `actor_profiles.entry_requirements`; los nuevos perfiles la dejan
  vacía y no se expone en el nuevo formulario.
