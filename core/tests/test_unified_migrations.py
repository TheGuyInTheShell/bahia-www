import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

MULTI_ACTOR_REVISION = "5f2a9c8e1b47"
PREVIOUS_REVISION = "9f3c2b7a1d4e"


def test_alembic_has_one_environment_and_one_revision_chain():
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)

    assert config.get_section("workspaces") is None
    assert config.get_section("knowledge") is None
    root = Path(__file__).resolve().parents[2]
    assert not (root / "core/migrations_workspaces").exists()
    assert not (root / "core/migrations_knowledge").exists()
    assert len(scripts.get_heads()) == 1


def test_the_revision_chain_is_ordered_and_ends_at_the_multi_actor_revision():
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    revisions = list(reversed(list(scripts.walk_revisions())))

    # El revision base es el esquema canonico limpio; cada migracion
    # siguiente aplica un ajuste al modelo y el head es el multi-Actor.
    assert revisions[0].down_revision is None
    assert revisions[-1].revision == MULTI_ACTOR_REVISION
    assert revisions[-1].down_revision == PREVIOUS_REVISION
    for previous, current in zip(revisions, revisions[1:]):
        assert current.down_revision == previous.revision


def test_the_multi_actor_upgrade_preserves_an_existing_actor(tmp_path, monkeypatch):
    """El upgrade retira la unicidad sin perder perfiles ni ids existentes."""
    from core.config.settings import settings

    database_path = tmp_path / "migration.db"
    monkeypatch.setattr(settings, "DB_DRIVER", "turso")
    monkeypatch.setattr(settings, "TURSO_DB_PATH", database_path)

    config = Config("alembic.ini")
    command.upgrade(config, PREVIOUS_REVISION)

    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            insert into actor_profiles (
                workspace_id, user_id, title, knowledge_description,
                entry_requirements, uid, created_at, updated_at, is_deleted
            ) values (7, 1, 'Analista', 'Contexto', '', 'uid-existing',
                      '2026-11-03 00:00:00', '2026-11-03 00:00:00', 0)
            """
        )
        existing_id = connection.execute(
            "select id from actor_profiles"
        ).fetchone()[0]

    command.upgrade(config, MULTI_ACTOR_REVISION)

    with sqlite3.connect(database_path) as connection:
        assert connection.execute(
            "select id, title from actor_profiles"
        ).fetchall() == [(existing_id, "Analista")]
        assert connection.execute("select version_num from alembic_version").fetchone()[
            0
        ] == MULTI_ACTOR_REVISION

        connection.execute(
            """
            insert into actor_profiles (
                workspace_id, user_id, title, knowledge_description,
                entry_requirements, uid, created_at, updated_at, is_deleted
            ) values (7, 1, 'Revisor', 'Otro contexto', '', 'uid-new',
                      '2026-11-03 00:00:00', '2026-11-03 00:00:00', 0)
            """
        )
        assert connection.execute(
            "select count(*) from actor_profiles"
        ).fetchone()[0] == 2
