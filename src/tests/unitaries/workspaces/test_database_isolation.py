"""Identity, Workspace and Knowledge models share one database registry."""

from pathlib import Path

import pytest

from core.config.settings import settings
from core.database import BaseAsync, VanillaBaseAsync, engineAsync, engineSync, get_async_db
from core.database.models_registry import import_models

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module", autouse=True)
def registered_models():
    """Registra los modelos para que los metadata tengan sus tablas."""
    import_models()


def test_workspace_tables_live_in_the_shared_registry():
    tables = set(VanillaBaseAsync.metadata.tables)
    for expected in (
        "workspaces",
        "workspace_memberships",
        "actor_profiles",
        "invitations",
        "chat_sessions",
        "messages",
        "operations",
        "audit_events",
        "document_refs",
        "embeddings",
    ):
        assert expected in tables


def test_legacy_base_async_shares_the_canonical_metadata():
    assert BaseAsync.metadata is VanillaBaseAsync.metadata


def test_knowledge_tables_live_in_the_shared_registry():
    tables = set(VanillaBaseAsync.metadata.tables)
    for expected in (
        "knowledge_areas",
        "knowledge_document_refs",
        "knowledge_relations",
        "knowledge_embeddings",
    ):
        assert expected in tables


def test_async_and_scheduler_engines_point_to_the_same_database():
    assert engineAsync.url.set(drivername="shared") == engineSync.url.set(
        drivername="shared"
    )


def test_only_one_async_dependency_is_exported():
    import core.database as database

    assert database.get_async_db is get_async_db
    assert not hasattr(database, "get_async_workspaces_db")
    assert not hasattr(database, "get_async_knowledge_db")


def test_local_database_lives_under_backend_data():
    from core.database.drivers.turso.connection import resolve_database_path

    assert resolve_database_path(settings.TURSO_DB_PATH).parent == ROOT / "data"


def test_local_databases_are_ignored_by_git():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    patterns = {line.strip() for line in ignored}
    assert "/data/*.db" in patterns
    assert "/data/*.db-wal" in patterns
    assert "/data/*.db-shm" in patterns
