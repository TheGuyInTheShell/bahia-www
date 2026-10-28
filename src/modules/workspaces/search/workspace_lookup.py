"""Resolución del repositorio autorizado de un Workspace.

La búsqueda necesita la referencia lógica del repositorio después de
autorizar al usuario, nunca antes ni a partir de un dato del cliente.
"""


async def resolve_repo_ref(workspace_id: int):
    from core.lib.register.container import resolve

    from ..workspace.services import WorkspaceService

    service = resolve(WorkspaceService)
    workspace, error = await service.get_workspace(workspace_id)
    if error:
        return None, error
    if workspace is None:
        return None, error
    return workspace.repo_ref, None
