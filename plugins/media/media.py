from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from core.config.settings import settings
from core.lib.register.plugin import Plugin


class MediaStoragePlugin(Plugin):

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    async def init(self) -> None:
        try:
            from plugins.media.includes.provider import FilesystemProvider

            provider_name = getattr(settings, "STORAGE_PROVIDER", "filesystem")
            if provider_name != "filesystem":
                raise ValueError(f"Unknown storage provider: {provider_name}")

            root = Path(settings.MEDIA_ROOT)
            root.mkdir(parents=True, exist_ok=True)

            provider = FilesystemProvider(root)
            self.app.state.STORAGE = provider
            self.app.mount("/media", StaticFiles(directory=str(root)), name="media")

            print(f"✅ MediaStoragePlugin initialized (provider={provider_name}, root={root})")
        except Exception as e:
            print(f"⚠️ MediaStoragePlugin failed: {e}")

    async def terminate(self) -> None:
        pass
