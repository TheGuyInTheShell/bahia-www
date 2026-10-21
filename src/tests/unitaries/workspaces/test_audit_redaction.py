"""Auditoría redactada.

La auditoría registra usuario, Actor, sesión, workspace, operación,
origen, revisión y resultado. Nunca guarda razonamiento del modelo ni
secretos: los metadatos se redactan antes de persistirse.
"""

from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.audit.schemas import AuditEventRead
from src.modules.workspaces.audit.services import (
    REDACTED_PLACEHOLDER,
    AuditService,
    redact_metadata,
)

WORKSPACE_ID = 7
USER_ID = 1


def build_service() -> AuditService:
    service = AuditService()
    service.AuditRepository = AsyncMock()
    service.AuditRepository.append = AsyncMock(
        return_value=AuditEventRead(
            id=1,
            operation_id=2,
            workspace_id=WORKSPACE_ID,
            session_id=3,
            user_id=USER_ID,
            actor_profile_id=4,
            event_type="message.sent",
            resource_ref="messages/5",
            decision="allowed",
            reason_codes=[],
            metadata_redacted={},
            created_at=None,
        )
    )
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    return service


class TestRedaction:
    def test_secrets_are_replaced_by_a_placeholder(self):
        clean = redact_metadata(
            {
                "api_key": "secreto",
                "authorization": "Bearer abc",
                "password": "hunter2",
                "token": "jwt",
                "secret": "s",
            }
        )

        assert set(clean.values()) == {REDACTED_PLACEHOLDER}
        assert "secreto" not in str(clean)
        assert "hunter2" not in str(clean)

    def test_the_reasoning_of_the_model_is_never_stored(self):
        clean = redact_metadata(
            {
                "chain_of_thought": "primero pienso esto y luego aquello",
                "cot": "razonamiento",
                "system_prompt": "instrucciones ocultas",
                "prompt": "contenido del prompt",
            }
        )

        assert set(clean.values()) == {REDACTED_PLACEHOLDER}
        assert "pienso" not in str(clean)

    def test_nested_metadata_is_redacted_too(self):
        clean = redact_metadata({"outer": {"api_key": "secreto", "safe": "valor"}})

        assert clean["outer"]["api_key"] == REDACTED_PLACEHOLDER
        assert clean["outer"]["safe"] == "valor"

    def test_ordinary_metadata_survives(self):
        clean = redact_metadata({"path": "reports/daily.md", "commit": "abc123"})

        assert clean == {"path": "reports/daily.md", "commit": "abc123"}


class TestAuditRecords:
    @pytest.mark.asyncio
    async def test_the_event_carries_the_identity_and_the_outcome(self):
        service = build_service()

        result, error = await service.record(
            user_id=USER_ID,
            event_type="message.sent",
            resource_ref="messages/5",
            decision="allowed",
            reason_codes=["sent"],
            metadata={"path": "a.md", "api_key": "secreto"},
            operation_id=2,
            workspace_id=WORKSPACE_ID,
            session_id=3,
            actor_profile_id=4,
            db=AsyncMock(),
        )

        assert error is None
        assert result.user_id == USER_ID
        assert result.actor_profile_id == 4
        assert result.session_id == 3
        assert result.workspace_id == WORKSPACE_ID
        assert result.operation_id == 2
        assert result.event_type == "message.sent"
        assert result.decision == "allowed"

    @pytest.mark.asyncio
    async def test_the_metadata_is_redacted_before_it_is_stored(self):
        service = build_service()

        await service.record(
            user_id=USER_ID,
            event_type="message.sent",
            metadata={"api_key": "secreto"},
            db=AsyncMock(),
        )

        stored = service.AuditRepository.append.await_args.kwargs
        assert stored["metadata"]["api_key"] == REDACTED_PLACEHOLDER
        assert "secreto" not in str(stored["metadata"])

    @pytest.mark.asyncio
    async def test_listing_requires_membership(self):
        from src.modules.workspaces.exceptions import CapabilityDeniedError

        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.list_events(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.AuditRepository.list_events.assert_not_called()
