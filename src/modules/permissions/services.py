import asyncio
from fastapi import Depends
from typing import List, Callable, Any, Dict, Optional
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
import hashlib
import json
import functools
import traceback
from collections.abc import Sequence
from typing import Protocol

from core.lib.register.service import Service
from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from .models import Permission
from .schemas import (
    CreatePermission,
    BulkPermission,
    PermissionResult,
    BulkPermissionResult,
    PermissionPaginated,
)
from ..roles.models import Role
from ..role_permissions.models import RolePermission
from .meta.models import MetaPermissions
from ..options.repository import OptionsRepository
from core.config.settings import settings


def with_permission_hash_guard(func: Callable):
    """
    Decorator that checks if the permission routes have changed before executing
     the initialization logic.
    Assumes the decorated function is a method of PermissionsService.
    """

    @functools.wraps(func)
    async def wrapper(
        self,
        routes: List[BaseRoute],
        sessionAsync: async_sessionmaker[AsyncSession],
        type: str,
        *args,
        **kwargs,
    ):
        db: AsyncSession = sessionAsync()
        try:
            api_routes = self._collect_api_routes(routes)
            if not api_routes:
                return await func(self, routes, sessionAsync, type, *args, **kwargs)

            # Generate current hash
            current_hash = self._generate_permissions_hash(api_routes, type)
            context_name = "system_init"
            option_name = f"permissions_hash_{type}"

            # Check for existing hash in database
            option_record = await self.OptionsRepository.get_by_context_and_name(
                context_name,
                option_name,
                db=db,
            )

            if option_record and option_record.value == current_hash:
                print(
                    f"[Permissions] No changes detected for '{type}' permissions (Hash: {current_hash[:8]}...). Skipping sync."
                )
                return

            # If hash is different or missing, proceed with the original function
            print(
                f"[Permissions] Changes detected or initial run for '{type}'. Syncing permissions..."
            )
            result = await func(self, routes, sessionAsync, type, *args, **kwargs)

            # Update or create the hash record after successful execution
            if option_record:
                await self.OptionsRepository.update_option(
                    option_record.id,
                    option_name,
                    context_name,
                    current_hash,
                    db=db,
                )
            else:
                await self.OptionsRepository.create(
                    option_name,
                    context_name,
                    current_hash,
                    db=db,
                )

            await db.commit()
            print(f"[Permissions] Updated hash for '{type}' permissions.")
            return result

        except Exception as e:
            print(f"[Permissions] Error in hash guard for '{type}': {e}")
            # Fallback: execute original function if something goes wrong with hashing
            return await func(self, routes, sessionAsync, type, *args, **kwargs)
        finally:
            await db.close()

    return wrapper


def _log_shield_sync_done(task: "asyncio.Task") -> None:
    """Loguea excepciones inesperadas de la task de sync (si las hubiera)."""
    if not task.cancelled() and task.exception() is not None:
        print(f"[Shield Sync] Background sync task failed: {task.exception()!r}")


# Clave fija del advisory lock que serializa la sync de Shield entre PROCESOS
# (p.ej. reload de uvicorn: el worker nuevo no debe chocar con la sync en
# vuelo del worker viejo; varias instancias del app). Es transaccional:
# pg_advisory_xact_lock se libera sola al terminar la transacción
# (commit/rollback/close) — inmune a sesiones huérfanas.
SHIELD_SYNC_LOCK_KEY = 724100001
SHIELD_ADMIN_BOOTSTRAP_OPTION = "permissions_admin_bootstrap"
SHIELD_ADMIN_BOOTSTRAP_VERSION = 1
_SHIELD_LOCAL_SYNC_LOCK = asyncio.Lock()


def _insert_statement(model):
    insert_for_driver = (
        sqlite_insert
        if settings.DB_DRIVER.strip().casefold() == "turso"
        else postgresql_insert
    )
    return insert_for_driver(model)


@Repositories(OptionsRepository)
class _RoleAccessSummary(Protocol):
    id: int
    name: str


class PermissionsService(Service):
    OptionsRepository: OptionsRepository
    # ── Coalescing de Shield sync ────────────────────────────────────────────
    # Múltiples disparadores concurrentes del callback de sync (p.ej. varios
    # Shield.scan + la sync directa del arranque) deben producir UNA sola
    # escritura a BD: los disparos extra se marcan como pendientes y el
    # runner en curso los re-ejecuta al terminar con el registry más reciente.
    # Sin esto, N tasks paralelas compiten por los mismos row-locks de
    # `permissions` y asyncpg lanza TimeoutError.
    _shield_sync_task: Optional[asyncio.Task] = None
    _shield_sync_pending: bool = False
    _shield_sync_registry: Optional[Dict[str, Any]] = None

    @staticmethod
    def _full_access_role_ids(
        roles: Sequence[_RoleAccessSummary],
        admin_bootstrapped_role_id: int | None,
        owner_role_id: int | None = None,
        admin_bootstrap_version: int | None = SHIELD_ADMIN_BOOTSTRAP_VERSION,
    ) -> set[int]:
        return {
            role.id
            for role in roles
            if (role.name or "").casefold() == "owner"
            or role.id == owner_role_id
            or (
                (role.name or "").casefold() == "admin"
                and (
                    role.id != admin_bootstrapped_role_id
                    or admin_bootstrap_version != SHIELD_ADMIN_BOOTSTRAP_VERSION
                )
            )
        }

    @staticmethod
    def _parse_admin_bootstrap_value(value: str | None) -> tuple[int | None, int | None]:
        if not value:
            return None, None
        try:
            state = json.loads(value)
        except (TypeError, ValueError):
            return None, None
        if not isinstance(state, dict):
            return None, None
        version = state.get("version")
        role_id = state.get("role_id")
        if isinstance(version, int) and isinstance(role_id, int):
            return version, role_id
        return None, None

    async def create_permission(
        self, db: AsyncSession, create_permission: CreatePermission
    ) -> Permission:
        """
        Crea un solo permiso en la base de datos.
        """
        permission = Permission(
            name=create_permission.name,
            action=create_permission.action,
            description=create_permission.description,
            type=create_permission.type,
        )
        await permission.save(db)
        return permission

    async def create_bulk_permissions_with_roles(
        self, db: AsyncSession, permissions_data: List[BulkPermission]
    ) -> tuple[List[BulkPermissionResult], int, int]:
        """
        Crea múltiples permisos y los asigna a sus roles correspondientes.
        Handles existing permissions gracefully by updating them and ensuring role links.
        """
        results: List[BulkPermissionResult] = []
        success_count = 0
        error_count = 0

        for perm_data in permissions_data:
            try:
                # 1. Ensure permission exists (get or create)
                query = await db.execute(
                    select(Permission).where(Permission.name == perm_data.name)
                )
                permission = query.scalar_one_or_none()

                if not permission:
                    # Create new
                    permission = Permission(
                        name=perm_data.name,
                        action=perm_data.action,
                        description=perm_data.description,
                        type=perm_data.type,
                    )
                    db.add(permission)
                    try:
                        await db.commit()
                        await db.refresh(permission)
                    except IntegrityError:
                        await db.rollback()
                        # Someone else created it or it was concurrent
                        query = await db.execute(
                            select(Permission).where(Permission.name == perm_data.name)
                        )
                        permission = query.scalar_one_or_none()
                else:
                    # Update existing (optionally update action/description)
                    permission.action = perm_data.action
                    permission.description = perm_data.description
                    permission.type = perm_data.type
                    await db.commit()
                    await db.refresh(permission)

                if not permission:
                    raise Exception(f"Permission {perm_data.name} not found")

                permission_id = permission.id
                role_id = perm_data.role_id

                # 2. Link to target role via Pivot Table (RolePermission)
                rp_query = await db.execute(
                    select(RolePermission).where(
                        RolePermission.role_id == role_id,
                        RolePermission.permission_id == permission_id,
                    )
                )
                if not rp_query.scalar_one_or_none():
                    try:
                        db.add(
                            RolePermission(role_id=role_id, permission_id=permission_id)
                        )
                        await db.commit()
                    except IntegrityError:
                        await db.rollback()
                        # Already linked, ignore

                # 3. Update MetaPermissions (EAV)
                current_meta = await self._sync_permission_metadata(
                    db, permission_id, perm_data.meta
                )
                await db.commit()

                # Success
                results.append(
                    BulkPermissionResult(
                        permission=PermissionResult(
                            id=permission.id,
                            uid=permission.uid,
                            type=permission.type,
                            name=permission.name,
                            action=permission.action,
                            description=permission.description,
                            meta=current_meta,
                        ),
                        role_id=role_id,
                        success=True,
                        error=None,
                    )
                )
                success_count += 1

            except Exception as e:
                print(f"[Bulk Seeding] Error processing {perm_data.name}: {e}")
                await db.rollback()
                results.append(
                    BulkPermissionResult(
                        permission=PermissionResult(
                            id=0,
                            uid="",
                            type=perm_data.type,
                            name=perm_data.name,
                            action=perm_data.action,
                            description=perm_data.description,
                            meta=perm_data.meta,
                        ),
                        role_id=perm_data.role_id,
                        success=False,
                        error=str(e),
                    )
                )
                error_count += 1

        return results, success_count, error_count

    async def _sync_permission_metadata(
        self, db: AsyncSession, permission_id: int, meta: dict | list | None
    ) -> Dict[str, Any]:
        """
        Sincroniza la metadata de un permiso (EAV).
        Actualiza valores existentes o crea nuevos según sea necesario.
        """
        if not meta:
            return {}

        # Normalizar meta a un diccionario para procesamiento uniforme
        meta_dict = {}
        if isinstance(meta, dict):
            meta_dict = meta
        elif isinstance(meta, list):
            # Algunos formatos pueden venir como lista de tuplas/listas [key, value]
            for item in meta:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    meta_dict[item[0]] = item[1]
                elif isinstance(item, dict) and "key" in item and "value" in item:
                    meta_dict[item["key"]] = item["value"]

        if not meta_dict:
            return {}

        # 1. Obtener metadata existente para este permiso
        meta_query = await db.execute(
            select(MetaPermissions).where(
                MetaPermissions.ref_permission == permission_id
            )
        )
        existing_metas = {m.key: m for m in meta_query.scalars().all()}

        processed_meta = {}
        # 2. Sincronizar claves
        for key, value in meta_dict.items():
            if key is None:
                continue

            # Serializar valor a string (consistente con el modelo EAV)
            str_value = json.dumps(value) if not isinstance(value, str) else value

            if key in existing_metas:
                if existing_metas[key].value != str_value:
                    existing_metas[key].value = str_value
            else:
                new_meta = MetaPermissions(
                    key=key, value=str_value, ref_permission=permission_id
                )
                db.add(new_meta)

            processed_meta[key] = value

        return processed_meta

    def _collect_api_routes(self, routes: List[BaseRoute]) -> List[APIRoute]:
        """Recursively collect all APIRoute instances including from nested routers."""
        from starlette.routing import Mount

        collected = []
        for route in routes:
            if isinstance(route, APIRoute):
                collected.append(route)
            elif isinstance(route, Mount) and hasattr(route, "routes"):
                collected.extend(self._collect_api_routes(route.routes))
        return collected

    def _generate_permissions_hash(self, routes: List[APIRoute], type_name: str) -> str:
        """Generates a unique SHA256 hash based on the route attributes and permission type."""
        route_data = []
        sorted_routes = sorted(routes, key=lambda r: r.name)

        for route in sorted_routes:
            route_data.append(
                {
                    "name": route.name,
                    "path": route.path,
                    "methods": sorted(list(route.methods or [])),
                }
            )

        hash_payload = {"type": type_name, "routes": route_data}

        hash_string = json.dumps(hash_payload, sort_keys=True)
        return hashlib.sha256(hash_string.encode()).hexdigest()

    async def create_permissions_api(
        self,
        routes: List[BaseRoute],
        sessionAsync: async_sessionmaker[AsyncSession],
        type: str,
    ):
        db: AsyncSession = sessionAsync()
        try:
            api_routes = self._collect_api_routes(routes)
            print(f"[Permissions] Found {len(api_routes)} API routes of type '{type}'")

            if not api_routes:
                print(
                    f"[Permissions] No APIRoute instances found for type '{type}', skipping."
                )
                return

            # 1. Collect unique routes and their details
            route_map = {}
            for route in api_routes:
                if route.name not in route_map:
                    route_map[route.name] = route

            route_names = list(route_map.keys())

            # 2. Bulk upsert permissions for these routes
            if route_map:
                insert_values = []
                for name, route in route_map.items():
                    methods: set[str] = route.methods or set()
                    insert_values.append({
                        "name": name,
                        "action": next(iter(methods)) if methods else "UNKNOWN",
                        "description": route.path,
                        "type": type,
                    })

                stmt = _insert_statement(Permission).values(insert_values)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["name", "type"],
                    set_={
                        "action": stmt.excluded.action,
                        "description": stmt.excluded.description,
                        "type": stmt.excluded.type,
                        "is_deleted": False,
                        "deleted_at": None,
                    }
                ).returning(Permission)

                upsert_result = await db.execute(stmt)
                existing_perms = {p.name: p for p in upsert_result.scalars().all()}
            else:
                existing_perms = {}

            # 4. Bulk handle owner role synchronization
            owner_query = await db.execute(select(Role).where(Role.name == "owner"))
            owner_role = owner_query.scalar_one_or_none()

            if owner_role:
                # All permission IDs involved in this sync (existing or new)
                all_permission_ids = [p.id for p in existing_perms.values()]

                # Bulk fetch existing RolePermission links for the owner role
                existing_links_query = await db.execute(
                    select(RolePermission.permission_id).where(
                        RolePermission.role_id == owner_role.id,
                        RolePermission.permission_id.in_(all_permission_ids),
                    )
                )
                existing_link_ids = set(existing_links_query.scalars().all())

                # Identify links that need to be created
                new_links = []
                for p_id in all_permission_ids:
                    if p_id not in existing_link_ids:
                        new_links.append(
                            RolePermission(role_id=owner_role.id, permission_id=p_id)
                        )

                if new_links:
                    print(
                        f"[Permissions] Linking {len(new_links)} new permissions to owner role..."
                    )
                    db.add_all(new_links)

            # 5. Commit all changes once
            await db.commit()
            print(f"[Permissions] Bulk sync completed successfully for '{type}'.")

        except Exception as e:
            print(f"[Permissions] Critical error in create_permissions_api: {e}")
            traceback.print_exc()
            await db.rollback()
        finally:
            await db.close()

    def get_shield_sync_callback(
        self, sessionAsync: async_sessionmaker[AsyncSession]
    ) -> Callable[[Dict[str, Any]], Any]:
        """
        Retorna la función callback que se debe proveer a Shield.scan.
        Esta función lanzará la sincronización en un job paralelo (background task).

        Coalescing: si ya hay una sync en curso, solo marca la sincronización
        como pendiente — el runner vigente la re-ejecuta al terminar con el
        registry más reciente. N disparos concurrentes ⇒ 1 task ⇒ 1 transacción.
        """
        def callback(registry_dict: Dict[str, Any]):
            PermissionsService._shield_sync_registry = registry_dict
            PermissionsService._shield_sync_pending = True
            current = PermissionsService._shield_sync_task
            if current is not None and not current.done():
                return

            async def _runner() -> None:
                while PermissionsService._shield_sync_pending:
                    PermissionsService._shield_sync_pending = False
                    registry = PermissionsService._shield_sync_registry
                    await self._process_shield_permissions(registry, sessionAsync)

            task = asyncio.create_task(_runner())
            # Strong reference: evita que el GC cancele la task a mitad de sync
            # (mismo patrón que src/domain/services/binance/loop.py).
            PermissionsService._shield_sync_task = task
            task.add_done_callback(_log_shield_sync_done)

        return callback

    async def _process_shield_permissions(
        self,
        registry_dict: Dict[str, Any],
        sessionAsync: async_sessionmaker[AsyncSession],
        reset_first: bool = False,
    ):
        """
        Procesa el diccionario de Shield en background, compara el hash y persiste
        los permisos nuevos en la base de datos vinculándolos al rol owner.

        Si reset_first=True, borra todos los permisos existentes antes de sincronizar
        (todo en la misma transacción, evitando condiciones de carrera).

        PostgreSQL suma advisory lock transaccional entre procesos; el perfil
        Turso serializa la inicialización con un asyncio.Lock local.
        """
        db: AsyncSession = sessionAsync()
        local_lock_acquired = False
        try:
            if settings.DB_DRIVER.strip().casefold() == "postgres":
                # PostgreSQL coordinates sync across app processes.
                lock_acquired = (
                    await db.execute(
                        select(func.pg_try_advisory_xact_lock(SHIELD_SYNC_LOCK_KEY))
                    )
                ).scalar_one()
                if not lock_acquired:
                    print(
                        "[Shield Sync] Another process is already syncing permissions. Skipping."
                    )
                    return
            else:
                # The local Turso profile runs one app worker; serialize startup
                # permission sync within that process.
                await _SHIELD_LOCAL_SYNC_LOCK.acquire()
                local_lock_acquired = True

            context_name = "system_init"
            option_name = "permissions_hash_shield"

            # ── Reset: wipe existing permissions if requested ──────────────
            if reset_first:
                await db.execute(delete(MetaPermissions))
                print("[Shield Sync]  meta_permissions cleared (reset).")
                await db.execute(delete(RolePermission))
                print("[Shield Sync]  role_permissions cleared (reset).")
                await db.execute(delete(Permission))
                print("[Shield Sync]  permissions cleared (reset).")
                await self.OptionsRepository.delete_by_context_and_name(
                    context_name,
                    option_name,
                    db=db,
                )
                await self.OptionsRepository.delete_by_context_and_name(
                    context_name,
                    SHIELD_ADMIN_BOOTSTRAP_OPTION,
                    db=db,
                )
                print("[Shield Sync]  Shield bootstrap options cleared (reset).")
                # ── Flush so the upserts below don't collide with deleted rows ──
                await db.flush()

            # 1. Generar hash del registro
            hash_string = json.dumps(registry_dict, sort_keys=True)
            current_hash = hashlib.sha256(hash_string.encode()).hexdigest()

            # 2. Check for existing hash in database
            # Si es el primer run, la tabla "options" podría no existir todavía. Implementamos un retry.
            import asyncio

            option_record = None
            max_retries = 5
            for attempt in range(max_retries):
                try:
                    option_record = await self.OptionsRepository.get_by_context_and_name(
                        context_name,
                        option_name,
                        db=db,
                    )
                    break  # Éxito, salimos del retry loop
                except (ProgrammingError, OperationalError) as e:
                    await db.rollback()
                    # El rollback cerró la transacción y con ella el advisory
                    # lock — lo volvemos a tomar para seguir serializados.
                    if settings.DB_DRIVER.strip().casefold() == "postgres":
                        await db.execute(
                            select(func.pg_try_advisory_xact_lock(SHIELD_SYNC_LOCK_KEY))
                        )
                    error_text = str(e).casefold()
                    missing_table = any(
                        token in error_text
                        for token in ("does not exist", "no such table", "undefinedtableerror")
                    )
                    if missing_table:
                        if attempt < max_retries - 1:
                            print(
                                f"[Shield Sync] Tabla 'options' no encontrada (intento {attempt + 1}/{max_retries}). Esperando a que las migraciones terminen..."
                            )
                            await asyncio.sleep(3)
                        else:
                            print(
                                "[Shield Sync] Las tablas de la base de datos no existen después de varios reintentos. Omitiendo sincronización."
                            )
                            return
                    else:
                        raise e

            permissions_changed = not option_record or option_record.value != current_hash
            if permissions_changed:
                print(
                    f"[Shield Sync] Changes detected. Syncing Shield permissions to DB..."
                )

                # 3. Extraer todos los permisos del árbol aplanando
                all_permissions = []

                def extract_permissions(nodes_list):
                    for node in nodes_list:
                        all_permissions.extend(node.get("permissions", []))
                        if "childs" in node:
                            extract_permissions(node["childs"])

                extract_permissions(registry_dict.get("permissions", []))

                if not all_permissions:
                    print("[Shield Sync] No permissions found in scan.")
                    return

                route_map = {}
                for p in all_permissions:
                    # Clave compuesta (name, type) para que permisos con el mismo
                    # nombre pero distinto tipo (ej. "ui" del menú vs "template"
                    # del controlador) coexistan sin colisionar.
                    route_map[(p["name"], p.get("type", "UNKNOWN"))] = p

                # 4. Bulk upsert permissions
                if route_map:
                    insert_values = []
                    for (perm_name, perm_type), p_data in route_map.items():
                        insert_values.append({
                            "name": perm_name,
                            "action": p_data.get("action", "UNKNOWN"),
                            "description": p_data.get("description", "Shield Protected Path"),
                            "type": perm_type,
                            "context": p_data.get("context", "UNKNOWN"),
                        })

                    stmt = _insert_statement(Permission).values(insert_values)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["name", "type"],
                        set_={
                            "action": stmt.excluded.action,
                            "description": stmt.excluded.description,
                            "type": stmt.excluded.type,
                            "context": stmt.excluded.context,
                            "is_deleted": False,
                            "deleted_at": None,
                        }
                    ).returning(Permission)

                    upsert_result = await db.execute(stmt)
                    existing_perms = {
                        (p.name, p.type): p for p in upsert_result.scalars().all()
                    }
                else:
                    existing_perms = {}

                # 6. Sincronizar Metadata (EAV)
                for p_key, p_data in route_map.items():
                    perm = existing_perms.get(p_key)
                    if perm and p_data.get("meta"):
                        await self._sync_permission_metadata(db, perm.id, p_data["meta"])
            else:
                print(
                    f"[Shield Sync] No changes detected (Hash: {current_hash[:8]}...). "
                    "Reconciling owner permissions only."
                )
                permissions_query = await db.execute(
                    select(Permission).where(Permission.is_deleted.is_(False))
                )
                existing_perms = {
                    (permission.name, permission.type): permission
                    for permission in permissions_query.scalars().all()
                }

            # 7. Sincronizar sólo owner y el admin que aún no fue bootstrappeado.
            all_permission_ids = [p.id for p in existing_perms.values()]

            # Asegurar que el rol 'owner' exista con nivel 1 (máximo)
            owner_role = await db.execute(
                select(Role).where(
                    (func.lower(Role.name) == "owner") | (Role.level == 1)
                )
            )
            owner_role = owner_role.scalar_one_or_none()
            if not owner_role:
                print(f"[Shield Sync] Creating 'owner' role...")
                owner_role = Role(
                    name="owner",
                    description="Owner with full access",
                    level=1,
                    disabled=False,
                )
                db.add(owner_role)
                await db.flush()

            admin_bootstrap_option = await self.OptionsRepository.get_by_context_and_name(
                context_name,
                SHIELD_ADMIN_BOOTSTRAP_OPTION,
                db=db,
            )
            (
                admin_bootstrap_version,
                admin_bootstrapped_role_id,
            ) = self._parse_admin_bootstrap_value(
                admin_bootstrap_option.value if admin_bootstrap_option else None
            )

            # Incluir owner/admin aunque estén deshabilitados para preservar la
            # invariante de sus permisos reservados.
            roles_query = await db.execute(
                select(Role).where(
                    (Role.disabled.is_(False))
                    | func.lower(Role.name).in_(["owner", "admin"])
                )
            )
            all_roles = roles_query.scalars().all()
            full_access_role_ids = self._full_access_role_ids(
                all_roles,
                admin_bootstrapped_role_id=admin_bootstrapped_role_id,
                owner_role_id=owner_role.id,
                admin_bootstrap_version=admin_bootstrap_version,
            )

            for role in all_roles:
                if role.id not in full_access_role_ids:
                    continue

                existing_links_query = await db.execute(
                    select(RolePermission.permission_id).where(
                        RolePermission.role_id == role.id,
                        RolePermission.permission_id.in_(all_permission_ids),
                    )
                )
                existing_link_ids = set(existing_links_query.scalars().all())

                new_links = []
                for p_id in all_permission_ids:
                    if p_id not in existing_link_ids:
                        new_links.append(
                            RolePermission(role_id=role.id, permission_id=p_id)
                        )

                if new_links:
                    print(
                        f"[Shield Sync] Linking {len(new_links)} new permissions to role '{role.name}'..."
                    )
                    db.add_all(new_links)

            admin_role = next(
                (
                    role
                    for role in all_roles
                    if (role.name or "").casefold() == "admin"
                ),
                None,
            )
            if admin_role:
                bootstrap_state = json.dumps(
                    {
                        "role_id": admin_role.id,
                        "version": SHIELD_ADMIN_BOOTSTRAP_VERSION,
                    },
                    sort_keys=True,
                )
                if admin_bootstrap_option:
                    await self.OptionsRepository.update_option(
                        admin_bootstrap_option.id,
                        SHIELD_ADMIN_BOOTSTRAP_OPTION,
                        context_name,
                        bootstrap_state,
                        db=db,
                    )
                else:
                    await self.OptionsRepository.create(
                        SHIELD_ADMIN_BOOTSTRAP_OPTION,
                        context_name,
                        bootstrap_state,
                        db=db,
                    )

            # 8. Actualizar o crear registro de Hash
            if option_record:
                await self.OptionsRepository.update_option(
                    option_record.id,
                    option_name,
                    context_name,
                    current_hash,
                    db=db,
                )
            else:
                await self.OptionsRepository.create(
                    option_name,
                    context_name,
                    current_hash,
                    db=db,
                )

            # 9. Guardar transacción
            await db.commit()
            print(f"[Shield Sync] Shield sync completed successfully.")

        except Exception as e:
            print(f"[Shield Sync] Critical error in _process_shield_permissions: {e}")
            traceback.print_exc()
            await db.rollback()
        finally:
            try:
                await db.close()
            finally:
                if local_lock_acquired:
                    _SHIELD_LOCAL_SYNC_LOCK.release()

    @injectable
    async def get_permission(
        self,
        name: str,
        context: str,
        action: str,
        type_str: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> PermissionResult | None:
        """Retorna el schema (nunca el ORM): la sesión cierra al salir del método."""
        query = await db.execute(
            select(Permission).where(
                Permission.name == name,
                Permission.context == context,
                Permission.action == action,
                Permission.type == type_str,
                Permission.is_deleted.is_(False),
            )
        )
        permission = query.scalar_one_or_none()
        if not permission:
            return None
        return PermissionResult(
            id=permission.id,
            uid=permission.uid,
            type=permission.type,
            name=permission.name,
            action=permission.action,
            description=permission.description or "",
            context=permission.context or "",
            meta=None,
        )

    @injectable
    async def check_role_has_permission(
        self, role_id: int, permission_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> bool:
        query = await db.execute(
            select(RolePermission).where(
                RolePermission.role_id == role_id,
                RolePermission.permission_id == permission_id,
            )
        )
        return query.scalar_one_or_none() is not None

    async def reset_and_resync_shield_permissions(
        self,
        sessionAsync: async_sessionmaker[AsyncSession],
    ) -> None:
        """
        Deletes all permissions from the database, re-scans the source code
        for Shield-decorated endpoints, and re-registers everything fresh.

        All DB operations happen in a single session so there are no
        cross-transaction race conditions.

        Safe to run while the app is stopped. On next startup the normal
        on_app_init hook will also run (and see the hash matches, so it skips
        the sync — no double-registration).
        """
        from core.security.shield.registry import permission_registry
        from core.security.shield.shield import Shield

        # 1. Clear the in-memory registry so Shield.scan starts clean
        permission_registry.clear()
        print("[Shield Reset] In-memory registry cleared.")

        # 2. Re-scan source code — populates the registry with fresh nodes
        Shield.scan(path="src/api", callback=lambda d: None, context="API")
        Shield.scan(path="src/app", callback=lambda d: None, context="WEB")
        print("[Shield Reset] Source code re-scanned. Re-registering permissions...")

        # 3. Wipe existing permissions in the SAME session as the sync,
        #    then sync the fresh registry — all in one transaction.
        registry_dict = permission_registry.to_dict()
        await self._process_shield_permissions(registry_dict, sessionAsync, reset_first=True)
        print("[Shield Reset] Complete. All permissions re-registered from source code.")

    @injectable
    async def get_all_paginated(
        self,
        db: AsyncSession = Depends(get_async_db),
        page: int = 1,
        page_size: int = 100,
        search: str = "",
        type_filter: str | None = None,
    ) -> PermissionPaginated:
        """
        Retorna todos los permisos disponibles con filtros opcionales.
        """
        from .schemas import PermissionPaginated, PermissionResult
        query = select(Permission).where(Permission.is_deleted.is_(False))

        if search:
            query = query.where(
                (Permission.name.ilike(f"%{search}%")) |
                (Permission.description.ilike(f"%{search}%")) |
                (Permission.context.ilike(f"%{search}%"))
            )

        if type_filter:
            query = query.where(Permission.type == type_filter)

        # Count
        count_q = select(func.count()).select_from(query.subquery())
        total_result = await db.execute(count_q)
        total = total_result.scalar_one()

        # Paginate
        offset = (page - 1) * page_size
        query = query.order_by(Permission.type, Permission.name).offset(offset).limit(page_size)
        result = await db.execute(query)
        permissions = result.scalars().all()

        total_pages = max(1, (total + page_size - 1) // page_size)
        data = [
            PermissionResult(
                id=p.id,
                uid=p.uid,
                type=p.type,
                name=p.name,
                action=p.action,
                description=p.description,
                context=p.context,
                meta=None,
            )
            for p in permissions
        ]

        return PermissionPaginated(
            data=data,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
        )
