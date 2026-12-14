"""MCP controller for Workspace Actors, sessions, recipients, and messaging."""

from typing import Annotated

from fastapi import HTTPException
from fastmcp.server.dependencies import get_http_request
from pydantic import Field

from core.database import SessionAsync
from core.lib.decorators import Services, Tool
from core.lib.mcp.errors import McpErrorResult, mcp_error
from core.lib.register import MCP
from core.security.shield import Shield
from src.modules.workspaces.actor.schemas import ActorProfileUpdate, ActorProfileWrite
from src.modules.workspaces.actor.services import ActorService
from src.modules.workspaces.exceptions import ValidationFailedError
from src.modules.workspaces.message.schemas import MessageCreate
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.session.schemas import ChatSessionCreate
from src.modules.workspaces.session.services import SessionService
from src.modules.workspaces.workspace.services import WorkspaceService

from .types import (
    ActorListResult,
    ActorResult,
    WorkspaceListResult,
    WorkspaceMessageSendResult,
    WorkspaceMessagesResult,
    WorkspaceRecipientsResult,
    WorkspaceSessionListResult,
    WorkspaceSessionOpenResult,
)


@Shield.register(context="MCP")
@Services(
    WorkspaceService,
    ActorService,
    SessionService,
    MessageService,
)
class WorkspacesMCP(MCP):
    mcp_server = "bahia"

    WorkspaceService: WorkspaceService
    ActorService: ActorService
    SessionService: SessionService
    MessageService: MessageService

    def _current_user_id(self) -> int:
        user_id = getattr(get_http_request().state, "mcp_user_id", None)
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            raise HTTPException(
                status_code=401, detail="Authenticated user is missing."
            )
        return user_id

    @Tool(
        name="workspace_list",
        description="List active Workspaces visible to the authenticated User.",
    )
    @Shield.need(
        name="workspaces.mcp.read",
        action="read",
        type="mcp",
        description="List Workspaces visible to the authenticated User.",
    )
    async def workspace_list(self) -> WorkspaceListResult | McpErrorResult:
        user_id = self._current_user_id()
        async with SessionAsync() as db:
            workspaces, error = await self.WorkspaceService.list_workspaces(
                user_id, db=db
            )
        if error:
            return mcp_error(error)
        assert workspaces is not None
        return {
            "status": "ok",
            "workspaces": [item.model_dump(mode="json") for item in workspaces],
        }

    @Tool(
        name="actor_list",
        description="List the authenticated User's own Actor profiles in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.actors.list",
        action="read",
        type="mcp",
        description="List own Actor profiles in a Workspace.",
    )
    async def actor_list(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
    ) -> ActorListResult | McpErrorResult:
        user_id = self._current_user_id()
        async with SessionAsync() as db:
            actors, error = await self.ActorService.list_own_actors(
                workspace_id, user_id, db=db
            )
        if error:
            return mcp_error(error)
        assert actors is not None
        return {
            "status": "ok",
            "actors": [actor.model_dump(mode="json") for actor in actors],
        }

    @Tool(
        name="actor_create",
        description="Create a new Actor profile for the authenticated User in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.actors.create",
        action="create",
        type="mcp",
        description="Create an Actor profile in a Workspace.",
    )
    async def actor_create(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
        title: Annotated[str, Field(min_length=1, max_length=200)],
        knowledge_description: Annotated[str, Field(min_length=1)],
    ) -> ActorResult | McpErrorResult:
        user_id = self._current_user_id()
        payload = ActorProfileWrite(
            title=title,
            knowledge_description=knowledge_description,
        )
        async with SessionAsync() as db:
            actor, error = await self.ActorService.create_actor_profile(
                workspace_id, user_id, payload, db=db
            )
        if error:
            return mcp_error(error)
        assert actor is not None
        return {"status": "ok", "actor": actor.model_dump(mode="json")}

    @Tool(
        name="actor_update",
        description="Update one of the authenticated User's Actor profiles in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.actors.update",
        action="update",
        type="mcp",
        description="Update an owned Actor profile in a Workspace.",
    )
    async def actor_update(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
        actor_id: Annotated[int, Field(gt=0)],
        title: Annotated[str | None, Field(min_length=1, max_length=200)] = None,
        knowledge_description: Annotated[str | None, Field(min_length=1)] = None,
    ) -> ActorResult | McpErrorResult:
        user_id = self._current_user_id()
        if title is None and knowledge_description is None:
            return mcp_error(
                ValidationFailedError(
                    "Provide at least one field to update: title or knowledge_description."
                )
            )
        payload = ActorProfileUpdate(
            title=title,
            knowledge_description=knowledge_description,
        )
        async with SessionAsync() as db:
            actor, error = await self.ActorService.update_actor_profile(
                actor_id, user_id, workspace_id, payload, db=db
            )
        if error:
            return mcp_error(error)
        assert actor is not None
        return {"status": "ok", "actor": actor.model_dump(mode="json")}

    @Tool(
        name="workspace_session_list",
        description="List the authenticated User's chat sessions in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.sessions.read",
        action="read",
        type="mcp",
        description="List own chat sessions in a Workspace.",
    )
    async def workspace_session_list(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
    ) -> WorkspaceSessionListResult | McpErrorResult:
        user_id = self._current_user_id()
        async with SessionAsync() as db:
            sessions, error = await self.SessionService.list_sessions(
                workspace_id, user_id, db=db
            )
        if error:
            return mcp_error(error)
        assert sessions is not None
        return {
            "status": "ok",
            "sessions": [session.model_dump(mode="json") for session in sessions],
        }

    @Tool(
        name="workspace_session_open",
        description="Open or reuse an active chat session for an owned Actor in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.sessions.open",
        action="create",
        type="mcp",
        description="Open a chat session for an owned Actor.",
    )
    async def workspace_session_open(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
        actor_id: Annotated[int, Field(gt=0)],
    ) -> WorkspaceSessionOpenResult | McpErrorResult:
        user_id = self._current_user_id()
        payload = ChatSessionCreate(actor_profile_id=actor_id)
        async with SessionAsync() as db:
            session, error = await self.SessionService.create_session(
                workspace_id, user_id, payload, db=db
            )
        if error:
            return mcp_error(error)
        assert session is not None
        return {"status": "ok", "session": session.model_dump(mode="json")}

    @Tool(
        name="workspace_recipients",
        description="List authorized recipient sessions and their Actor descriptions in a Workspace.",
    )
    @Shield.need(
        name="workspaces.mcp.recipients.read",
        action="read",
        type="mcp",
        description="List authorized recipient sessions in a Workspace.",
    )
    async def workspace_recipients(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
    ) -> WorkspaceRecipientsResult | McpErrorResult:
        user_id = self._current_user_id()
        async with SessionAsync() as db:
            recipients, error = await self.SessionService.list_recipient_sessions(
                workspace_id, user_id, db=db
            )
        if error:
            return mcp_error(error)
        assert recipients is not None
        return {
            "status": "ok",
            "recipients": [
                recipient.model_dump(mode="json") for recipient in recipients
            ],
        }

    @Tool(
        name="workspace_messages",
        description="Read private message history for one of the User's sessions using an optional cursor.",
    )
    @Shield.need(
        name="workspaces.mcp.messages.read",
        action="read",
        type="mcp",
        description="Read private message history for an owned session.",
    )
    async def workspace_messages(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
        session_id: Annotated[int, Field(gt=0)],
        after: Annotated[str | None, Field(min_length=1, max_length=512)] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
    ) -> WorkspaceMessagesResult | McpErrorResult:
        user_id = self._current_user_id()
        async with SessionAsync() as db:
            page, error = await self.MessageService.list_messages(
                workspace_id=workspace_id,
                user_id=user_id,
                session_id=session_id,
                after=after,
                limit=limit,
                db=db,
            )
        if error:
            return mcp_error(error)
        assert page is not None
        return {
            "status": "ok",
            "items": [item.model_dump(mode="json") for item in page.items],
            "next_cursor": page.next_cursor,
        }

    @Tool(
        name="workspace_message_send",
        description="Send a private request or correlated response between two Workspace sessions.",
    )
    @Shield.need(
        name="workspaces.mcp.messages.send",
        action="create",
        type="mcp",
        description="Send a private message between two Workspace sessions.",
    )
    async def workspace_message_send(
        self,
        workspace_id: Annotated[int, Field(gt=0)],
        session_id: Annotated[int, Field(gt=0)],
        recipient_session_id: Annotated[int, Field(gt=0)],
        text: Annotated[str, Field(min_length=1)],
        idempotency_key: Annotated[str, Field(min_length=1, max_length=128)],
        correlation_id: Annotated[
            str | None, Field(min_length=1, max_length=128)
        ] = None,
        language: Annotated[str | None, Field(min_length=2, max_length=16)] = None,
    ) -> WorkspaceMessageSendResult | McpErrorResult:
        user_id = self._current_user_id()
        payload = MessageCreate(
            session_id=session_id,
            recipient_session_id=recipient_session_id,
            text=text,
            correlation_id=correlation_id,
            language=language,
        )
        async with SessionAsync() as db:
            message, error = await self.MessageService.send_message(
                workspace_id=workspace_id,
                user_id=user_id,
                payload=payload,
                idempotency_key=idempotency_key,
                db=db,
            )
        if error:
            return mcp_error(error)
        assert message is not None
        return {"status": "ok", "message": message.model_dump(mode="json")}
