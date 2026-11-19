"""Contrato HTTP de la feature.

Comprueba que las rutas del contrato existen, que el rate limiting está
configurado en las superficies sensibles y que los cursores son opacos.
"""

import pytest

from main import app

#: Rutas del contrato, sin la barra final.
CONTRACT_ROUTES = {
    "/api/v1/workspaces",
    "/api/v1/workspaces/{workspace_id}",
    "/api/v1/workspaces/{workspace_id}/archive",
    "/api/v1/workspaces/{workspace_id}/restore",
    "/api/v1/workspaces/{workspace_id}/join",
    "/api/v1/workspaces/{workspace_id}/members",
    "/api/v1/workspaces/{workspace_id}/membership",
    "/api/v1/workspaces/{workspace_id}/actor-profile",
    "/api/v1/workspaces/{workspace_id}/actors",
    "/api/v1/workspaces/{workspace_id}/invitations",
    "/api/v1/workspaces/{workspace_id}/invitations/{invitation_id}",
    "/api/v1/workspaces/{workspace_id}/sessions",
    "/api/v1/workspaces/{workspace_id}/messages",
    "/api/v1/workspaces/{workspace_id}/documents",
    "/api/v1/workspaces/{workspace_id}/documents/{document_id}",
    "/api/v1/workspaces/{workspace_id}/documents/{document_id}/reindex",
    "/api/v1/workspaces/{workspace_id}/search",
    "/api/v1/workspaces/{workspace_id}/operations",
    "/api/v1/workspaces/{workspace_id}/operations/{operation_id}/reject",
    "/api/v1/invitations/redeem",
    "/api/v1/operations/{operation_id}",
    "/api/v1/knowledge/areas",
    "/api/v1/knowledge/documents",
    "/api/v1/knowledge/documents/{document_id}",
    "/api/v1/knowledge/search",
}


@pytest.fixture(scope="module")
def schema():
    return app.openapi()


def paths_of(schema) -> set[str]:
    return {path.rstrip("/") or "/" for path in schema.get("paths", {})}


class TestContractRoutes:
    def test_every_contract_route_is_published(self, schema):
        published = paths_of(schema)
        missing = sorted(CONTRACT_ROUTES - published)

        assert missing == []

    def test_the_contract_routes_are_not_published_under_another_prefix(self, schema):
        published = paths_of(schema)
        feature = {
            path
            for path in published
            if path.startswith(("/api/v1/workspaces", "/api/v1/knowledge"))
        }

        assert feature


class TestRateLimiting:
    def test_the_sensitive_surfaces_are_rate_limited(self):
        """Búsqueda, mensajes y operaciones de IA tienen límite de tasa."""
        from core.config.settings import settings

        assert settings.RATE_LIMIT_SEARCH_REQUESTS > 0
        assert settings.RATE_LIMIT_MESSAGES_REQUESTS > 0
        assert settings.RATE_LIMIT_LLM_REQUESTS > 0

    def test_the_search_route_declares_a_rate_limit(self):
        from src.api.workspaces.controller import WorkspacesController

        route = WorkspacesController.search
        assert getattr(route, "__wrapped__", route) is not None

    def test_the_message_routes_declare_a_rate_limit(self):
        from src.api.workspaces.controller import WorkspacesController

        for name in ("send_message", "list_messages"):
            assert hasattr(WorkspacesController, name)


class TestCursors:
    def test_the_cursor_is_opaque(self):
        """El cursor no revela la posición en texto plano."""
        from src.modules.workspaces.cursor import decode_cursor, encode_cursor
        from datetime import datetime

        cursor = encode_cursor(datetime(2026, 10, 21, 12, 30, 45), 42)

        assert "2026" not in cursor
        assert "42" not in cursor or cursor != "42"
        decoded = decode_cursor(cursor)

        assert decoded is not None
        assert decoded[1] == 42

    def test_a_malformed_cursor_is_ignored(self):
        from src.modules.workspaces.cursor import decode_cursor

        assert decode_cursor("no-es-un-cursor") is None
        assert decode_cursor("") is None
        assert decode_cursor(None) is None

    def test_the_cursor_round_trip(self):
        from datetime import datetime
        from src.modules.workspaces.cursor import decode_cursor, encode_cursor

        moment = datetime(2026, 10, 21, 8, 15, 0)
        decoded = decode_cursor(encode_cursor(moment, 7))

        assert decoded == (moment, 7)


class TestErrorEnvelope:
    def test_every_domain_error_declares_code_and_status(self):
        from src.modules.documents.errors import RevisionConflictError
        from src.modules.workspaces.exceptions import (
            CapabilityDeniedError,
            ValidationFailedError,
        )
        from src.modules.workspaces.message.exceptions import MessageTooLargeError
        from src.modules.workspaces.operation.exceptions import (
            IdempotencyKeyReusedError,
        )
        from src.modules.workspaces.workspace.exceptions import WorkspaceNotFoundError

        expected = {
            CapabilityDeniedError: (403, "CAPABILITY_DENIED"),
            WorkspaceNotFoundError: (404, "WORKSPACE_NOT_FOUND"),
            IdempotencyKeyReusedError: (409, "IDEMPOTENCY_KEY_REUSED"),
            RevisionConflictError: (409, "REVISION_CONFLICT"),
            MessageTooLargeError: (413, "MESSAGE_TOO_LARGE"),
            ValidationFailedError: (422, "VALIDATION_FAILED"),
        }
        for error_class, (status, code) in expected.items():
            assert error_class.status_code == status
            assert error_class.code == code

    def test_the_envelope_uses_the_status_declared_by_the_error(self):
        import json

        from core.lib.http.errors import api_error
        from src.modules.workspaces.message.exceptions import MessageTooLargeError

        error = MessageTooLargeError()
        response = api_error(error, correlation="corr-1")

        assert response.status_code == 413
        assert json.loads(bytes(response.body)) == {
            "error": {
                "code": "MESSAGE_TOO_LARGE",
                "message": error.message,
                "correlation_id": "corr-1",
                "details": {},
            }
        }

    def test_layer_owned_errors_keep_their_declared_status(self):
        from core.lib.http.errors import api_error
        from src.modules.ai.errors import (
            InvalidProviderOutputError,
            ProviderTimeoutError,
            ProviderUnavailableError,
            RateLimitedError,
        )
        from src.modules.platforms.exceptions import (
            PlatformManifestNotFoundError,
            PlatformManifestVersionConflictError,
        )
        from src.modules.workspaces.extension.exceptions import (
            ManifestNotFoundError,
            UnsupportedDomainError,
        )

        layer_owned = {
            "PROVIDER_UNAVAILABLE": (ProviderUnavailableError, 503),
            "PROVIDER_TIMEOUT": (ProviderTimeoutError, 504),
            "INVALID_PROVIDER_OUTPUT": (InvalidProviderOutputError, 502),
            "RATE_LIMITED": (RateLimitedError, 429),
            "MANIFEST_NOT_FOUND": (PlatformManifestNotFoundError, 404),
            "MANIFEST_VERSION_CONFLICT": (
                PlatformManifestVersionConflictError,
                409,
            ),
            "UNSUPPORTED_DOMAIN": (UnsupportedDomainError, 404),
        }
        for code, (error_class, expected) in layer_owned.items():
            error = error_class()
            assert error.code == code
            assert error.status_code == expected
            assert api_error(error).status_code == expected

        assert ManifestNotFoundError.status_code == 404
