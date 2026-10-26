from typing import Optional
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from core.lib.decorators.injectable import injectable

from core.database import get_async_db
from core.lib.register.repository import Repository

from .models import Options
from .schemas import Option


class OptionsRepository(Repository):
    @injectable
    async def get_or_create(
        self,
        name: str,
        context: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Option:
        existing = await self.get_by_context_and_name(context, name, db=db)
        if existing:
            return existing

        try:
            async with db.begin_nested():
                row = Options(name=name, context=context, value=value)
                db.add(row)
                await db.flush()
            await db.refresh(row)
            return self._to_schema(row)
        except IntegrityError:
            # Another startup may have inserted this unique option concurrently.
            existing = await self.get_by_context_and_name(context, name, db=db)
            if existing:
                return existing
            raise

    @injectable
    async def create(
        self,
        name: str,
        context: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Option:
        options_obj = Options(name=name, context=context, value=value)
        await options_obj.save(db)
        await db.refresh(options_obj)
        return self._to_schema(options_obj)

    @injectable
    async def get_option(
        self,
        context: str,
        name: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[Option]:
        stmt = select(Options).where(
            Options.context == context,
            Options.name == name,
            Options.value == value,
        )
        result = await db.execute(stmt)
        options_obj = result.scalar_one_or_none()
        if options_obj:
            return self._to_schema(options_obj)
        return None

    @injectable
    async def get_by_context_and_name(
        self,
        context: str,
        name: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[Option]:
        stmt = select(Options).where(
            Options.context == context,
            Options.name == name,
        )
        result = await db.execute(stmt)
        options_obj = result.scalar_one_or_none()
        if options_obj:
            return self._to_schema(options_obj)
        return None

    @injectable
    async def delete_by_context_and_name(
        self,
        context: str,
        name: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        option = await self.get_by_context_and_name(context, name, db=db)
        if not option:
            return False
        await Options.delete(db, option.id)
        return True

    @injectable
    async def list_options(
        self, context: Optional[str] = None, db: AsyncSession = Depends(get_async_db)
    ) -> list[Option]:
        stmt = select(Options).where(Options.is_deleted.is_(False))
        if context:
            stmt = stmt.where(Options.context == context)
        result = await db.execute(stmt.order_by(Options.context, Options.name))
        return [self._to_schema(row) for row in result.scalars().all()]

    @injectable
    async def update_option(
        self,
        option_id: int | str,
        name: str,
        context: str,
        value: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Option | None:
        row = await Options.find_one(db, option_id)
        if not row:
            return None
        row.name, row.context, row.value = name, context, value
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def delete_option(
        self, option_id: int | str, db: AsyncSession = Depends(get_async_db)
    ) -> bool:
        row = await Options.find_one(db, option_id)
        if not row:
            return False
        await Options.delete(db, option_id)
        return True

    def _to_schema(self, row) -> Option:
        return Option(
            id=row.id,
            uid=row.uid,
            name=row.name,
            context=row.context,
            value=row.value,
        )
