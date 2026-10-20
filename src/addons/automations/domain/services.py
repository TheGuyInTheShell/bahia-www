"""Services de automatizations: reglas de ownership y ServiceResult."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import cast
from uuid import UUID, uuid4

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service
from src.addons.automations.domain.access import can
from src.addons.automations.domain.redaction import redact_object
from src.addons.automations.domain.secrets import protect_definition, restore_definition
from src.addons.automations.domain.exceptions import (
    AutomationForbiddenError,
    AutomationNotFoundError,
    DraftInvalidError,
    DraftNotFoundError,
    DraftRevisionConflictError,
    DuplicateEventError,
    ExecutionNodesForbiddenError,
    ExecutionNotFoundError,
    ExecutionNotCancellableError,
    ExternalTriggerInTestError,
    LiveNotEnabledError,
    MemberGrantInvalidError,
    TemplateNotFoundError,
    VersionNotFoundError,
    VersionNotSupportedError,
)
from src.addons.automations.domain.repository import (
    AutomationMemberRepository,
    AutomationRepository,
    AutomationVersionRepository,
    EventClaimRepository,
    ExecutionRepository,
    NodeExecutionRepository,
    TemplateRepository,
)
from src.addons.automations.domain.schemas import (
    AutomationCreate,
    AutomationDraftRead,
    AutomationEventClaimCreate,
    AutomationExecutionCreate,
    AutomationExecutionRead,
    AutomationMemberCreate,
    AutomationMemberRead,
    AutomationRead,
    AutomationTemplateCreate,
    AutomationTemplateRead,
    AutomationTemplateUpdate,
    AutomationUpdate,
    AutomationVersionCreate,
    AutomationVersionRead,
    NodeExecutionRead,
)
from src.addons.automations.domain.types import (
    SCHEMA_VERSION,
    AccessLevel,
    ErrorType,
    ExecutionMode,
    ExecutionStatus,
    TriggerType,
    VersionState,
    JsonObject,
)
from src.addons.automations.runtime.idempotency import build_event_key
from src.addons.automations.runtime.graph import GraphValidationError, compile_graph
from src.addons.automations.runtime.expressions import (
    ExpressionError,
    validate_expression_templates,
)


def _checksum(definition: dict[str, object]) -> str:
    payload = json.dumps(definition, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@Repositories(AutomationRepository, AutomationMemberRepository)
class SharingService(Service):
    AutomationRepository: AutomationRepository
    AutomationMemberRepository: AutomationMemberRepository

    async def _access_level(
        self, user_id: int, automation: AutomationRead
    ) -> AccessLevel | None:
        """Nivel efectivo del usuario: `manager` para el owner, grant o `None`."""
        if automation.owner_id == user_id:
            return "manager"
        return await self.AutomationMemberRepository.get_level(automation.id, user_id)

    async def _require(self, automation_uid: UUID) -> AutomationRead:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        if automation is None:
            raise AutomationNotFoundError()
        return automation

    @injectable
    @handle_service_errors
    async def grant(
        self,
        owner_id: int,
        automation_uid: UUID,
        member_user_id: int,
        access_level: AccessLevel,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationMemberRead]:
        """Concede o actualiza el acceso. El `automation_id` sale del path, nunca del cliente."""
        automation = await self._require(automation_uid)
        if automation.owner_id != owner_id:
            return None, AutomationForbiddenError()
        if member_user_id == automation.owner_id:
            return None, MemberGrantInvalidError()
        created = await self.AutomationMemberRepository.upsert(
            AutomationMemberCreate(
                automation_id=automation.id,
                user_id=member_user_id,
                access_level=access_level,
                invited_by=owner_id,
            )
        )
        return created, None

    @injectable
    @handle_service_errors
    async def list_members(
        self, user_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[list[AutomationMemberRead]]:
        automation = await self._require(automation_uid)
        if not can(await self._access_level(user_id, automation), "read"):
            return None, AutomationForbiddenError()
        return await self.AutomationMemberRepository.list_for_automation(automation.id), None

    @injectable
    @handle_service_errors
    async def revoke(
        self, user_id: int, automation_uid: UUID, member_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[bool]:
        automation = await self._require(automation_uid)
        if not can(await self._access_level(user_id, automation), "manage_access"):
            return None, AutomationForbiddenError()
        if member_user_id == automation.owner_id:
            return None, MemberGrantInvalidError()
        return await self.AutomationMemberRepository.revoke(automation.id, member_user_id), None

    @injectable
    @handle_service_errors
    async def list_for_user(
        self, user_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[list[AutomationMemberRead]]:
        return await self.AutomationMemberRepository.list_for_user(user_id), None


@Repositories(AutomationRepository, AutomationVersionRepository, AutomationMemberRepository)
class AutomationService(Service):
    AutomationRepository: AutomationRepository
    AutomationMemberRepository: AutomationMemberRepository
    AutomationVersionRepository: AutomationVersionRepository

    @staticmethod
    def _safe_definition(definition: JsonObject) -> JsonObject:
        try:
            return redact_object(restore_definition(definition))
        except ValueError:
            return redact_object(definition)

    @staticmethod
    def _validate_published_definition(
        definition: JsonObject,
    ) -> JsonObject:
        restored = restore_definition(definition)
        validate_expression_templates(restored)
        if restored.get("nodes"):
            compile_graph(restored, require_trigger=True, require_reachable=True)
        return restored

    async def _capability_level(
        self, user_id: int, automation: AutomationRead
    ) -> AccessLevel | None:
        if automation.owner_id == user_id:
            return "manager"
        return await self.AutomationMemberRepository.get_level(automation.id, user_id)

    async def _require_capability(
        self,
        user_id: int,
        automation: AutomationRead | None,
        capability: str,
    ) -> AutomationRead | None:
        """Valida la capacidad y devuelve la automatización, o `None` si falla."""
        if automation is None:
            raise AutomationNotFoundError()
        if not can(await self._capability_level(user_id, automation), capability):
            raise AutomationForbiddenError()
        return automation

    @injectable
    @handle_service_errors
    async def create(
        self, payload: AutomationCreate, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.create(payload)
        if payload.definition_json:
            version = await self.AutomationVersionRepository.create(
                AutomationVersionCreate(
                    automation_id=automation.id,
                    revision=1,
                    definition_json=cast(dict[str, object], protect_definition(payload.definition_json)),
                    editor_state_json=payload.editor_state_json,
                    checksum=_checksum(payload.definition_json),
                    created_by=payload.owner_id,
                )
            )
            automation = await self.AutomationRepository.attach_version(
                automation.uid, version.uid, "draft"
            ) or automation
        return automation, None

    @injectable
    @handle_service_errors
    async def get_owned(
        self, owner_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        return await self._require_capability(owner_id, automation, "read"), None

    @injectable
    @handle_service_errors
    async def list_owned(
        self, owner_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[list[AutomationRead]]:
        # One query, owned-or-shared. This used to be the owner's list, then the
        # memberships, then one `get_by_id` per membership — so the editor's
        # first request grew with the number of flows the user was invited to,
        # and the loop compared a numeric id against a set of uids, so it never
        # matched and duplicated rows it already had.
        return await self.AutomationRepository.list_visible_to(owner_id, limit), None

    @injectable
    @handle_service_errors
    async def update_owned(
        self,
        owner_id: int,
        automation_uid: UUID,
        payload: AutomationUpdate,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "update")
        updated = await self.AutomationRepository.update(
            automation_uid, payload.model_dump(exclude_unset=True)
        )
        return updated, None

    @injectable
    @handle_service_errors
    async def get_draft(
        self,
        owner_id: int,
        automation_uid: UUID,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationDraftRead]:
        """Reads the `draft` revision with its visual state. 404 when there is none.

        Reuses `_require_capability(..., "read")`, so a `viewer` and a `runner`
        read the draft and writing it keeps requiring `update`.
        """
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "read")
        versions = await self.AutomationVersionRepository.list_for_automation(automation.id)
        draft = next((item for item in versions if item.state == "draft"), None)
        if draft is None:
            return None, DraftNotFoundError()
        return AutomationDraftRead(
            definition=cast(dict[str, object], self._safe_definition(draft.definition_json)),
            editor_state=draft.editor_state_json,
            revision=draft.revision,
        ), None

    @injectable
    @handle_service_errors
    async def save_draft(
        self,
        owner_id: int,
        automation_uid: UUID,
        definition: dict[str, object],
        editor_state: dict[str, object] | None = None,
        expected_revision: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "update")
        if definition.get("schema_version") != SCHEMA_VERSION:
            return None, VersionNotSupportedError()
        try:
            validate_expression_templates(definition)
            if definition.get("nodes"):
                compile_graph(definition, require_trigger=True, require_reachable=True)
        except (ExpressionError, GraphValidationError, ValueError):
            return None, DraftInvalidError()
        versions = await self.AutomationVersionRepository.list_for_automation(automation.id)
        draft = next((item for item in versions if item.state == "draft"), None)
        # Optimistic concurrency: a stale writer must not overwrite the work of
        # whoever saved after it hydrated the graph.
        if (
            draft is not None
            and expected_revision is not None
            and draft.revision != expected_revision
        ):
            return None, DraftRevisionConflictError(draft.revision)
        if draft is None:
            revision = max((item.revision for item in versions), default=0) + 1
            draft = await self.AutomationVersionRepository.create(
                AutomationVersionCreate(
                    automation_id=automation.id,
                    revision=revision,
                    definition_json=cast(dict[str, object], protect_definition(cast(JsonObject, definition))),
                    editor_state_json=editor_state or {},
                    checksum=_checksum(definition),
                    created_by=owner_id,
                )
            )
        else:
            draft = await self.AutomationVersionRepository.update_draft(
                draft.uid,
                {
                    "definition_json": protect_definition(definition),
                    "editor_state_json": editor_state or {},
                    "checksum": _checksum(definition),
                },
            )
        if draft is None:
            return None, DraftInvalidError()
        updated = await self.AutomationRepository.attach_version(
            automation_uid, draft.uid, "draft"
        )
        result = updated or automation
        # The editor needs the revision it just wrote, otherwise its next
        # `expected_revision` is stale and the guard rejects its own edit.
        return result.model_copy(update={"draft_revision": draft.revision}), None

    @injectable
    @handle_service_errors
    async def publish(
        self, owner_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "publish")
        versions = await self.AutomationVersionRepository.list_for_automation(automation.id)
        draft = next((item for item in versions if item.state == "draft"), None)
        if draft is None:
            return None, DraftInvalidError()
        try:
            definition = self._validate_published_definition(draft.definition_json)
        except (ExpressionError, GraphValidationError, ValueError):
            return None, DraftInvalidError()
        published = await self.AutomationVersionRepository.create(
            AutomationVersionCreate(
                automation_id=automation.id,
                revision=max(item.revision for item in versions) + 1,
                state="published",
                definition_json=cast(dict[str, object], protect_definition(cast(JsonObject, definition))),
                editor_state_json=draft.editor_state_json,
                checksum=draft.checksum,
                created_by=owner_id,
                published_at=datetime.now(timezone.utc),
            )
        )
        updated = await self.AutomationRepository.attach_version(
            automation_uid, published.uid, "published", live_enabled=False
        )
        return updated or automation, None

    @injectable
    @handle_service_errors
    async def list_versions(
        self,
        owner_id: int,
        automation_uid: UUID,
        limit: int = 20,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[AutomationVersionRead]]:
        """Newest first, capped. The cap is a parameter because every version
        carries a whole `definition_json`: the editor fetches this on every flow
        selection to render one revision badge."""
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "read")
        versions = await self.AutomationVersionRepository.list_for_automation(
            automation.id, limit
        )
        return [
            version.model_copy(
                update={"definition_json": self._safe_definition(version.definition_json)}
            )
            for version in versions
        ], None

    @injectable
    @handle_service_errors
    async def rollback(
        self,
        owner_id: int,
        automation_uid: UUID,
        revision: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "publish")
        versions = await self.AutomationVersionRepository.list_for_automation(automation.id)
        target = next((item for item in versions if item.revision == revision), None)
        if target is None:
            return None, VersionNotFoundError()
        try:
            definition = self._validate_published_definition(target.definition_json)
        except (ExpressionError, GraphValidationError, ValueError):
            return None, DraftInvalidError()
        restored = await self.AutomationVersionRepository.create(
            AutomationVersionCreate(
                automation_id=automation.id,
                revision=max(item.revision for item in versions) + 1,
                state="published",
                definition_json=cast(dict[str, object], protect_definition(cast(JsonObject, definition))),
                editor_state_json=target.editor_state_json,
                checksum=target.checksum,
                created_by=owner_id,
                published_at=datetime.now(timezone.utc),
            )
        )
        updated = await self.AutomationRepository.attach_version(
            automation_uid, restored.uid, "published", live_enabled=False
        )
        return updated or automation, None

    @injectable
    @handle_service_errors
    async def enable_live(
        self, owner_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "live")
        if automation.published_version_id is None:
            return None, LiveNotEnabledError()
        get_version = getattr(type(self.AutomationVersionRepository), "get_by_id", None)
        if get_version is not None and isinstance(db, AsyncSession):
            published = await self.AutomationVersionRepository.get_by_id(
                automation.published_version_id, db=db
            )
            if published is None:
                return None, LiveNotEnabledError()
            try:
                self._validate_published_definition(published.definition_json)
            except (ExpressionError, GraphValidationError, ValueError):
                return None, DraftInvalidError()
        updated = await self.AutomationRepository.update(
            automation_uid, {"status": "published", "is_live_enabled": True}
        )
        return updated, None

    @injectable
    @handle_service_errors
    async def disable_live(
        self, owner_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_capability(owner_id, automation, "live")
        updated = await self.AutomationRepository.update(
            automation_uid, {"status": "disabled", "is_live_enabled": False}
        )
        return updated, None


@Repositories(
    AutomationRepository,
    AutomationVersionRepository,
    ExecutionRepository,
    AutomationMemberRepository,
    NodeExecutionRepository,
)
class ExecutionService(Service):
    AutomationRepository: AutomationRepository
    AutomationVersionRepository: AutomationVersionRepository
    ExecutionRepository: ExecutionRepository
    AutomationMemberRepository: AutomationMemberRepository
    NodeExecutionRepository: NodeExecutionRepository

    async def _access_level(self, user_id: int, automation: AutomationRead) -> AccessLevel | None:
        if automation.owner_id == user_id:
            return "manager"
        return await self.AutomationMemberRepository.get_level(automation.id, user_id)

    async def _require_mode(
        self, user_id: int, automation: AutomationRead | None, mode: ExecutionMode
    ) -> AutomationRead | None:
        """`test` requiere capacidad `test`; `live` exige `manager`."""
        if automation is None:
            raise AutomationNotFoundError()
        capability = "test" if mode == "test" else "live"
        if not can(await self._access_level(user_id, automation), capability):
            raise AutomationForbiddenError()
        return automation

    @injectable
    @handle_service_errors
    async def create_for_owned(
        self,
        owner_id: int,
        automation_uid: UUID,
        mode: ExecutionMode,
        trigger_id: str,
        trigger_type: TriggerType,
        event_id: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationExecutionRead]:
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_mode(owner_id, automation, mode)
        # FR-010: en test solo entran eventos solicitados explícitamente.
        if mode == "test" and trigger_type != "manual":
            return None, ExternalTriggerInTestError()
        version_id = (
            automation.draft_version_id
            if mode == "test"
            else automation.published_version_id
        )
        if version_id is None:
            return None, LiveNotEnabledError() if mode == "live" else DraftInvalidError()
        if mode == "live":
            if not automation.is_live_enabled:
                return None, LiveNotEnabledError()
            # FR-011: live nunca ejecuta una versión que no esté en `published`.
            version = await self.AutomationVersionRepository.get_by_id(version_id)
            if version is None or version.state != "published":
                return None, LiveNotEnabledError()
        execution = await self.ExecutionRepository.create(
            AutomationExecutionCreate(
                automation_id=automation.id,
                automation_version_id=version_id,
                mode=mode,
                trigger_id=trigger_id,
                trigger_type=trigger_type,
                event_id=event_id,
            )
        )
        return execution, None

    @injectable
    @handle_service_errors
    async def get_owned(
        self,
        owner_id: int,
        execution_uid: UUID,
        automation_uid: UUID | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationExecutionRead]:
        execution = await self.ExecutionRepository.get_owned(owner_id, execution_uid)
        if execution is None:
            return None, ExecutionNotFoundError()
        if automation_uid is not None:
            automation = await self.AutomationRepository.get_by_uid(automation_uid)
            if automation is None or execution.automation_id != automation.id:
                return None, ExecutionNotFoundError()
        return execution, None

    @injectable
    @handle_service_errors
    async def list_for_owned(
        self,
        owner_id: int,
        automation_uid: UUID,
        limit: int = 50,
        mode: ExecutionMode | None = None,
        status: ExecutionStatus | None = None,
        error_type: ErrorType | None = None,
        created_after: datetime | None = None,
        before_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[AutomationExecutionRead]]:
        """Filtered, keyset-paginated log.

        FR-031: the filters and the limit are a server contract, not something
        the client applies after downloading everything.
        """
        automation = await self.AutomationRepository.get_owned(owner_id, automation_uid)
        if automation is None:
            return None, AutomationNotFoundError()
        return await self.ExecutionRepository.list_for_automation(
            automation.id,
            limit,
            mode=mode,
            status=status,
            error_type=error_type,
            created_after=created_after,
            before_id=before_id,
        ), None

    @injectable
    @handle_service_errors
    async def list_nodes(
        self,
        user_id: int,
        automation_uid: UUID,
        execution_uid: UUID,
        limit: int = 500,
        before_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[NodeExecutionRead]]:
        """Node traces of one execution, for the debug tab and the log.

        Membership is checked twice on purpose: `read` on the automation, and
        that the execution actually belongs to it. Without the second check the
        URL would be a cross-automation read primitive.
        """
        automation = await self.AutomationRepository.get_by_uid(automation_uid)
        await self._require_mode(user_id, automation, "test")
        execution = await self.ExecutionRepository.get_by_uid(execution_uid)
        if execution is None:
            return None, ExecutionNotFoundError()
        if execution.automation_id != automation.id:
            return None, ExecutionNodesForbiddenError()
        return await self.NodeExecutionRepository.list_for_execution(
            execution.id, limit, before_id
        ), None

    @injectable
    @handle_service_errors
    async def cancel(
        self,
        owner_id: int,
        execution_uid: UUID,
        automation_uid: UUID | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationExecutionRead]:
        execution, error = await self.get_owned(owner_id, execution_uid, automation_uid)
        if error:
            return None, error
        if execution.status not in ("queued", "running", "waiting", "retrying"):
            return None, ExecutionNotCancellableError()
        updated = await self.ExecutionRepository.update(
            execution_uid,
            {"status": "cancelled", "finished_at": datetime.now(timezone.utc)},
        )
        return updated, None


@Repositories(TemplateRepository)
class TemplateService(Service):
    TemplateRepository: TemplateRepository

    @injectable
    @handle_service_errors
    async def create(
        self, payload: AutomationTemplateCreate, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[AutomationTemplateRead]:
        # FR-018: un template nunca persiste credenciales.
        safe = payload.model_copy(update={"configuration_json": redact_object(payload.configuration_json)})
        return await self.TemplateRepository.create(safe), None

    @injectable
    @handle_service_errors
    async def list_owned(
        self, owner_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[list[AutomationTemplateRead]]:
        return await self.TemplateRepository.list_for_owner(owner_id, limit), None

    @injectable
    @handle_service_errors
    async def update_owned(
        self,
        owner_id: int,
        template_uid: UUID,
        payload: AutomationTemplateUpdate,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationTemplateRead]:
        if await self.TemplateRepository.get_owned(owner_id, template_uid) is None:
            return None, TemplateNotFoundError()
        changes = payload.model_dump(exclude_unset=True)
        if "configuration_json" in changes and changes["configuration_json"] is not None:
            changes["configuration_json"] = redact_object(changes["configuration_json"])
        return await self.TemplateRepository.update(template_uid, changes), None

    @injectable
    @handle_service_errors
    async def delete_owned(
        self, owner_id: int, template_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[bool]:
        if await self.TemplateRepository.get_owned(owner_id, template_uid) is None:
            return None, TemplateNotFoundError()
        return await self.TemplateRepository.delete(template_uid), None


@Repositories(EventClaimRepository, ExecutionRepository)
class IdempotencyService(Service):
    EventClaimRepository: EventClaimRepository
    ExecutionRepository: ExecutionRepository

    @injectable
    @handle_service_errors
    async def claim_event(
        self,
        automation_id: int,
        automation_version_id: int,
        mode: ExecutionMode,
        trigger_id: str,
        trigger_type: TriggerType,
        event_key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[AutomationExecutionRead]:
        dedupe_key = build_event_key(
            mode, automation_id, automation_version_id, trigger_id, event_key
        )
        claim_payload = AutomationEventClaimCreate(
            automation_id=automation_id,
            automation_version_id=automation_version_id,
            trigger_id=trigger_id,
            event_key=dedupe_key,
            claimed_at=datetime.now(timezone.utc),
        )
        execution_payload = AutomationExecutionCreate(
            automation_id=automation_id,
            automation_version_id=automation_version_id,
            mode=mode,
            trigger_id=trigger_id,
            trigger_type=trigger_type,
            event_id=uuid4().hex,
            dedupe_key=dedupe_key,
        )
        transactional_claim = getattr(
            type(self.EventClaimRepository), "claim_with_execution", None
        )
        if transactional_claim is not None:
            outcome, execution = await self.EventClaimRepository.claim_with_execution(
                claim_payload, execution_payload
            )
            if not outcome.created or execution is None:
                return None, DuplicateEventError()
            return execution, None

        outcome = await self.EventClaimRepository.claim(claim_payload)
        if not outcome.created:
            return None, DuplicateEventError()
        execution = await self.ExecutionRepository.create(execution_payload)
        await self.EventClaimRepository.update(
            outcome.claim.uid,
            {"status": "enqueued", "execution_id": execution.id},
        )
        return execution, None


__all__ = ["AutomationService", "ExecutionService", "IdempotencyService", "TemplateService"]
