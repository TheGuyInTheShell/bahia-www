from sqlalchemy import MetaData, func, literal, text
from core.config.settings import settings


def to_tsvector_ix(*columns):

    s = " || ' ' || ".join(columns)

    return func.to_tsvector(literal("english"), text(s))


driver = settings.DB_DRIVER.strip().casefold()

if driver == "postgres":

    from .drivers.postgres.base import (
        BaseAsync,
        BaseSync,
        BasicBaseAsync,
        EntityCRUDMixin,
        RelationBaseAsync,
        VanillaBaseAsync,
    )

    from .drivers.postgres.async_connection import (
        SessionAsync,
        engineAsync,
        get_async_db,
        ping_database,
    )

    from .drivers.postgres.sync_connection import engineSync, get_sync_db, SessionSync

elif driver == "turso":
    from .drivers.postgres.base import (
        BaseAsync,
        BaseSync,
        BasicBaseAsync,
        EntityCRUDMixin,
        RelationBaseAsync,
        VanillaBaseAsync,
    )

    from .drivers.turso.async_connection import (
        SessionAsync,
        engineAsync,
        get_async_db,
        ping_database,
    )

    from .drivers.turso.sync_connection import engineSync, get_sync_db, SessionSync

else:
    raise ValueError(f"Unsupported DB_DRIVER: {settings.DB_DRIVER!r}")
