import uuid
from datetime import datetime
from typing import Any, List, Literal, Self, Sequence, Union, Optional

from sqlalchemy import (
    TIMESTAMP,
    UUID,
    Boolean,
    Column,
    Integer,
    String,
    Table,
    func,
    select,
    text,
    update,
)

from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from sqlalchemy.exc import SQLAlchemyError, IntegrityError, OperationalError


from sqlalchemy_utils import create_view, get_mapper

from core.config.settings import settings

if settings.DB_DRIVER.strip().casefold() == "postgres":
    from .sync_connection import SessionSync
else:
    from ..turso.sync_connection import SessionSync

from core.database.exceptions import (
    DatabaseError,
    DatabaseConnectionError,
    DatabaseQueryError,
    DatabaseIntegrityError,
    DatabaseDataError,
    DatabaseOperationalError,
    DatabaseProgrammingError,
)

def generate_uuid():

    return str(uuid.uuid4())


def generate_dll_view(tablename: str, is_deleted: str) -> str:

    return f"""

            CREATE OR REPLACE VIEW {tablename}_{'deleted' if is_deleted == 'true' else 'exists'} AS

            SELECT *

            FROM {tablename}

            WHERE is_deleted = {is_deleted};

            """


class VanillaBaseAsync(DeclarativeBase):
    """Single DeclarativeBase — the one shared SQLAlchemy metadata registry."""

    pass


class RelationBaseAsync(VanillaBaseAsync):
    """Base for pivot / metadata tables: no id, uid or soft-delete columns."""

    __abstract__ = True

    @classmethod
    async def count(cls, db: AsyncSession) -> int:
        try:
            query = select(func.count()).select_from(cls)
            result = (await db.execute(query)).scalar()
            return int(result) if result is not None else 0
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    async def save(self, db: AsyncSession, auto_commit: bool = True) -> Self:
        try:
            db.add(self)
            if auto_commit:
                await db.commit()
                await db.refresh(self)
            return self
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except OperationalError as e:
            await db.rollback()
            raise DatabaseOperationalError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def delete_by_specification(
        cls, db: AsyncSession, specification: dict, auto_commit: bool = True
    ):
        try:
            from sqlalchemy import delete as sa_delete

            query = sa_delete(cls).filter_by(**specification)
            result = await db.execute(query)
            if auto_commit:
                await db.commit()
            return result.rowcount
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def find_all(
        cls,
        db: AsyncSession,
        filters: dict = dict(),
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            query = select(cls).filter_by(**filters)
            if options:
                for opt in options:
                    query = query.options(opt)
            result = (await db.execute(query)).scalars().all()
            return list(result)
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    def get_order_by(cls, order_by: str) -> Column | None:
        return cls.__table__.c.get(order_by)

    @classmethod
    async def find_some(
        cls,
        db: AsyncSession,
        pag: int = 1,
        order_by: Optional[str] = None,
        ord: str = "asc",
        filters: dict = {},
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            query = select(cls).filter_by(**filters)

            if order_by:
                order_column = getattr(cls, order_by, None)
                if order_column is not None:
                    if ord == "desc":
                        query = query.order_by(order_column.desc())
                    else:
                        query = query.order_by(order_column.asc())

            if pag <= 0:
                pag = 1
            query = query.limit(10).offset((pag - 1) * 10)

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalars().all()
            return list(result)
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_colunm(cls, db: AsyncSession, column: str, value: Any):
        try:
            result = await db.execute(select(cls).where(getattr(cls, column) == value))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_specification(cls, db: AsyncSession, specification: dict):
        try:
            result = await db.execute(select(cls).filter_by(**specification))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_one(
        cls,
        db: AsyncSession,
        id: Union[int, str, dict],
        options: Optional[List[Any]] = None,
    ) -> Optional[Self]:
        try:
            if isinstance(id, dict):
                query = select(cls).filter_by(**id)
            else:
                # Fallback for when single ID is passed to RelationBase (unsupported but avoids crashes)
                return None

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalar_one_or_none()
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def delete(
        cls, db: AsyncSession, id: Union[int, str, dict], auto_commit: bool = True
    ):
        if isinstance(id, dict):
            return await cls.delete_by_specification(db, id, auto_commit)
        return 0

    @classmethod
    async def update(
        cls,
        db: AsyncSession,
        id: Union[int, str, dict],
        data: dict,
        auto_commit: bool = True,
    ):
        # Placeholder for relation updates
        return None


class EntityCRUDMixin:
    """Column set and CRUD helpers shared by every entity registry.

    A mixin (not a declarative base) so the same semantics can back the
    Workspace registry and the Knowledge registry without duplicating them.
    """
    uid: Mapped[str] = mapped_column(
        String,
        unique=True,
        nullable=False,
        index=True,
        default=generate_uuid,
    )

    id: Mapped[int] = mapped_column(
        primary_key=True, index=True, nullable=False, autoincrement=True, unique=True
    )

    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=func.current_timestamp()
    )

    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=func.now(), onupdate=func.current_timestamp()
    )

    deleted_at: Mapped[datetime] = mapped_column(nullable=True)

    is_deleted: Mapped[bool] = mapped_column(default=False)

    @classmethod
    async def count(
        cls, db: AsyncSession, status: Literal["exists", "deleted", "all"] = "exists"
    ) -> int:
        try:
            query = select(func.count()).select_from(cls)

            if status == "exists":
                query = query.where(cls.deleted_at.is_(None))
            elif status == "deleted":
                query = query.where(cls.deleted_at.is_not(None))
            elif status == "all":
                pass
            else:
                raise DatabaseQueryError("Invalid status")

            result = (await db.execute(query)).scalar()
            return int(result) if result is not None else 0
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    async def save(self, db: AsyncSession, auto_commit: bool = True) -> Self:
        try:
            db.add(self)
            if auto_commit:
                await db.commit()
                await db.refresh(self)
            return self
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except OperationalError as e:
            await db.rollback()
            raise DatabaseOperationalError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def delete(cls, db: AsyncSession, id: int | str, auto_commit: bool = True):
        reg = await cls.find_one(db, id)

        if reg is None or reg.is_deleted:
            raise DatabaseQueryError(f"No exists the register {cls.__tablename__}")

        is_deleted = True
        deleted_at = datetime.now()
        data = {"is_deleted": is_deleted, "deleted_at": deleted_at}

        try:
            try:
                val_id = int(str(id))
                query = update(cls).where(cls.id == val_id).values(**data)
            except ValueError:
                query = update(cls).where(cls.uid == id).values(**data)

            await db.execute(query)
            if auto_commit:
                await db.commit()

            # Update memory object since db.refresh(reg) might fail with RLS enabled
            reg.is_deleted = is_deleted
            reg.deleted_at = deleted_at

            return reg
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def update(
        cls, db: AsyncSession, id: int | str, data: dict, auto_commit: bool = True
    ):
        updated_at = datetime.now()
        data.update({"updated_at": updated_at})

        reg = await cls.find_one(db, id)

        if reg is None or reg.is_deleted:
            raise DatabaseQueryError(f"No exists the register in {cls.__tablename__}")

        try:
            try:
                val_id = int(str(id))
                query = update(cls).where(cls.id == val_id).values(**data)
            except ValueError:
                query = update(cls).where(cls.uid == id).values(**data)

            await db.execute(query)
            if auto_commit:
                await db.commit()
                await db.refresh(reg)

            return reg
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def find_one(
        cls, db: AsyncSession, id: Union[int, str], options: Optional[List[Any]] = None
    ) -> Self:
        try:
            try:
                val_id = int(str(id))
                query = select(cls).where(cls.id == val_id)
            except ValueError:
                query = select(cls).where(cls.uid == id)

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalar_one_or_none()

            if result is None:
                raise DatabaseQueryError(
                    f"Not exists the register in {cls.__tablename__}"
                )

            if result.is_deleted:
                raise DatabaseQueryError(f"The register {cls.__tablename__} is deleted")
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_all(
        cls,
        db: AsyncSession,
        status: Literal["deleted", "exists", "all"] = "all",
        filters: dict = dict(),
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            query = select(cls).filter_by(**filters)

            if status == "deleted":
                query = query.where(cls.deleted_at.is_not(None))
            elif status == "exists":
                query = query.where(cls.deleted_at.is_(None))

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalars().all()
            return list(result)
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    def get_order_by(cls, order_by: str) -> Column | None:
        return cls.__table__.c.get(order_by)

    @classmethod
    async def find_some(
        cls,
        db: AsyncSession,
        pag: int = 1,
        order_by: str = "id",
        ord: str = "asc",
        status: Literal["deleted", "exists", "all"] = "all",
        filters: dict = {},
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            query = select(cls).filter_by(**filters)

            if status == "deleted":
                query = query.where(cls.deleted_at.is_not(None))
            elif status == "exists":
                query = query.where(cls.deleted_at.is_(None))

            order_column = getattr(cls, order_by, None)
            if order_column is None:
                order_column = cls.id

            if ord == "desc":
                query = query.order_by(order_column.desc())
            else:
                query = query.order_by(order_column.asc())

            if pag <= 0:
                pag = 1

            query = query.limit(10).offset((pag - 1) * 10)

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalars().all()
            return list(result)
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_colunm(cls, db: AsyncSession, column: str, value: Any):
        try:
            result = await db.execute(select(cls).where(getattr(cls, column) == value))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_specification(cls, db: AsyncSession, specification: dict):
        try:
            result = await db.execute(select(cls).filter_by(**specification))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))


class BasicBaseAsync(EntityCRUDMixin, VanillaBaseAsync):
    """Base for main entity tables: id, uid, soft-delete columns + RLS helpers."""

    __abstract__ = True

    @classmethod
    def apply_rls_and_indexes(cls) -> None:
        if settings.DB_DRIVER.strip().casefold() != "postgres":
            return

        def create(model_cls: type[Self]):
            try:
                table_name = getattr(model_cls, "__tablename__", None)
                if not table_name:
                    return

                sync_conn = SessionSync()

                # Enable Row Level Security (RLS)
                sync_conn.execute(
                    text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")
                )

                # Drop policy if exists to recreate
                sync_conn.execute(
                    text(
                        f"DROP POLICY IF EXISTS {table_name}_active_policy ON {table_name};"
                    )
                )

                # Create Policy for SELECT ensuring deleted_at IS NULL
                sync_conn.execute(
                    text(
                        f"""
                    CREATE POLICY {table_name}_active_policy ON {table_name}
                    FOR SELECT
                    USING (deleted_at IS NULL);
                """
                    )
                )

                # Create Partial Index (Crucial for performance optimization)
                sync_conn.execute(
                    text(
                        f"""
                    CREATE INDEX IF NOT EXISTS idx_{table_name}_active
                    ON {table_name} (id) 
                    WHERE deleted_at IS NULL;
                """
                    )
                )

                sync_conn.commit()
                sync_conn.close()
            except Exception as e:
                pass  # Suppress warning spam when running alembic auto-generator

        import threading

        threading.Thread(target=create, args=(cls,), daemon=True).start()

    def __init_subclass__(cls) -> None:
        cls.apply_rls_and_indexes()
        super().__init_subclass__()


class WorkspacesBaseAsync(DeclarativeBase):
    """Second declarative registry: the Workspace database.

    Separate from ``VanillaBaseAsync`` (identity) and from
    ``KnowledgeBaseAsync``: the Workspace store owns memberships, actors,
    sessions, messages, audit trail and the workspace-scoped index, and
    never shares tables, credentials or sessions with the other two.
    """

    pass


class WorkspacesBasicBaseAsync(EntityCRUDMixin, WorkspacesBaseAsync):
    """Base for entity tables stored in the Workspace database."""

    __abstract__ = True


class KnowledgeBaseAsync(DeclarativeBase):
    """Second declarative registry: the Knowledge database.

    Separate from ``VanillaBaseAsync`` on purpose: the Workspace and the
    Knowledge stores must not share tables, credentials or sessions.
    """

    pass


class KnowledgeBasicBaseAsync(EntityCRUDMixin, KnowledgeBaseAsync):
    """Base for entity tables stored in the Knowledge database."""

    __abstract__ = True


class BaseAsync(DeclarativeBase):

    uid: Mapped[str] = mapped_column(
        String,
        unique=True,
        nullable=False,
        index=True,
        default=generate_uuid,
    )

    id: Mapped[int] = mapped_column(
        primary_key=True, index=True, nullable=False, autoincrement=True, unique=True
    )

    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=func.current_timestamp()
    )

    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP, default=func.now(), onupdate=func.current_timestamp()
    )

    deleted_at: Mapped[datetime] = mapped_column(nullable=True)

    is_deleted: Mapped[bool] = mapped_column(default=False)

    @classmethod
    async def count(
        cls, db: AsyncSession, status: Literal["exists", "deleted", "all"] = "exists"
    ) -> int:
        try:
            query = select(func.count())

            if status == "exists":
                query = query.select_from(cls.get_exists())
            elif status == "deleted":
                query = query.select_from(cls.get_deleted())
            elif status == "all":
                query = query.select_from(cls)
            else:
                raise DatabaseQueryError("Invalid status")

            result = (await db.execute(query)).scalar()
            return int(result) if result is not None else 0
        except Exception as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    def get_deleted(cls) -> Table:
        return getattr(cls, "deleted")

    @classmethod
    def get_exists(cls) -> Table:

        return getattr(cls, "exists")

    @classmethod
    def touple_to_dict(cls, arr: Sequence[Any]) -> List[Self]:

        mapped = get_mapper(cls)

        result = []

        for touple in arr:

            obj = cls()
            colums = mapped.columns

            for i, column in enumerate(colums):

                obj.__setattr__(column.name, touple[i])

            result.append(obj)
        return result

    async def save(self, db: AsyncSession, auto_commit: bool = True):
        try:
            db.add(self)

            if auto_commit:
                await db.commit()
                await db.refresh(self)
            return self
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except OperationalError as e:
            await db.rollback()
            raise DatabaseOperationalError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    def create_global_views(cls):
        if settings.DB_DRIVER.strip().casefold() != "postgres":
            return

        def create(model_cls: type[Self]):
            try:
                sync_conn = SessionSync()

                sync_conn.execute(
                    text(generate_dll_view(model_cls.__tablename__, "true"))
                )

                sync_conn.execute(
                    text(generate_dll_view(model_cls.__tablename__, "false"))
                )

                sync_conn.commit()

                setattr(
                    model_cls,
                    "deleted",
                    create_view(
                        name=f"{model_cls.__tablename__}_deleted",
                        selectable=select(model_cls).where(
                            model_cls.is_deleted == True
                        ),
                        metadata=BaseAsync.metadata,
                    ),
                )

                setattr(
                    model_cls,
                    "exists",
                    create_view(
                        name=f"{model_cls.__tablename__}_exists",
                        selectable=select(model_cls).where(
                            model_cls.is_deleted == False
                        ),
                        metadata=BaseAsync.metadata,
                    ),
                )

                sync_conn.close()
            except Exception as e:
                pass

        import threading

        threading.Thread(target=create, args=(cls,), daemon=True).start()

    def __init_subclass__(cls) -> None:

        cls.create_global_views()

        return super().__init_subclass__()

    @classmethod
    async def delete(cls, db: AsyncSession, id: int | str, auto_commit: bool = True):

        reg = await cls.find_one(db, id)

        if reg is None or reg.is_deleted:

            raise DatabaseQueryError(f"No exists the register {cls.__tablename__}")

        is_deleted = True

        deleted_at = datetime.now()

        data = {"is_deleted": is_deleted, "deleted_at": deleted_at}

        try:
            try:
                val_id = int(str(id))
                query = update(cls).where(cls.id == val_id).values(**data)
            except ValueError:
                query = update(cls).where(cls.uid == id).values(**data)

            await db.execute(query)

            if auto_commit:
                await db.commit()
                await db.refresh(reg)

            return reg
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def update(
        cls, db: AsyncSession, id: int | str, data: dict, auto_commit: bool = True
    ):

        updated_at = datetime.now()

        data.update({"updated_at": updated_at})

        reg = await cls.find_one(db, id)

        if reg is None or reg.is_deleted:

            raise DatabaseQueryError(f"No exists the register in {cls.__tablename__}")

        try:
            try:
                val_id = int(str(id))
                query = update(cls).where(cls.id == val_id).values(**data)
            except ValueError:
                query = update(cls).where(cls.uid == id).values(**data)

            await db.execute(query)

            if auto_commit:
                await db.commit()
                await db.refresh(reg)

            return reg
        except IntegrityError as e:
            await db.rollback()
            raise DatabaseIntegrityError(str(e))
        except SQLAlchemyError as e:
            await db.rollback()
            raise DatabaseError(str(e))

    @classmethod
    async def find_one(
        cls, db: AsyncSession, id: Union[int, str], options: Optional[List[Any]] = None
    ) -> Self:

        try:
            try:
                val_id = int(str(id))
                query = select(cls).where(cls.id == val_id)
            except ValueError:
                query = select(cls).where(cls.uid == id)

            if options:
                for opt in options:
                    query = query.options(opt)

            result = (await db.execute(query)).scalar_one_or_none()

            if result is None:

                raise DatabaseQueryError(
                    f"Not exists the register in {cls.__tablename__}"
                )

            if result.is_deleted:

                raise DatabaseQueryError(f"The register {cls.__tablename__} is deleted")
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_all(
        cls,
        db: AsyncSession,
        status: Literal["deleted", "exists", "all"] = "all",
        filters: dict = dict(),
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            base_query = select(cls).filter_by(**filters)

            if status == "deleted":

                base_query = cls.get_deleted().select().filter_by(**filters)

            if status == "exists":

                base_query = cls.get_exists().select().filter_by(**filters)

            if options:
                for opt in options:
                    base_query = base_query.options(opt)

            result = (
                (await db.execute(base_query)).scalars().all()
                if status == "all"
                else (await db.execute(base_query)).all()
            )
            from typing import cast

            return cast(List[Self], result)
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    def get_order_by(cls, order_by: str) -> Column | None:
        return cls.__table__.c.get(order_by)

    @classmethod
    async def find_some(
        cls,
        db: AsyncSession,
        pag: int = 1,
        order_by: str = "id",
        ord: str = "asc",
        status: Literal["deleted", "exists", "all"] = "all",
        filters: dict = {},
        options: Optional[List[Any]] = None,
    ) -> List[Self]:
        try:
            # Determine the source and initial query

            if status == "deleted":

                selectable = cls.get_deleted()

                base_query = selectable.select().filter_by(**filters)

            elif status == "exists":

                selectable = cls.get_exists()

                base_query = selectable.select().filter_by(**filters)

            else:  # status == 'all'

                from typing import cast

                selectable = cast(Table, cls.__table__)

                base_query = select(cls).filter_by(**filters)

            # Determine the order column

            order_column = None

            if order_by:

                if status == "all":

                    # Try to get from model columns first, then table columns

                    order_column = getattr(cls, order_by, None)

                    if order_column is None:

                        order_column = selectable.c.get(order_by)

                else:

                    order_column = selectable.c.get(order_by)

            # Fallback to id if no order column found

            if order_column is None:

                if status == "all":
                    order_column = cls.id

                else:

                    order_column = selectable.c.get("id")

                    if order_column is None:
                        order_column = cls.id

            # Apply ordering

            if order_column is not None:

                if ord == "desc":

                    base_query = base_query.order_by(order_column.desc())

                else:

                    base_query = base_query.order_by(order_column.asc())

            # Pagination

            if pag <= 0:

                pag = 1

            query = base_query.limit(10).offset((pag - 1) * 10)

            if options:
                for opt in options:
                    query = query.options(opt)

            exec_result = await db.execute(query)
            rows = exec_result.scalars().all() if status == "all" else exec_result.all()
            from typing import cast

            return cast(
                List[Self], rows if status == "all" else cls.touple_to_dict(rows)
            )
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_colunm(cls, db: AsyncSession, column: str, value: Any):
        try:
            result = await db.execute(select(cls).where(getattr(cls, column) == value))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))

    @classmethod
    async def find_by_specification(cls, db: AsyncSession, specification: dict):
        try:
            result = await db.execute(select(cls).filter_by(**specification))
            return result
        except SQLAlchemyError as e:
            raise DatabaseQueryError(str(e))


class BaseSync(DeclarativeBase):

    uid = Column(
        String,
        unique=True,
        nullable=False,
        index=True,
        primary_key=True,
        default=UUID(),
    )

    id = Column(Integer, primary_key=True, index=True)

    created_at = Column(TIMESTAMP, server_default=func.now())

    updated_at = Column(
        TIMESTAMP, server_default=func.now(), onupdate=func.current_timestamp()
    )

    is_deleted = Column(Boolean, default=False)

    deleted_at = Column(TIMESTAMP, nullable=True)
