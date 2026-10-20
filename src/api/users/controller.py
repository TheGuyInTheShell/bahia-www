import json
from fastapi import Depends, Request, Response, UploadFile, File, Form, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import Any

from core.lib.decorators import Get, Put, Post, Delete
from core.lib.register import Controller
from core.lib.decorators.services import Services
from core.database import get_async_db
from core.security.shield import Shield
from core.lib.i18n import get_i18n_runtime, set_language_cookie

from src.modules.users.meta.services import UsersMetaService
from src.modules.users.services import UsersService
from src.modules.users.schemas import (
    UpdateProfileRequest,
    UpdateUsernameRequest,
    ChangePasswordRequest,
    ConfirmOTPRequest,
    DisableOTPRequest,
    OTPSetupResponse,
)
from .types import LocalePreferenceRequest, LocalePreferenceResponse


class MetaResponse(BaseModel):
    key: str
    value: Any


class MetaUpdateRequest(BaseModel):
    value: Any


@Shield.register(context="UsersAPI")
@Services(UsersMetaService, UsersService)
class UsersController(Controller):
    UsersMetaService: UsersMetaService
    UsersService: UsersService

    @Put("/me/locale")
    @Shield.need(
        name="users.me.update",
        action="write",
        type="endpoint",
        description="Update own language preference",
    )
    async def update_locale_preference(
        self,
        request: Request,
        payload: LocalePreferenceRequest,
        response: Response,
        db: AsyncSession = Depends(get_async_db),
    ) -> LocalePreferenceResponse:
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        language = get_i18n_runtime().normalize_supported(payload.value)
        if language is None:
            raise HTTPException(status_code=422, detail="Unsupported language")

        set_language_cookie(response, language)
        return LocalePreferenceResponse(value=language)

    @Get("/me/{meta_key}")
    @Shield.need(
        name="users.meta.get",
        action="read",
        type="endpoint",
        description="Get user meta value",
    )
    async def get_user_meta(
        self,
        request: Request,
        meta_key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> MetaResponse:
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise Exception("Not authenticated")

        meta = await self.UsersMetaService.get_by_key_and_user(meta_key, user.id)

        if not meta:
            return MetaResponse(key=meta_key, value=None)

        try:
            value = json.loads(meta.value)
        except:
            value = meta.value

        return MetaResponse(key=meta_key, value=value)

    @Put("/me/{meta_key}")
    @Shield.need(
        name="users.meta.update",
        action="write",
        type="endpoint",
        description="Update user meta value",
    )
    async def update_user_meta(
        self,
        request: Request,
        meta_key: str,
        payload: MetaUpdateRequest,
        db: AsyncSession = Depends(get_async_db),
    ) -> Any:
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise Exception("Not authenticated")

        value_str = (
            json.dumps(payload.value)
            if not isinstance(payload.value, str)
            else payload.value
        )
        await self.UsersMetaService.upsert_value(meta_key, value_str, user.id)

        from fastapi.responses import JSONResponse

        response = JSONResponse(
            content=MetaResponse(key=meta_key, value=payload.value).model_dump()
        )
        if meta_key == "theme":
            response.set_cookie(
                "theme", str(payload.value), max_age=86400 * 365, samesite="lax"
            )
        return response

    @Put("/me")
    @Shield.need(
        name="users.me.update",
        action="write",
        type="endpoint",
        description="Update own profile",
    )
    async def update_profile(
        self,
        request: Request,
        payload: UpdateProfileRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        user, err = await self.UsersService.update_profile(
            user_id=user.id, full_name=payload.full_name, email=payload.email
        )
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return user

    @Put("/me/username")
    @Shield.need(
        name="users.me.username",
        action="write",
        type="endpoint",
        description="Update own username",
    )
    async def update_username(
        self,
        request: Request,
        payload: UpdateUsernameRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        _, err = await self.UsersService.update_username(user.id, payload.username)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        from fastapi.responses import JSONResponse
        return JSONResponse(
            content={"detail": "Username updated — please log in again"},
            status_code=200,
        )

    @Put("/me/password")
    @Shield.need(
        name="users.me.password",
        action="write",
        type="endpoint",
        description="Change own password",
    )
    async def change_password(
        self,
        request: Request,
        payload: ChangePasswordRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        _, err = await self.UsersService.change_password(
            user.id, payload.current_password, payload.new_password
        )
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "Password updated"}

    @Post("/me/2fa/setup")
    @Shield.need(
        name="users.me.2fa.setup",
        action="write",
        type="endpoint",
        description="Setup 2FA",
    )
    async def setup_otp(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        result, err = await self.UsersService.setup_otp(user.id)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return result

    @Post("/me/2fa/confirm")
    @Shield.need(
        name="users.me.2fa.confirm",
        action="write",
        type="endpoint",
        description="Confirm 2FA setup",
    )
    async def confirm_otp(
        self,
        request: Request,
        payload: ConfirmOTPRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        _, err = await self.UsersService.confirm_otp(user.id, payload.code)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "2FA enabled"}

    @Delete("/me/2fa")
    @Shield.need(
        name="users.me.2fa.disable",
        action="write",
        type="endpoint",
        description="Disable 2FA",
    )
    async def disable_otp(
        self,
        request: Request,
        payload: DisableOTPRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")

        _, err = await self.UsersService.disable_otp(user.id, payload.password)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "2FA disabled"}

    # ── Admin endpoints ──

    @Get("/")
    @Shield.need(
        name="users.admin.read",
        action="read",
        type="endpoint",
        description="List users (admin)",
    )
    async def list_users_admin(
        self,
        request: Request,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ):
        users, err = await self.UsersService.list_users(page=page, page_size=page_size, search=search)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"data": users, "page": page, "page_size": page_size}

    @Post("/")
    @Shield.need(
        name="users.admin.write",
        action="write",
        type="endpoint",
        description="Create user (admin)",
    )
    async def create_user_admin(
        self,
        request: Request,
        user_data: BaseModel,
        db: AsyncSession = Depends(get_async_db),
    ):
        admin, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not admin:
            raise HTTPException(status_code=401, detail="Not authenticated")

        data = user_data.model_dump()
        result, err = await self.UsersService.admin_create_user(
            admin_id=admin.id,
            username=data["username"],
            email=data["email"],
            full_name=data["full_name"],
            password=data["password"],
            role_ref=data["role"],
        )
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return result

    @Put("/{user_id}")
    @Shield.need(
        name="users.admin.write",
        action="write",
        type="endpoint",
        description="Update user (admin)",
    )
    async def update_user_admin(
        self,
        request: Request,
        user_id: int,
        user_data: BaseModel,
        db: AsyncSession = Depends(get_async_db),
    ):
        admin, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not admin:
            raise HTTPException(status_code=401, detail="Not authenticated")

        data = user_data.model_dump()
        result, err = await self.UsersService.admin_update_user(
            admin_id=admin.id,
            target_user_id=user_id,
            full_name=data.get("full_name"),
            email=data.get("email"),
            role_ref=data.get("role"),
        )
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return result

    @Post("/{user_id}/deactivate")
    @Shield.need(
        name="users.admin.deactivate",
        action="write",
        type="endpoint",
        description="Deactivate user (admin)",
    )
    async def deactivate_user_admin(
        self,
        request: Request,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        admin, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not admin:
            raise HTTPException(status_code=401, detail="Not authenticated")

        _, err = await self.UsersService.admin_deactivate(admin.id, user_id)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "User deactivated"}

    @Post("/{user_id}/reactivate")
    @Shield.need(
        name="users.admin.reactivate",
        action="write",
        type="endpoint",
        description="Reactivate user (admin)",
    )
    async def reactivate_user_admin(
        self,
        request: Request,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, err = await self.UsersService.admin_reactivate(user_id)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "User reactivated"}

    @Post("/{user_id}/reset-password")
    @Shield.need(
        name="users.admin.reset",
        action="write",
        type="endpoint",
        description="Reset user password (admin)",
    )
    async def reset_password_admin(
        self,
        request: Request,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        admin, _ = await self.UsersService.get_current_user_api(
            token=request.cookies.get("access_token", ""), db=db
        )
        if not admin:
            raise HTTPException(status_code=401, detail="Not authenticated")

        temp_password, err = await self.UsersService.admin_reset_password(admin.id, user_id)
        if err:
            raise HTTPException(status_code=400, detail=err.message)
        return {"detail": "Password reset", "temp_password": temp_password}
