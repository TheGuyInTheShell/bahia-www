"""Global system appearance persisted through Options."""

import json
from typing import Any

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service
from src.modules.options.repository import OptionsRepository

DEFAULT_PERSONALIZATION: dict[str, Any] = {
    "theme": "light",
    "palette": "default",
    "palette_colors": {},
    "custom_palettes": [],
}


@Repositories(OptionsRepository)
class SystemPersonalizationService(Service):
    OptionsRepository: OptionsRepository

    @injectable
    @handle_service_errors
    async def get_settings(self) -> ServiceResult[dict[str, Any]]:
        option = await self.OptionsRepository.get_by_context_and_name(
            "system", "personalization"
        )
        if not option:
            return dict(DEFAULT_PERSONALIZATION), None
        try:
            stored = json.loads(option.value)
        except (TypeError, ValueError):
            return dict(DEFAULT_PERSONALIZATION), None
        stored = {
            key: value
            for key, value in stored.items()
            if key in DEFAULT_PERSONALIZATION
        }
        return {**DEFAULT_PERSONALIZATION, **stored}, None

    @injectable
    @handle_service_errors
    async def save_settings(
        self, settings: dict[str, Any]
    ) -> ServiceResult[dict[str, Any]]:
        current, _ = await self.get_settings()
        updated = {**(current or DEFAULT_PERSONALIZATION), **settings}
        option = await self.OptionsRepository.get_by_context_and_name(
            "system", "personalization"
        )
        serialized = json.dumps(updated, ensure_ascii=False)
        if option:
            await self.OptionsRepository.update_option(
                option.id, "personalization", "system", serialized
            )
        else:
            await self.OptionsRepository.create(
                "personalization", "system", serialized
            )
        return updated, None

    @injectable
    @handle_service_errors
    async def restore_defaults(self) -> ServiceResult[dict[str, Any]]:
        current, _ = await self.get_settings()
        custom_palettes = (current or {}).get("custom_palettes", [])
        return await self.save_settings(
            {**DEFAULT_PERSONALIZATION, "custom_palettes": custom_palettes}
        )
