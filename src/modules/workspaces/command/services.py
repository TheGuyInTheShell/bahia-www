"""Service: log de comandos.

Registra los comandos que entran al sistema. Una entrada dice **qué** se
pidió y **cómo** terminó, con el usuario, el workspace y la sesión
implicados.

El log no guarda el cuerpo del mensaje ni el razonamiento del modelo: el
cuerpo no se persiste aquí y los motivos son códigos, no prosa.

La fuente de la acción es explícita:

- ``explicit``: la petición traía un comando ``$[...]`` del contrato;
- ``classified``: el runtime resolvió la intención;
- ``pending_classification``: la petición entró sin comando explícito y
  todavía no ha pasado por el runtime.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from ...ai.commands.schemas import extract_command
from .constants import (
    COMMAND_ACCEPTED,
    COMMAND_PENDING,
    SOURCE_EXPLICIT,
    SOURCE_PENDING,
)
from .exceptions import CommandLogError
from .repository import CommandLogRepository
from .schemas import CommandLogPage, CommandLogRead


@Repositories(CommandLogRepository)
class CommandLogService(Service):
    CommandLogRepository: CommandLogRepository

    @injectable
    @handle_service_errors
    async def record_ingress(
        self,
        user_id: int,
        instruction: str,
        workspace_id: int | None = None,
        session_id: int | None = None,
        actor_profile_id: int | None = None,
        operation_id: int | None = None,
        language: str | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[CommandLogRead]:
        """Registra la entrada de un comando.

        Si la petición trae un comando explícito, se registra con su
        argumento. Si no, la entrada queda pendiente de clasificación: el
        runtime es quien la resuelve.
        """
        explicit = extract_command(instruction or "")
        if explicit is not None:
            return await self.CommandLogRepository.append(
                user_id=user_id,
                command=explicit.action,
                argument=explicit.argument,
                source=SOURCE_EXPLICIT,
                status=COMMAND_ACCEPTED,
                language=language,
                workspace_id=workspace_id,
                session_id=session_id,
                actor_profile_id=actor_profile_id,
                operation_id=operation_id,
                db=db,
            ), None

        return await self.CommandLogRepository.append(
            user_id=user_id,
            command=None,
            argument=None,
            source=SOURCE_PENDING,
            status=COMMAND_PENDING,
            language=language,
            workspace_id=workspace_id,
            session_id=session_id,
            actor_profile_id=actor_profile_id,
            operation_id=operation_id,
            db=db,
        ), None

    @injectable
    @handle_service_errors
    async def record_classification(
        self,
        entry_id: int,
        action: str,
        confidence: float | None = None,
        status: str = COMMAND_ACCEPTED,
        reason_codes: list[str] | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[CommandLogRead]:
        """Actualiza la entrada con la intención que resolvió el runtime."""
        updated = await self.CommandLogRepository.update_entry(
            entry_id,
            {
                "command": action,
                "source": "classified",
                "confidence": confidence,
                "status": status,
                "reason_codes": list(reason_codes or []),
            },
            db=db,
        )
        if updated is None:
            return None, CommandLogError()
        return updated, None

    @injectable
    @handle_service_errors
    async def list_entries(
        self,
        workspace_id: int | None = None,
        user_id: int | None = None,
        command: str | None = None,
        status: str | None = None,
        source: str | None = None,
        since: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[CommandLogPage]:
        """Página del log de comandos, de la más reciente a la más antigua."""
        items = await self.CommandLogRepository.list_entries(
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            since=since,
            limit=limit,
            offset=offset,
            db=db,
        )
        total = await self.CommandLogRepository.count_entries(
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            since=since,
            db=db,
        )
        return (
            CommandLogPage(items=items, total=total, limit=limit, offset=offset),
            None,
        )
