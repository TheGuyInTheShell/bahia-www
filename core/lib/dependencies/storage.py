from typing import Annotated

from fastapi import Depends, Request

from core.lib.base.storage_provider import StorageProvider


async def get_storage(request: Request) -> StorageProvider:
    """
    Extract the StorageProvider instance from the application state.
    Raises RuntimeError if no storage provider has been registered.
    """
    storage: StorageProvider | None = getattr(request.app.state, "STORAGE", None)
    if storage is None:
        raise RuntimeError(
            "No StorageProvider registered on app.state.STORAGE. "
            "Ensure a storage plugin (Filesystem / S3) is active and the "
            "STORAGE_PROVIDER environment variable is set correctly."
        )
    return storage


StorageDep = Annotated[StorageProvider, Depends(get_storage)]
