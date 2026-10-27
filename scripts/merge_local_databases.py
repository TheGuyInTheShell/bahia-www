"""Copy rows from a legacy SQLite store into the unified local database."""

import argparse
import sqlite3
from pathlib import Path


def _quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table_schema(connection: sqlite3.Connection, table: str) -> tuple[dict, list]:
    quoted = _quoted(table)
    columns = {
        row[1]: (row[2].upper(), row[3], row[4], row[5])
        for row in connection.execute(f"PRAGMA table_info({quoted})")
    }
    foreign_keys = sorted(
        (row[2], row[3], row[4], row[5], row[6], row[7])
        for row in connection.execute(f"PRAGMA foreign_key_list({quoted})")
    )
    return columns, foreign_keys


def copy_database(source_path: str | Path, target_path: str | Path) -> None:
    source = Path(source_path).resolve()
    target = Path(target_path).resolve()
    if source == target:
        raise ValueError("source and target must be different files")
    if not source.is_file() or not target.is_file():
        raise FileNotFoundError("source and migrated target database files must exist")

    with sqlite3.connect(source) as source_db, sqlite3.connect(target) as target_db:
        target_db.execute("PRAGMA foreign_keys = OFF")
        tables = [
            row[0]
            for row in source_db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name != 'alembic_version' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        try:
            target_db.execute("BEGIN")
            for table in tables:
                quoted = _quoted(table)
                target_exists = target_db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()
                if target_exists is None:
                    raise ValueError(f"target is missing source table {table!r}")

                source_schema = _table_schema(source_db, table)
                target_schema = _table_schema(target_db, table)
                if source_schema != target_schema:
                    raise ValueError(f"source and target schema differ for table {table!r}")
                if target_db.execute(f"SELECT 1 FROM {quoted} LIMIT 1").fetchone():
                    raise ValueError(f"target table {table!r} is non-empty")

                target_columns = [row[1] for row in target_db.execute(f"PRAGMA table_info({quoted})")]
                columns = ", ".join(_quoted(name) for name in target_columns)
                rows = source_db.execute(f"SELECT {columns} FROM {quoted}").fetchall()
                target_db.executemany(
                    f"INSERT INTO {quoted} ({columns}) VALUES ({', '.join('?' for _ in target_columns)})",
                    rows,
                )

            violations = target_db.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise ValueError(f"foreign-key violations after copy: {violations[:5]}")
            target_db.commit()
        except Exception:
            target_db.rollback()
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--workspaces-source", required=True, type=Path)
    parser.add_argument("--knowledge-source", required=True, type=Path)
    args = parser.parse_args()
    copy_database(args.workspaces_source, args.target)
    copy_database(args.knowledge_source, args.target)


if __name__ == "__main__":
    main()
