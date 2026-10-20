"""Repositories del dominio automations; los ORM nunca salen de aquí."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import cast
from uuid import UUID

from fastapi import Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from core.database import get_async_db
from core.database.exceptions import DatabaseIntegrityError
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository
from src.addons.automations.domain.models import (
    Automation as AutomationModel,
    AutomationEventClaim as AutomationEventClaimModel,
    AutomationExecution as AutomationExecutionModel,
    AutomationMember as AutomationMemberModel,
    AutomationTemplate as AutomationTemplateModel,
    AutomationVersion as AutomationVersionModel,
    NodeExecution as NodeExecutionModel,
)
from src.addons.automations.domain.schemas import (
    AutomationCreate,
    AutomationEventClaimCreate,
    AutomationEventClaimRead,
    AutomationExecutionCreate,
    AutomationExecutionRead,
    AutomationMemberCreate,
    AutomationMemberRead,
    AutomationRead,
    AutomationStatus,
    AutomationTemplateCreate,
    AutomationTemplateRead,
    AutomationVersionCreate,
    AutomationVersionRead,
    AutomationUpdate,
    EventClaimResult,
    EventClaimStatus,
    ExecutionRecoveryRead,
    NodeExecutionCreate,
    NodeExecutionRead,
)
from src.addons.automations.domain.types import (
    AccessLevel,
    ErrorType,
    ExecutionMode,
    ExecutionStatus,
    NodeStatus,
    NodeType,
    TriggerType,
    VersionState,
)


def _uid(value: str) -> UUID:
    return UUID(value)


class AutomationRepository(Repository):
    @injectable
    async def create(
        self, payload: AutomationCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationRead:
        row = AutomationModel(
            owner_id=payload.owner_id,
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
            status="draft",
            is_live_enabled=False,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_by_uid(
        self, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationRead | None:
        row = await self._load(automation_uid, db)
        return self._to_schema(row) if row else None

    @injectable
    async def get_by_id(
        self, automation_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationRead | None:
        result = await db.execute(
            select(AutomationModel).where(
                AutomationModel.id == automation_id,
                AutomationModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def get_owned(
        self, owner_id: int, automation_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationRead | None:
        row = await self._load(automation_uid, db)
        if row is None or row.owner_id != owner_id:
            return None
        return self._to_schema(row)

    @injectable
    async def list_for_owner(
        self, owner_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationRead]:
        result = await db.execute(
            select(AutomationModel)
            .where(
                AutomationModel.owner_id == owner_id,
                AutomationModel.deleted_at.is_(None),
            )
            .order_by(AutomationModel.updated_at.desc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def list_visible_to(
        self, user_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationRead]:
        """Everything this user may open: their own, plus what they were given.

        One query, and it is the query the panel actually wants. The service used
        to ask for the owner's list, then for the memberships, then for each
        shared automation by id inside a loop — so the panel's first request
        cost grew with the number of flows someone was invited to. That loop
        also compared a numeric `automation_id` against a set of **uids**, so it
        never matched and re-appended rows the first query had already returned.

        `or_` over an `EXISTS`-shaped subquery keeps it to one statement and one
        round trip, and it is distinct by construction: a flow the user both owns
        and was invited to is one row of `automations`, so it comes back once.
        """
        shared = (
            select(AutomationMemberModel.automation_id)
            .where(AutomationMemberModel.user_id == user_id)
            .scalar_subquery()
        )
        result = await db.execute(
            select(AutomationModel)
            .where(
                AutomationModel.deleted_at.is_(None),
                or_(
                    AutomationModel.owner_id == user_id,
                    AutomationModel.id.in_(shared),
                ),
            )
            .order_by(AutomationModel.updated_at.desc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def list_live(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationRead]:
        """The published status and the live flag are both set.

        `runtime/intake.py` rebuilds its trigger index from this, so it is the
        only question the live path ever asks the table. `published_version_id`
        is not null-checked here because `enable_live` already refuses without
        one; the caller re-checks anyway.
        """
        result = await db.execute(
            select(AutomationModel).where(
                AutomationModel.deleted_at.is_(None),
                AutomationModel.status == "published",
                AutomationModel.is_live_enabled.is_(True),
            )
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def update(
        self, automation_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> AutomationRead | None:
        row = await self._load(automation_uid, db)
        if row is None:
            return None
        for field in (
            "name", "slug", "description", "is_live_enabled", "status",
            "draft_version_id", "published_version_id",
        ):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def attach_version(
        self,
        automation_uid: UUID,
        version_uid: UUID,
        target: str,
        live_enabled: bool | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationRead | None:
        row = await self._load(automation_uid, db)
        if row is None:
            return None
        version_result = await db.execute(
            select(AutomationVersionModel).where(
                AutomationVersionModel.uid == str(version_uid),
                AutomationVersionModel.automation_id == row.id,
                AutomationVersionModel.deleted_at.is_(None),
            )
        )
        version = version_result.scalar_one_or_none()
        if version is None:
            return None
        if target == "draft":
            row.draft_version_id = version.id
        elif target == "published":
            row.published_version_id = version.id
            row.status = "published"
        else:
            return None
        if live_enabled is not None:
            row.is_live_enabled = live_enabled
        await row.save(db)
        return self._to_schema(row)

    async def _load(self, automation_uid: UUID, db: AsyncSession) -> AutomationModel | None:
        result = await db.execute(
            select(AutomationModel).where(
                AutomationModel.uid == str(automation_uid),
                AutomationModel.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    def _to_schema(self, row: AutomationModel) -> AutomationRead:
        return AutomationRead(
            uid=_uid(row.uid),
            id=row.id,
            owner_id=row.owner_id,
            name=row.name,
            slug=row.slug,
            description=row.description,
            status=cast(AutomationStatus, row.status),
            draft_version_id=row.draft_version_id,
            published_version_id=row.published_version_id,
            is_live_enabled=row.is_live_enabled,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class AutomationVersionRepository(Repository):
    @injectable
    async def create(
        self, payload: AutomationVersionCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationVersionRead:
        row = AutomationVersionModel(
            automation_id=payload.automation_id,
            revision=payload.revision,
            state=payload.state,
            definition_json=payload.definition_json,
            editor_state_json=payload.editor_state_json,
            checksum=payload.checksum,
            created_by=payload.created_by,
            published_at=payload.published_at,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_by_id(
        self, version_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationVersionRead | None:
        result = await db.execute(
            select(AutomationVersionModel).where(
                AutomationVersionModel.id == version_id,
                AutomationVersionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def get_by_uid(
        self, version_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationVersionRead | None:
        result = await db.execute(
            select(AutomationVersionModel).where(
                AutomationVersionModel.uid == str(version_uid),
                AutomationVersionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def get_by_revision(
        self, automation_id: int, revision: int, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationVersionRead | None:
        result = await db.execute(
            select(AutomationVersionModel).where(
                AutomationVersionModel.automation_id == automation_id,
                AutomationVersionModel.revision == revision,
                AutomationVersionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def list_for_automation(
        self, automation_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationVersionRead]:
        result = await db.execute(
            select(AutomationVersionModel)
            .where(
                AutomationVersionModel.automation_id == automation_id,
                AutomationVersionModel.deleted_at.is_(None),
            )
            .order_by(AutomationVersionModel.revision.desc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def update_draft(
        self, version_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> AutomationVersionRead | None:
        result = await db.execute(
            select(AutomationVersionModel).where(
                AutomationVersionModel.uid == str(version_uid),
                AutomationVersionModel.state == "draft",
                AutomationVersionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        for field in ("definition_json", "editor_state_json", "checksum"):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row: AutomationVersionModel) -> AutomationVersionRead:
        return AutomationVersionRead(
            uid=_uid(row.uid),
            automation_id=row.automation_id,
            revision=row.revision,
            state=cast(VersionState, row.state),
            definition_json=row.definition_json,
            editor_state_json=row.editor_state_json,
            checksum=row.checksum,
            created_by=row.created_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
            published_at=row.published_at,
        )


class ExecutionRepository(Repository):
    @injectable
    async def create(
        self, payload: AutomationExecutionCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead:
        row = AutomationExecutionModel(
            automation_id=payload.automation_id,
            automation_version_id=payload.automation_version_id,
            mode=payload.mode,
            trigger_id=payload.trigger_id,
            trigger_type=payload.trigger_type,
            event_id=payload.event_id,
            dedupe_key=payload.dedupe_key,
            status=payload.status,
            error_type=payload.error_type,
            error_message=payload.error_message,
            started_at=payload.started_at,
            finished_at=payload.finished_at,
            lock_expires_at=payload.lock_expires_at,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_by_uid(
        self, execution_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead | None:
        result = await db.execute(
            select(AutomationExecutionModel).where(
                AutomationExecutionModel.uid == str(execution_uid),
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def get_by_id(
        self, execution_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead | None:
        result = await db.execute(
            select(AutomationExecutionModel).where(
                AutomationExecutionModel.id == execution_id,
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def claim(
        self,
        execution_uid: UUID,
        lease_seconds: int = 300,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationExecutionRead | None:
        """Atomically claim queued work or an expired lease."""
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(AutomationExecutionModel)
            .where(
                AutomationExecutionModel.uid == str(execution_uid),
                AutomationExecutionModel.deleted_at.is_(None),
            )
            .with_for_update(skip_locked=True)
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        expired = row.lock_expires_at is None or row.lock_expires_at <= now
        if row.status not in ("queued", "running", "waiting"):
            return None
        if row.status != "queued" and not expired:
            return None
        row.status = "running"
        row.started_at = row.started_at or now
        row.lock_expires_at = now + timedelta(seconds=lease_seconds)
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_owned(
        self, owner_id: int, execution_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead | None:
        result = await db.execute(
            select(AutomationExecutionModel)
            .join(AutomationModel, AutomationModel.id == AutomationExecutionModel.automation_id)
            .where(
                AutomationExecutionModel.uid == str(execution_uid),
                AutomationModel.owner_id == owner_id,
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def list_for_automation(
        self,
        automation_id: int,
        limit: int = 100,
        mode: ExecutionMode | None = None,
        status: ExecutionStatus | None = None,
        error_type: ErrorType | None = None,
        created_after: datetime | None = None,
        before_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[AutomationExecutionRead]:
        """Filtered, keyset-paginated listing.

        FR-031: the client may not assume the whole history fits in one response.
        The keyset is `id` (monotonic) rather than `created_at` so a same-second
        batch cannot make the cursor skip or repeat a row.
        """
        conditions = [
            AutomationExecutionModel.automation_id == automation_id,
            AutomationExecutionModel.deleted_at.is_(None),
        ]
        if mode is not None:
            conditions.append(AutomationExecutionModel.mode == mode)
        if status is not None:
            conditions.append(AutomationExecutionModel.status == status)
        if error_type is not None:
            conditions.append(AutomationExecutionModel.error_type == error_type)
        if created_after is not None:
            conditions.append(AutomationExecutionModel.created_at >= created_after)
        if before_id is not None:
            conditions.append(AutomationExecutionModel.id < before_id)
        result = await db.execute(
            select(AutomationExecutionModel)
            .where(*conditions)
            .order_by(AutomationExecutionModel.id.desc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def get_by_dedupe(
        self, dedupe_key: str, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead | None:
        result = await db.execute(
            select(AutomationExecutionModel).where(
                AutomationExecutionModel.dedupe_key == dedupe_key,
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def update(
        self, execution_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> AutomationExecutionRead | None:
        result = await db.execute(
            select(AutomationExecutionModel).where(
                AutomationExecutionModel.uid == str(execution_uid),
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        for field in (
            "status", "error_type", "error_message", "started_at",
            "finished_at", "lock_expires_at",
        ):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def purge_finished_before(
        self, cutoff: datetime, db: AsyncSession = Depends(get_async_db)
    ) -> int:
        """Soft-deletes finished runs older than `cutoff`. Returns the row count.

        Retention is a data concern, so it lives here rather than in a service or
        a sweep script that would have to reach around the layering.
        """
        terminal = ("completed", "completed_with_errors", "failed", "cancelled")
        result = await db.execute(
            select(AutomationExecutionModel).where(
                AutomationExecutionModel.status.in_(terminal),
                AutomationExecutionModel.updated_at < cutoff,
                AutomationExecutionModel.deleted_at.is_(None),
            )
        )
        rows = result.scalars().all()
        for row in rows:
            row.deleted_at = cutoff
            row.is_deleted = True
        return len(rows)

    @injectable
    async def list_recoverable(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> list[ExecutionRecoveryRead]:
        result = await db.execute(
            select(AutomationExecutionModel)
            .where(
                AutomationExecutionModel.status.in_(("queued", "running", "waiting")),
                AutomationExecutionModel.deleted_at.is_(None),
            )
            .order_by(AutomationExecutionModel.updated_at.asc())
        )
        return [self._to_recovery_schema(row) for row in result.scalars().all()]

    def _to_schema(self, row: AutomationExecutionModel) -> AutomationExecutionRead:
        return AutomationExecutionRead(
            uid=_uid(row.uid),
            id=row.id,
            cursor_id=row.id,
            automation_id=row.automation_id,
            automation_version_id=row.automation_version_id,
            mode=cast(ExecutionMode, row.mode),
            trigger_id=row.trigger_id,
            trigger_type=row.trigger_type,
            event_id=row.event_id,
            dedupe_key=row.dedupe_key,
            status=cast(ExecutionStatus, row.status),
            error_type=cast(ErrorType | None, row.error_type),
            error_message=row.error_message,
            started_at=row.started_at,
            finished_at=row.finished_at,
            lock_expires_at=row.lock_expires_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _to_recovery_schema(self, row: AutomationExecutionModel) -> ExecutionRecoveryRead:
        return ExecutionRecoveryRead(
            execution_id=_uid(row.uid),
            status=cast(ExecutionStatus, row.status),
            mode=cast(ExecutionMode, row.mode),
            updated_at=row.updated_at,
            lock_expires_at=row.lock_expires_at,
        )


class NodeExecutionRepository(Repository):
    @injectable
    async def create(
        self, payload: NodeExecutionCreate, db: AsyncSession = Depends(get_async_db)
    ) -> NodeExecutionRead:
        row = NodeExecutionModel(
            execution_id=payload.execution_id,
            node_id=payload.node_id,
            node_type=payload.node_type,
            status=payload.status,
            attempt=payload.attempt,
            input_json=payload.input_json,
            output_json=payload.output_json,
            selected_ports=list(payload.selected_ports),
            error_type=payload.error_type,
            error_message=payload.error_message,
            started_at=payload.started_at,
            finished_at=payload.finished_at,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_by_uid(
        self, node_execution_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> NodeExecutionRead | None:
        result = await db.execute(
            select(NodeExecutionModel).where(
                NodeExecutionModel.uid == str(node_execution_uid),
                NodeExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def list_for_execution(
        self,
        execution_id: int,
        limit: int = 500,
        before_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[NodeExecutionRead]:
        conditions = [
            NodeExecutionModel.execution_id == execution_id,
            NodeExecutionModel.deleted_at.is_(None),
        ]
        if before_id is not None:
            conditions.append(NodeExecutionModel.id < before_id)
        result = await db.execute(
            select(NodeExecutionModel)
            .where(*conditions)
            .order_by(NodeExecutionModel.id.asc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def update(
        self, node_execution_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> NodeExecutionRead | None:
        result = await db.execute(
            select(NodeExecutionModel).where(
                NodeExecutionModel.uid == str(node_execution_uid),
                NodeExecutionModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        for field in (
            "status", "attempt", "input_json", "output_json", "error_type",
            "error_message", "started_at", "finished_at",
        ):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row: NodeExecutionModel) -> NodeExecutionRead:
        return NodeExecutionRead(
            uid=_uid(row.uid),
            execution_id=row.execution_id,
            node_id=row.node_id,
            node_type=row.node_type,
            status=cast(NodeStatus, row.status),
            attempt=row.attempt,
            input_json=row.input_json,
            output_json=row.output_json,
            selected_ports=list(row.selected_ports or []),
            error_type=cast(ErrorType | None, row.error_type),
            error_message=row.error_message,
            started_at=row.started_at,
            finished_at=row.finished_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class EventClaimRepository(Repository):
    @injectable
    async def create(
        self, payload: AutomationEventClaimCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationEventClaimRead:
        row = AutomationEventClaimModel(
            automation_id=payload.automation_id,
            automation_version_id=payload.automation_version_id,
            trigger_id=payload.trigger_id,
            event_key=payload.event_key,
            status=payload.status.value,
            claimed_at=payload.claimed_at,
            expires_at=payload.expires_at,
            execution_id=payload.execution_id,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def claim(
        self, payload: AutomationEventClaimCreate, db: AsyncSession = Depends(get_async_db)
    ) -> EventClaimResult:
        try:
            claim = await self.create(payload, db=db)
        except DatabaseIntegrityError:
            existing = await self.get_by_key(
                payload.automation_id,
                payload.automation_version_id,
                payload.trigger_id,
                payload.event_key,
                db=db,
            )
            if existing is None:
                raise
            return EventClaimResult(claim=existing, created=False)
        return EventClaimResult(claim=claim, created=True)

    @injectable
    async def claim_with_execution(
        self,
        claim_payload: AutomationEventClaimCreate,
        execution_payload: AutomationExecutionCreate,
        db: AsyncSession = Depends(get_async_db),
    ) -> tuple[EventClaimResult, AutomationExecutionRead | None]:
        """Atomically claim an event and create its queued execution."""
        claim_row = AutomationEventClaimModel(
            automation_id=claim_payload.automation_id,
            automation_version_id=claim_payload.automation_version_id,
            trigger_id=claim_payload.trigger_id,
            event_key=claim_payload.event_key,
            status=claim_payload.status.value,
            claimed_at=claim_payload.claimed_at,
            expires_at=claim_payload.expires_at,
        )
        execution_row = AutomationExecutionModel(
            automation_id=execution_payload.automation_id,
            automation_version_id=execution_payload.automation_version_id,
            mode=execution_payload.mode,
            trigger_id=execution_payload.trigger_id,
            trigger_type=execution_payload.trigger_type,
            event_id=execution_payload.event_id,
            dedupe_key=execution_payload.dedupe_key,
            status=execution_payload.status,
        )
        db.add(claim_row)
        db.add(execution_row)
        try:
            await db.flush()
            claim_row.execution_id = execution_row.id
            await db.flush()
            await db.commit()
            await db.refresh(claim_row)
            await db.refresh(execution_row)
        except IntegrityError:
            await db.rollback()
            existing = await self.get_by_key(
                claim_payload.automation_id,
                claim_payload.automation_version_id,
                claim_payload.trigger_id,
                claim_payload.event_key,
                db=db,
            )
            if existing is None:
                raise
            return EventClaimResult(claim=existing, created=False), None
        return (
            EventClaimResult(claim=self._to_schema(claim_row), created=True),
            self._execution_to_schema(execution_row),
        )

    @injectable
    async def get_by_key(
        self,
        automation_id: int,
        automation_version_id: int,
        trigger_id: str,
        event_key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> AutomationEventClaimRead | None:
        result = await db.execute(
            select(AutomationEventClaimModel).where(
                AutomationEventClaimModel.automation_id == automation_id,
                AutomationEventClaimModel.automation_version_id == automation_version_id,
                AutomationEventClaimModel.trigger_id == trigger_id,
                AutomationEventClaimModel.event_key == event_key,
                AutomationEventClaimModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def update(
        self, claim_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> AutomationEventClaimRead | None:
        result = await db.execute(
            select(AutomationEventClaimModel).where(
                AutomationEventClaimModel.uid == str(claim_uid),
                AutomationEventClaimModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        for field in ("status", "claimed_at", "expires_at", "execution_id"):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row: AutomationEventClaimModel) -> AutomationEventClaimRead:
        return AutomationEventClaimRead(
            uid=_uid(row.uid),
            automation_id=row.automation_id,
            automation_version_id=row.automation_version_id,
            trigger_id=row.trigger_id,
            event_key=row.event_key,
            status=cast(EventClaimStatus, row.status),
            claimed_at=row.claimed_at,
            expires_at=row.expires_at,
            execution_id=row.execution_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _execution_to_schema(
        self, row: AutomationExecutionModel
    ) -> AutomationExecutionRead:
        return AutomationExecutionRead(
            uid=_uid(row.uid),
            id=row.id,
            automation_id=row.automation_id,
            automation_version_id=row.automation_version_id,
            mode=cast(ExecutionMode, row.mode),
            trigger_id=row.trigger_id,
            trigger_type=row.trigger_type,
            event_id=row.event_id,
            dedupe_key=row.dedupe_key,
            status=cast(ExecutionStatus, row.status),
            error_type=cast(ErrorType | None, row.error_type),
            error_message=row.error_message,
            started_at=row.started_at,
            finished_at=row.finished_at,
            lock_expires_at=row.lock_expires_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class TemplateRepository(Repository):
    @injectable
    async def create(
        self, payload: AutomationTemplateCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationTemplateRead:
        row = AutomationTemplateModel(
            owner_id=payload.owner_id,
            name=payload.name,
            node_type=payload.node_type,
            configuration_json=payload.configuration_json,
            schema_version=payload.schema_version,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_owned(
        self, owner_id: int, template_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationTemplateRead | None:
        result = await db.execute(
            select(AutomationTemplateModel).where(
                AutomationTemplateModel.uid == str(template_uid),
                AutomationTemplateModel.owner_id == owner_id,
                AutomationTemplateModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        return self._to_schema(row) if row else None

    @injectable
    async def list_for_owner(
        self, owner_id: int, limit: int = 100, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationTemplateRead]:
        result = await db.execute(
            select(AutomationTemplateModel)
            .where(
                AutomationTemplateModel.owner_id == owner_id,
                AutomationTemplateModel.deleted_at.is_(None),
            )
            .order_by(AutomationTemplateModel.updated_at.desc())
            .limit(limit)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def update(
        self, template_uid: UUID, changes: dict[str, object], db: AsyncSession = Depends(get_async_db)
    ) -> AutomationTemplateRead | None:
        result = await db.execute(
            select(AutomationTemplateModel).where(
                AutomationTemplateModel.uid == str(template_uid),
                AutomationTemplateModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        for field in ("name", "configuration_json", "schema_version"):
            if field in changes:
                setattr(row, field, changes[field])
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def delete(
        self, template_uid: UUID, db: AsyncSession = Depends(get_async_db)
    ) -> bool:
        result = await db.execute(
            select(AutomationTemplateModel).where(
                AutomationTemplateModel.uid == str(template_uid),
                AutomationTemplateModel.deleted_at.is_(None),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return False
        row.deleted_at = datetime.now(timezone.utc)
        row.is_deleted = True
        await row.save(db)
        return True

    def _to_schema(self, row: AutomationTemplateModel) -> AutomationTemplateRead:
        return AutomationTemplateRead(
            uid=_uid(row.uid),
            owner_id=row.owner_id,
            name=row.name,
            node_type=row.node_type,
            configuration_json=row.configuration_json,
            schema_version=row.schema_version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class AutomationMemberRepository(Repository):
    @injectable
    async def upsert(
        self, payload: AutomationMemberCreate, db: AsyncSession = Depends(get_async_db)
    ) -> AutomationMemberRead:
        existing = await self._row(payload.automation_id, payload.user_id, db)
        if existing is None:
            row = AutomationMemberModel(
                automation_id=payload.automation_id,
                user_id=payload.user_id,
                access_level=payload.access_level,
                invited_by=payload.invited_by,
            )
        else:
            row = existing
            row.access_level = payload.access_level
            if payload.invited_by is not None:
                row.invited_by = payload.invited_by
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_level(
        self, automation_id: int, user_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> AccessLevel | None:
        row = await self._row(automation_id, user_id, db)
        return cast(AccessLevel, row.access_level) if row else None

    @injectable
    async def list_for_automation(
        self, automation_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationMemberRead]:
        result = await db.execute(
            select(AutomationMemberModel)
            .where(
                AutomationMemberModel.automation_id == automation_id,
                AutomationMemberModel.deleted_at.is_(None),
            )
            .order_by(AutomationMemberModel.id)
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def list_for_user(
        self, user_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> list[AutomationMemberRead]:
        result = await db.execute(
            select(AutomationMemberModel).where(
                AutomationMemberModel.user_id == user_id,
                AutomationMemberModel.deleted_at.is_(None),
            )
        )
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def revoke(
        self, automation_id: int, user_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> bool:
        row = await self._row(automation_id, user_id, db)
        if row is None:
            return False
        row.deleted_at = datetime.now(timezone.utc)
        row.is_deleted = True
        await row.save(db)
        return True

    async def _row(
        self, automation_id: int, user_id: int, db: AsyncSession
    ) -> AutomationMemberModel | None:
        result = await db.execute(
            select(AutomationMemberModel).where(
                AutomationMemberModel.automation_id == automation_id,
                AutomationMemberModel.user_id == user_id,
                AutomationMemberModel.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    def _to_schema(self, row: AutomationMemberModel) -> AutomationMemberRead:
        return AutomationMemberRead(
            uid=_uid(row.uid),
            id=row.id,
            automation_id=row.automation_id,
            user_id=row.user_id,
            access_level=cast(AccessLevel, row.access_level),
            invited_by=row.invited_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


__all__ = [
    "AutomationMemberRepository",
    "AutomationRepository",
    "AutomationVersionRepository",
    "EventClaimRepository",
    "ExecutionRepository",
    "NodeExecutionRepository",
    "TemplateRepository",
]
