"""
Lifespan wiring para la sincronización de permisos Shield.

Cancela la sync en vuelo durante el shutdown para que un reload de uvicorn
(o Ctrl+C) no deje la task de sync muriendo con una transacción abierta —
fuente de solapes con la sync del worker nuevo (la sync también se protege
con pg_advisory_xact_lock a nivel de BD).
"""

from core.lib.hooks.lifespan import on_app_shutdown


@on_app_shutdown
def cancel_shield_sync(app):
    """Cancela la task de sync de permisos si sigue en vuelo al apagar."""
    from src.modules.permissions.services import PermissionsService

    PermissionsService._shield_sync_pending = False
    task = PermissionsService._shield_sync_task
    if task is not None and not task.done():
        task.cancel()
        print("[Shield Sync] Background sync task cancelled on shutdown.")