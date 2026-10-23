# Diseño: base de datos única en `local.db`

## Intención

Unificar identidad, Workspaces y Knowledge en una sola base de datos y un solo
registro declarativo. La aplicación local debe crear y consultar todas las
tablas desde `data/local.db`, evitando que un módulo vea una tabla ausente por
estar conectado a otro archivo.

## Objetivos

- Usar `VanillaBaseAsync` como metadata compartido por todos los modelos.
- Mantener `BasicBaseAsync` para entidades y `RelationBaseAsync` para tablas
  relacionales, ambos derivados del mismo registro.
- Eliminar `WorkspacesBaseAsync`, `WorkspacesBasicBaseAsync`,
  `KnowledgeBaseAsync` y `KnowledgeBasicBaseAsync`.
- Usar una factory/dependencia async compartida para los repositorios, apuntando
  a `TURSO_DB_PATH` (`data/local.db` localmente). El engine síncrono requerido
  por APScheduler puede permanecer, pero apunta al mismo archivo/base lógica.
- Generar una única migración inicial desde el metadata unificado.
- Copiar a la base recién creada los datos de Workspaces y Knowledge de sus
  archivos actuales y conservar esos archivos originales como respaldo.
- Eliminar el `local.db` existente y crear uno nuevo según la instrucción del
  usuario. La información de identidad contenida solo en ese archivo no forma
  parte de la transferencia acordada.

## Fuera de alcance

- Añadir o cambiar endpoints y contratos HTTP.
- Cambiar las distinciones de producto entre User, Actor, Workspace y Knowledge.
- Borrar `workspaces.db` o `knowledge.db`; se conservan como fuentes/respaldo
  hasta verificar la copia.
- Añadir una migración de datos automática de producción desde los tres
  almacenes PostgreSQL existentes.

## Restricciones y riesgos

- La petición autoriza eliminar el `local.db` actual. No se conservarán sus
  filas de identidad al recrear el archivo; el proceso normal de bootstrap
  deberá volver a crear la identidad inicial si corresponde.
- Reemplazar las cadenas existentes por una migración inicial nueva rompe la
  ruta de upgrade de instalaciones que ya registraron revisiones anteriores,
  especialmente PostgreSQL. La implementación queda dirigida al entorno local
  solicitado; bases desplegadas requieren un plan de transición separado.
- La copia de Workspaces/Knowledge debe preservar claves primarias y relaciones,
  validar tablas/filas y comprobar integridad referencial antes de considerar
  completado el cambio. Los archivos de origen no se borran.
- Los nombres de tabla de los tres dominios deben coexistir en el mismo
  `MetaData`; cualquier colisión debe resolverse antes de generar la migración.

## Enfoques considerados

1. **Un solo archivo con engines, dependencias y cadenas separadas.** Menor
   cambio superficial, pero conserva tres límites lógicos y varios historiales
   Alembic para un mismo archivo; no satisface el objetivo de una base realmente
   unificada.
2. **Un registro `VanillaBaseAsync`, una sesión async compartida y una cadena
   Alembic.** Requiere consolidar modelos, dependencias, configuración y
   migraciones, pero deja un solo esquema runtime y una sola fuente de verdad.
   Se conserva el engine síncrono del scheduler contra el mismo archivo.
   **Seleccionado** por el usuario.

## Diseño acordado

### Modelos y metadata

- Workspaces y Knowledge usarán `BasicBaseAsync` para entidades y
  `RelationBaseAsync` para tablas de relación.
- Ambas clases base conservarán `VanillaBaseAsync` como raíz declarativa; no se
  añadirán columnas de entidad a las relaciones que no las tengan hoy.
- Se retirarán las clases base registrales exclusivas de Workspaces y Knowledge.
- Se revisará el `BaseAsync` legado, que actualmente declara otro metadata,
  para evitar que siga pareciendo un segundo registro activo. `VanillaBaseAsync`
  es el nombre aprobado como raíz canónica.

### Runtime y configuración

- `engineAsync`/`SessionAsync` serán el único engine/factory async para los
  módulos. Se conserva `engineSync` para `SQLAlchemyJobStore`, apuntando a la
  misma base; no es un almacén adicional.
- Los repositorios de los tres dominios dependerán de `get_async_db`.
- Se retirarán los engines, factories, dependencias y parámetros de ruta
  exclusivos de Workspaces/Knowledge una vez actualizados todos sus callers.
- `TURSO_DB_PATH` seguirá controlando el archivo local. PostgreSQL seguirá
  usando una sola `DB_NAME`; no habrá nombres de base por dominio.

### Migraciones y transferencia local

- El entorno principal de Alembic apuntará a `VanillaBaseAsync.metadata` con
  todos los modelos registrados.
- Se generará una revisión inicial única desde cero; se retirarán las cadenas
  separadas de Workspaces y Knowledge y sus grupos Alembic.
- Se eliminará el `data/local.db` existente y se aplicará la migración inicial.
- Se copiarán las tablas/filas de `data/workspaces.db` y
  `data/knowledge.db` al nuevo archivo. Los archivos de origen permanecerán
  intactos hasta superar validaciones de conteos e integridad.

### Pruebas y documentación

- Reemplazar las pruebas que exigen aislamiento por pruebas que aseguren
  metadata compartido, una dependencia/engine async y que los engines sync y
  async apuntan a la misma base, con todas las tablas registradas.
- Verificar migración limpia, conteos de datos copiados, restricciones e
  integridad referencial.
- Actualizar documentación backend, `.env.example`, scripts de arranque y
  conocimiento OKF que actualmente describen tres almacenes.

## Criterios de aceptación

1. Los cuatro nombres de clases base específicos retirados ya no aparecen en el
   código ejecutable.
2. Tablas de los tres dominios se registran en `VanillaBaseAsync.metadata` sin
   colisiones.
3. Runtime sync/async y Alembic apuntan a un solo archivo/base de datos y una
   sola cadena de revisiones.
4. Una base local nueva puede migrarse desde cero y contiene todas las tablas.
5. Los datos de Workspaces y Knowledge de los almacenes fuente aparecen en la
   base nueva con referencias válidas; las fuentes originales siguen presentes.
6. Pruebas backend relevantes y checks de migración pasan.

## Decisiones que quedan al implementador

- El formato/ubicación de una utilidad local de copia de datos y cómo hacerla
  repetible sin duplicar filas.
- Si `BaseAsync` legado puede eliminarse o convertirse en alias compatible,
  según los callers reales encontrados durante la implementación.
- La reconciliación de revisiones antiguas en PostgreSQL no se implementará en
  este alcance; se documentará como transición aparte.
