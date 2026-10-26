from core.lib.decorators.exceptions import BaseError


class PlatformManifestNotFoundError(BaseError):
    code = "MANIFEST_NOT_FOUND"
    message = "The published platform manifest was not found."


class PlatformManifestVersionConflictError(BaseError):
    code = "MANIFEST_VERSION_CONFLICT"
    message = "The new platform manifest version already exists or the source changed."
