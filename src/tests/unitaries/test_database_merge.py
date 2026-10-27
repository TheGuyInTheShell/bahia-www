import sqlite3

import pytest

from scripts.merge_local_databases import copy_database


def create_db(path, rows=()):
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        connection.executemany("INSERT INTO records VALUES (?, ?)", rows)


def test_copy_preserves_rows_and_source(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    create_db(source, [(7, "preserve id")])
    create_db(target)

    copy_database(source, target)

    with sqlite3.connect(target) as connection:
        assert connection.execute("SELECT id, value FROM records").fetchall() == [(7, "preserve id")]
    with sqlite3.connect(source) as connection:
        assert connection.execute("SELECT id, value FROM records").fetchall() == [(7, "preserve id")]


def test_copy_rejects_nonempty_target_without_partial_changes(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    create_db(source, [(2, "new")])
    create_db(target, [(1, "existing")])

    with pytest.raises(ValueError, match="non-empty"):
        copy_database(source, target)

    with sqlite3.connect(target) as connection:
        assert connection.execute("SELECT id, value FROM records").fetchall() == [(1, "existing")]


def test_copy_rejects_incompatible_schema(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    create_db(source, [(1, "source")])
    with sqlite3.connect(target) as connection:
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, other TEXT)")

    with pytest.raises(ValueError, match="schema"):
        copy_database(source, target)


def test_copy_rejects_columns_with_different_constraints(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    create_db(source, [(1, "source")])
    with sqlite3.connect(target) as connection:
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value BLOB)")

    with pytest.raises(ValueError, match="schema"):
        copy_database(source, target)


def test_copy_accepts_same_columns_in_a_different_order(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE records (value TEXT NOT NULL, id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO records VALUES ('ordered', 9)")
    create_db(target)

    copy_database(source, target)

    with sqlite3.connect(target) as connection:
        assert connection.execute("SELECT id, value FROM records").fetchall() == [(9, "ordered")]
