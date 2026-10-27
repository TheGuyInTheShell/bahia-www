from alembic.config import Config
from alembic.script import ScriptDirectory
from pathlib import Path


def test_alembic_has_one_environment_and_one_revision_chain():
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)

    assert config.get_section("workspaces") is None
    assert config.get_section("knowledge") is None
    root = Path(__file__).resolve().parents[2]
    assert not (root / "core/migrations_workspaces").exists()
    assert not (root / "core/migrations_knowledge").exists()
    assert len(scripts.get_heads()) == 1


def test_initial_migration_is_a_single_clean_schema_revision():
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    revisions = list(scripts.walk_revisions())

    assert len(revisions) == 1
    assert revisions[0].down_revision is None
