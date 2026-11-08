"""Excepciones del módulo de extensión."""

from core.lib.decorators.exceptions import BaseError


class UnsupportedDomainError(BaseError):
    """El dominio solicitado no tiene un manifiesto de extensión configurado."""

    code = "UNSUPPORTED_DOMAIN"
    message = "No manifest configured for this client/domain."
    status_code = 404


class ManifestNotFoundError(BaseError):
    """No se encontró un manifiesto compatible para los parámetros solicitados."""

    code = "MANIFEST_NOT_FOUND"
    message = "No compatible manifest found for the requested client/domain/extension version."
    status_code = 404
