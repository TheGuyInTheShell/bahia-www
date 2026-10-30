"""Factory de compatibilidad para el provider de normalización de comandos."""

from ...ai.classifier.openrouter import configured_command_provider


async def configured_command_refiner(db=None, cache=None):
    """Devuelve el provider configurado; el dominio no selecciona ni llama modelos."""
    return await configured_command_provider(db=db, cache=cache)
