"""Aislamiento de las tres bases: identidad, workspaces y knowledge.

Las tres stores se guardan en bases separadas, con metadata, credenciales y
sesiones propias. Compartir una tabla entre dos de ellas rompería el
aislamiento de permisos que el spec exige.
"""

from pathlib import Path

import pytest

from core.config.settings import settings
from core.database import (
    KnowledgeBaseAsync,
    VanillaBaseAsync,
    WorkspacesBaseAsync,
    engineAsync,
    engineKnowledgeAsync,
    engineWorkspacesAsync,
    get_async_db,
    get_async_knowledge_db,
    get_async_workspaces_db,
)
from core.database.models_registry import import_models

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module", autouse=True)
def registered_models():
    """Registra los modelos para que los metadata tengan sus tablas."""
    import_models()


def test_registries_use_distinct_metadata():
    assert VanillaBaseAsync.metadata is not WorkspacesBaseAsync.metadata
    assert WorkspacesBaseAsync.metadata is not KnowledgeBaseAsync.metadata
    assert VanillaBaseAsync.metadata is not KnowledgeBaseAsync.metadata


def test_no_table_is_shared_between_registries():
    identity = set(VanillaBaseAsync.metadata.tables)
    workspaces = set(WorkspacesBaseAsync.metadata.tables)
    knowledge = set(KnowledgeBaseAsync.metadata.tables)

    assert identity & workspaces == set()
    assert identity & knowledge == set()
    assert workspaces & knowledge == set()


def test_workspace_tables_live_in_the_workspace_registry():
    tables = set(WorkspacesBaseAsync.metadata.tables)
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


def test_knowledge_tables_live_in_the_knowledge_registry():
    tables = set(KnowledgeBaseAsync.metadata.tables)
    for expected in (
        "knowledge_areas",
        "knowledge_document_refs",
        "knowledge_relations",
        "knowledge_embeddings",
    ):
        assert expected in tables


def test_engines_point_to_different_databases():
    urls = {
        str(engineAsync.url),
        str(engineWorkspacesAsync.url),
        str(engineKnowledgeAsync.url),
    }
    assert len(urls) == 3


def test_session_dependencies_are_distinct():
    assert get_async_db is not get_async_workspaces_db
    assert get_async_workspaces_db is not get_async_knowledge_db
    assert get_async_db is not get_async_knowledge_db


def test_local_databases_live_under_backend_data():
    from core.database.drivers.turso.connection import resolve_database_path

    for path in (
        settings.TURSO_DB_PATH,
        settings.WORKSPACES_DB_PATH,
        settings.KNOWLEDGE_DB_PATH,
    ):
        assert resolve_database_path(path).parent == ROOT / "data"


def test_local_databases_are_ignored_by_git():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    patterns = {line.strip() for line in ignored}
    assert "/data/*.db" in patterns
    assert "/data/*.db-wal" in patterns
    assert "/data/*.db-shm" in patterns
