"""Errores del perfil global de Actor para Knowledge."""

from ..exceptions import KnowledgeError


class KnowledgeActorNotFoundError(KnowledgeError):
    message = "The Knowledge Actor profile has not been defined."
    code = "KNOWLEDGE_ACTOR_PROFILE_NOT_FOUND"
    status_code = 404
