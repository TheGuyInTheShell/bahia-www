"""API de automatizaciones.

Rutas bajo el prefijo declarado por el manifest (`/api/v1/automations`).
El controller resuelve el usuario autenticado, delega en services y nunca
accede a repositories ni a la capa ORM.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from uuid import UUID

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Delete, Get, Post, Put
from core.lib.decorators.cache import cached
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.shield import Shield

from src.addons.automations.domain.schemas import (
    AutomationCreate,
    AutomationDraftRead,
    AutomationExecutionRead,
    AutomationMemberRead,
    AutomationRead,
    AutomationTemplateCreate,
    AutomationTemplateRead,
    AutomationUpdate,
    AutomationVersionRead,
    NodeExecutionRead,
)
from src.addons.automations.domain.services import (
    AutomationService,
    ExecutionService,
    SharingService,
    TemplateService,
)
from src.addons.automations.domain.types import ErrorType, ExecutionMode, ExecutionStatus
from src.addons.automations.runtime.palette import build_node_palette, build_trigger_palette
from src.addons.automations.runtime.expressions import function_catalog
from src.addons.automations.runtime import intake
from src.modules.users.services import UsersService
from .helpers import current_user_id, publish_execution, raise_http
from .types import (
    AutomationCreateRequest,
    AutomationUpdateRequest,
    MemberGrantRequest,
    RollbackRequest,
    SaveDraftRequest,
    TestRunRequest,
)


@Shield.register(context="AutomationsAPI")
@Services(AutomationService, ExecutionService, TemplateService, SharingService, UsersService)
class AutomationsController(Controller):
    AutomationService: AutomationService
    ExecutionService: ExecutionService
    TemplateService: TemplateService
    SharingService: SharingService
    UsersService: UsersService

    # ------------------------------------------------------------------
    # Registry / palette
    # ------------------------------------------------------------------

    # The registry is a list of registered classes: it cannot change while the
    # process runs, and the editor fetches both halves on every page open, before
    # it can draw anything. `build_*_palette` is already `lru_cache`d, so this
    # layer removes the serialisation too. Below `@Shield.need` on purpose: the
    # permission is checked on every call, cache hit or not, and `cached` falls
    # through to the handler when no cache driver is registered.
    @Get("/node-types")
    @Shield.need(
        name="automations.node_types.read",
        action="read",
        type="endpoint",
        description="List node type metadata for the editor palette",
    )
    @cached(ttl=300, prefix="automations:node-types")
    async def list_node_types(self) -> list[dict[str, Any]]:
        return [item.model_dump() for item in build_node_palette()]

    @Get("/trigger-types")
    @Shield.need(
        name="automations.trigger_types.read",
        action="read",
        type="endpoint",
        description="List trigger type metadata for the editor palette",
    )
    @cached(ttl=300, prefix="automations:trigger-types")
    async def list_trigger_types(self) -> list[dict[str, Any]]:
        return [item.model_dump() for item in build_trigger_palette()]

    @Get("/expression-functions")
    @Shield.need(
        name="automations.expression_functions.read",
        action="read",
        type="endpoint",
        description="List the safe helper functions available to expressions",
    )
    @cached(ttl=300, prefix="automations:expression-functions")
    async def list_expression_functions(self) -> list[dict[str, object]]:
        return function_catalog()

    # ------------------------------------------------------------------
    # Automations
    # ------------------------------------------------------------------

    @Get("/")
    @Shield.need(
        name="automations.list",
        action="read",
        type="endpoint",
        description="List automations owned by the current user",
    )
    async def list_automations(
        self,
        request: Request,
        limit: int = 100,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationRead]:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.list_owned(user_id, limit)
        if error:
            raise_http(error)
        return result or []

    @Post("/", status_code=201)
    @Shield.need(
        name="automations.create",
        action="create",
        type="endpoint",
        description="Create an automation draft owned by the current user",
    )
    async def create_automation(
        self,
        request: Request,
        payload: AutomationCreateRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.create(
            AutomationCreate(owner_id=user_id, **payload.model_dump())
        )
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Get("/{automation_id}")
    @Shield.need(
        name="automations.get",
        action="read",
        type="endpoint",
        description="Get an automation owned by the current user",
    )
    async def get_automation(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.get_owned(user_id, automation_id)
        if error:
            raise_http(error)
        return result

    @Put("/{automation_id}")
    @Shield.need(
        name="automations.update",
        action="update",
        type="endpoint",
        description="Update automation metadata",
    )
    async def update_automation(
        self,
        request: Request,
        automation_id: UUID,
        payload: AutomationUpdateRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.update_owned(
            user_id,
            automation_id,
            AutomationUpdate(**payload.model_dump(exclude_unset=True)),
        )
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Get("/{automation_id}/draft")
    @Shield.need(
        name="automations.draft.read",
        action="read",
        type="endpoint",
        description="Read the draft graph and its editor state",
    )
    async def read_draft(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationDraftRead:
        """404 when nothing is saved yet: the client treats it as an empty graph."""
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.get_draft(user_id, automation_id)
        if error:
            raise_http(error)
        return cast(AutomationDraftRead, result)

    @Put("/{automation_id}/draft")
    @Shield.need(
        name="automations.draft.save",
        action="update",
        type="endpoint",
        description="Save the normalized graph and editor state as draft",
    )
    async def save_draft(
        self,
        request: Request,
        automation_id: UUID,
        payload: SaveDraftRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.save_draft(
            user_id,
            automation_id,
            payload.definition,
            payload.editor_state,
            payload.expected_revision,
        )
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Get("/{automation_id}/versions")
    @Shield.need(
        name="automations.versions.list",
        action="read",
        type="endpoint",
        description="List versions of an automation",
    )
    async def list_versions(
        self,
        request: Request,
        automation_id: UUID,
        limit: int = Query(20, ge=1, le=100),
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationVersionRead]:
        # Newest first, capped, and the cap is in the contract rather than a
        # default buried in the repository. Every version carries its whole
        # `definition_json`, so the old implicit 100 meant a page open could pull
        # a hundred graphs to render one revision badge. The editor asks for
        # this on every flow selection and reads the list in full only when the
        # versions drawer opens.
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.list_versions(
            user_id, automation_id, limit
        )
        if error:
            raise_http(error)
        return result or []

    # ------------------------------------------------------------------
    # Test / live
    # ------------------------------------------------------------------

    @Post("/{automation_id}/test")
    @Shield.need(
        name="automations.test",
        action="test",
        type="endpoint",
        description="Queue a test execution for the draft",
    )
    async def run_test(
        self,
        request: Request,
        automation_id: UUID,
        payload: TestRunRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationExecutionRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.ExecutionService.create_for_owned(
            user_id,
            automation_id,
            mode="test",
            trigger_id=payload.trigger_id,
            trigger_type=payload.trigger_type,
            event_id=payload.event_id,
        )
        if error:
            raise_http(error)
        await db.commit()
        # After the commit, never before: a run enqueued first could execute a
        # transaction that then rolls back. If the publish fails the row stays
        # `queued` and recovery reclaims it.
        publish_execution(cast(AutomationExecutionRead, result).uid)
        return cast(AutomationExecutionRead, result)

    @Post("/{automation_id}/publish")
    @Shield.need(
        name="automations.publish",
        action="publish",
        type="endpoint",
        description="Publish the current draft as an immutable version",
    )
    async def publish(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.publish(user_id, automation_id)
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Post("/{automation_id}/rollback")
    @Shield.need(
        name="automations.rollback",
        action="publish",
        type="endpoint",
        description="Roll back to a previous published revision",
    )
    async def rollback(
        self,
        request: Request,
        automation_id: UUID,
        payload: RollbackRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.rollback(
            user_id, automation_id, payload.revision
        )
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Post("/{automation_id}/enable")
    @Shield.need(
        name="automations.live.enable",
        action="live",
        type="endpoint",
        description="Enable live execution for the published version",
    )
    async def enable_live(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.enable_live(user_id, automation_id)
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    @Post("/{automation_id}/disable")
    @Shield.need(
        name="automations.live.disable",
        action="live",
        type="endpoint",
        description="Disable live execution",
    )
    async def disable_live(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.AutomationService.disable_live(user_id, automation_id)
        if error:
            raise_http(error)
        await db.commit()
        await intake.refresh()
        return result

    # ------------------------------------------------------------------
    # Executions
    # ------------------------------------------------------------------

    @Get("/{automation_id}/executions")
    @Shield.need(
        name="automations.executions.list",
        action="read",
        type="endpoint",
        description="List executions of an automation",
    )
    async def list_executions(
        self,
        request: Request,
        automation_id: UUID,
        limit: int = Query(50, ge=1, le=200),
        mode: ExecutionMode | None = None,
        status: ExecutionStatus | None = None,
        error_type: ErrorType | None = None,
        since: datetime | None = None,
        before_id: int | None = Query(None, ge=1),
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationExecutionRead]:
        """Server-side filters and keyset pagination (FR-031).

        The limits and the cursor are an API contract: the client must not
        assume the whole history fits in one response.
        """
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.ExecutionService.list_for_owned(
            user_id,
            automation_id,
            limit,
            mode=mode,
            status=status,
            error_type=error_type,
            created_after=since,
            before_id=before_id,
        )
        if error:
            raise_http(error)
        return result or []

    @Get("/{automation_id}/executions/{execution_id}")
    @Shield.need(
        name="automations.executions.get",
        action="read",
        type="endpoint",
        description="Get a single execution",
    )
    async def get_execution(
        self,
        request: Request,
        automation_id: UUID,
        execution_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationExecutionRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.ExecutionService.get_owned(
            user_id, execution_id, automation_id
        )
        if error:
            raise_http(error)
        return result

    @Get("/{automation_id}/executions/{execution_id}/nodes")
    @Shield.need(
        name="automations.executions.nodes",
        action="read",
        type="endpoint",
        description="List the per-node trace of an execution",
    )
    async def list_execution_nodes(
        self,
        request: Request,
        automation_id: UUID,
        execution_id: UUID,
        limit: int = Query(200, ge=1, le=500),
        before_id: int | None = Query(None, ge=1),
        db: AsyncSession = Depends(get_async_db),
    ) -> list[NodeExecutionRead]:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.ExecutionService.list_nodes(
            user_id, automation_id, execution_id, limit, before_id
        )
        if error:
            raise_http(error)
        return result or []

    @Post("/{automation_id}/executions/{execution_id}/cancel")
    @Shield.need(
        name="automations.executions.cancel",
        action="update",
        type="endpoint",
        description="Cancel a running execution",
    )
    async def cancel_execution(
        self,
        request: Request,
        automation_id: UUID,
        execution_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationExecutionRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.ExecutionService.cancel(
            user_id, execution_id, automation_id
        )
        if error:
            raise_http(error)
        await db.commit()
        return result

    # ------------------------------------------------------------------
    # Sharing
    # ------------------------------------------------------------------

    @Get("/{automation_id}/members")
    @Shield.need(
        name="automations.members.list",
        action="read",
        type="endpoint",
        description="List shared members of an automation",
    )
    async def list_members(
        self,
        request: Request,
        automation_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationMemberRead]:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.SharingService.list_members(user_id, automation_id)
        if error:
            raise_http(error)
        return result or []

    @Post("/{automation_id}/members", status_code=201)
    @Shield.need(
        name="automations.members.grant",
        action="update",
        type="endpoint",
        description="Grant or update the access level of a shared member",
    )
    async def grant_member(
        self,
        request: Request,
        automation_id: UUID,
        payload: MemberGrantRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationMemberRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.SharingService.grant(
            user_id, automation_id, payload.user_id, payload.access_level
        )
        if error:
            raise_http(error)
        await db.commit()
        return result

    @Delete("/{automation_id}/members/{member_user_id}", status_code=204)
    @Shield.need(
        name="automations.members.revoke",
        action="delete",
        type="endpoint",
        description="Revoke the access of a shared member",
    )
    async def revoke_member(
        self,
        request: Request,
        automation_id: UUID,
        member_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user_id = await current_user_id(request, self.UsersService, db)
        _, error = await self.SharingService.revoke(user_id, automation_id, member_user_id)
        if error:
            raise_http(error)
        await db.commit()

    # ------------------------------------------------------------------
    # Templates
    # ------------------------------------------------------------------

    @Get("/templates")
    @Shield.need(
        name="automations.templates.list",
        action="read",
        type="endpoint",
        description="List reusable node templates owned by the current user",
    )
    async def list_templates(
        self,
        request: Request,
        limit: int = 100,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationTemplateRead]:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.TemplateService.list_owned(user_id, limit)
        if error:
            raise_http(error)
        return result or []

    @Post("/templates", status_code=201)
    @Shield.need(
        name="automations.templates.create",
        action="create",
        type="endpoint",
        description="Create a reusable node template",
    )
    async def create_template(
        self,
        request: Request,
        payload: AutomationTemplateCreate,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationTemplateRead:
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.TemplateService.create(
            payload.model_copy(update={"owner_id": user_id})
        )
        if error:
            raise_http(error)
        await db.commit()
        return result

    @Delete("/templates/{template_id}", status_code=204)
    @Shield.need(
        name="automations.templates.delete",
        action="delete",
        type="endpoint",
        description="Delete a reusable node template",
    )
    async def delete_template(
        self,
        request: Request,
        template_id: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        user_id = await current_user_id(request, self.UsersService, db)
        _, error = await self.TemplateService.delete_owned(user_id, template_id)
        if error:
            raise_http(error)
        await db.commit()


__all__ = ["AutomationsController"]
