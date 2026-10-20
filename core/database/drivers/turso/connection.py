from pathlib import Path
from types import ModuleType

from sqlalchemy import event

from core.config.settings import BASE_DIR, settings


class TursoConnectionAdapter:
    """Fill the small DB-API surface SQLAlchemy's SQLite dialect assumes."""

    _optional_sqlite_functions = frozenset({"regexp", "floor"})

    def __init__(self, connection) -> None:
        self._connection = connection

    def create_function(
        self,
        name: str,
        num_params: int,
        function,
        *,
        deterministic: bool = False,
    ) -> None:
        create_function = getattr(self._connection, "create_function", None)
        if create_function is None and name in self._optional_sqlite_functions:
            return
        if create_function is None:
            raise NotImplementedError(
                f"Turso DB-API does not support registering SQL function {name!r}"
            )
        create_function(
            name,
            num_params,
            function,
            deterministic=deterministic,
        )

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def resolve_database_path(path: str | Path | None = None) -> Path:
    database_path = Path(path or settings.TURSO_DB_PATH).expanduser()
    if not database_path.is_absolute():
        database_path = BASE_DIR / database_path
    return database_path.resolve()


def load_turso_dbapi() -> ModuleType:
    try:
        import turso
    except ImportError as exc:
        raise RuntimeError(
            "DB_DRIVER=turso requires pyturso. Install the backend dependencies."
        ) from exc
    return turso


def connect_turso(dbapi: ModuleType, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    return TursoConnectionAdapter(dbapi.connect(str(path)))


def enable_foreign_keys(connection, _record: object) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def configure_sqlite_engine(engine) -> None:
    event.listen(engine, "connect", enable_foreign_keys)
