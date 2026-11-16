"""
Shared fixtures for unitary tests.
"""

import pytest
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from src.modules.roles.models import Role
from src.modules.users.models import User


@dataclass
class SeedData:
    """Container for mock seed data."""
    role: Any
    user: Any


def create_mock_role(id: int = 1, name: str = "admin") -> MagicMock:
    """Create a mock Role object."""
    role = MagicMock(spec=Role)
    role.id = id
    role.uid = f"role-uid-{id}"
    role.name = name
    role.description = f"{name} role"
    role.level = id
    role.disabled = False
    role.deleted_at = None
    role.is_deleted = False
    return role


def create_mock_user(
    id: int = 1,
    username: str = "testuser",
    full_name: str = "Test User",
    role_id: int = 1,
) -> MagicMock:
    """Create a mock User object."""
    user = MagicMock(spec=User)
    user.id = id
    user.uid = f"user-uid-{id}"
    user.username = username
    user.full_name = full_name
    user.email = f"{username}@example.com"
    user.role_ref = role_id
    user.role = create_mock_role(id=role_id)
    user.password = "hashed_password"
    user.otp_secret = None
    user.otp_enabled = False
    user.deleted_at = None
    user.is_deleted = False
    return user


@pytest.fixture
def seed_data() -> SeedData:
    """Create mock seed data for tests."""
    return SeedData(
        role=create_mock_role(),
        user=create_mock_user(),
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Create a mock async database session."""
    db = AsyncMock()
    db.execute = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.refresh = AsyncMock()
    db.close = AsyncMock()
    return db


@pytest.fixture
def debug_messages():
    """Captura los mensajes de loguru emitidos durante la prueba."""
    from loguru import logger

    captured: list[str] = []
    handler_id = logger.add(
        lambda message: captured.append(message.record["message"]),
        level="DEBUG",
        format="{message}",
    )
    try:
        yield captured
    finally:
        logger.remove(handler_id)


@pytest.fixture
def trace_events(monkeypatch):
    """Captura los eventos de traza efímeros publicados por el flujo."""
    from core.config.settings import settings
    from core.lib.debug import session_trace

    captured: list[dict] = []
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    monkeypatch.setattr(
        session_trace,
        "_publish",
        lambda payload: captured.append(payload["data"]),
    )
    return captured


@pytest.fixture
def trace_run(trace_events):
    """Ejecuta el test dentro de un contexto de traza ligado a un run."""
    import uuid

    from core.lib.debug import session_trace

    token = session_trace.bind_test_trace(1, str(uuid.uuid4()))
    try:
        yield trace_events
    finally:
        session_trace.reset_test_trace(token)


@pytest.fixture(autouse=True)
def clean_registry():
    """Ensure Shield registry is fresh for every test."""
    from core.security.shield.registry import permission_registry
    permission_registry.clear()
    yield
    permission_registry.clear()
