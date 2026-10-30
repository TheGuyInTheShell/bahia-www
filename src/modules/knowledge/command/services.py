"""Refinamiento acotado del comando explícito antes de ejecutar la búsqueda.

La extensión envía la burbuja completa. Si el comando ya es parseable se usa
tal cual; si no, el modelo configurado lo reescribe en el formato aceptado y
cada intento se valida con las mismas reglas deterministas. El bucle está
acotado por ``LLM_MAX_ATTEMPTS`` y nunca ejecuta una búsqueda con un comando
que no haya sido validado. La recuperación de documentos sigue siendo de una
sola pasada: aquí solo se normaliza el comando.
"""

from dataclasses import dataclass
from time import perf_counter

from core.config.settings import settings
from core.lib.register.service import Service
from loguru import logger

from ...ai.errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from ...ai.providers.contracts import CommandRefinementProvider
from .parser import KnowledgeCommand, command_mode, command_problem, parse_command

#: Errores del proveedor que detienen el bucle sin inventar un comando.
PROVIDER_ERRORS = (
    ProviderUnavailableError,
    ProviderTimeoutError,
    RateLimitedError,
    InvalidProviderOutputError,
)


@dataclass(frozen=True)
class CommandResolution:
    """Resultado de interpretar la burbuja enviada por el cliente."""

    command: KnowledgeCommand | None = None
    refined: bool = False
    attempts: int = 0
    message: str = ""


class KnowledgeCommandService(Service):
    """Valida el comando y, si hace falta, lo refina con el modelo configurado."""

    def __init__(self, refiner: CommandRefinementProvider | None = None) -> None:
        super().__init__()
        self._refiner = refiner

    @property
    def max_attempts(self) -> int:
        return max(1, settings.LLM_MAX_ATTEMPTS)

    async def resolve(
        self,
        content: str,
        *,
        locale: str = "",
        operation_id: str = "",
        db=None,
        cache=None,
    ) -> CommandResolution:
        command = parse_command(content)
        if command is not None:
            logger.debug(
                "[knowledge-command] command accepted mode={} normalized=false attempts=0",
                command.mode,
            )
            return CommandResolution(command=command)

        mode = command_mode(content)
        if mode is None:
            logger.debug(
                "[knowledge-command] command rejected reason=unsupported_marker"
            )
            return CommandResolution(message=self._unsupported(locale))

        logger.debug(
            "[knowledge-command] normalization started mode={} max_attempts={}",
            mode,
            self.max_attempts,
        )
        problem = command_problem(content)
        refiner = self._refiner
        if refiner is None:
            from .refiner import configured_command_refiner

            try:
                refiner = await configured_command_refiner(db=db, cache=cache)
            except ProviderUnavailableError as error:
                logger.warning(
                    "[knowledge-command] provider setup failed mode={} error_type={}",
                    mode,
                    type(error).__name__,
                )
                return CommandResolution(message=self._unavailable(locale))

        attempts = 0
        while attempts < self.max_attempts:
            attempts += 1
            started = perf_counter()
            logger.debug(
                "[knowledge-command] provider_call_started mode={} attempt={}/{} provider={}",
                mode,
                attempts,
                self.max_attempts,
                type(refiner).__name__,
            )
            try:
                rewritten = await refiner.refine(
                    content,
                    problem,
                    locale=locale,
                    operation_id=operation_id,
                )
            except PROVIDER_ERRORS as error:
                logger.warning(
                    "[knowledge-command] provider_call_failed mode={} attempt={}/{} "
                    "provider={} error_type={} elapsed_ms={:.1f}",
                    mode,
                    attempts,
                    self.max_attempts,
                    type(refiner).__name__,
                    type(error).__name__,
                    (perf_counter() - started) * 1000,
                )
                return CommandResolution(
                    attempts=attempts,
                    message=self._unavailable(locale),
                )
            elapsed_ms = (perf_counter() - started) * 1000
            logger.debug(
                "[knowledge-command] provider_call_completed mode={} attempt={}/{} "
                "provider={} elapsed_ms={:.1f}",
                mode,
                attempts,
                self.max_attempts,
                type(refiner).__name__,
                elapsed_ms,
            )

            candidate = parse_command(rewritten)
            if candidate is not None and candidate.mode == mode:
                logger.debug(
                    "[knowledge-command] normalization completed mode={} attempts={} "
                    "result=valid",
                    mode,
                    attempts,
                )
                return CommandResolution(
                    command=candidate,
                    refined=True,
                    attempts=attempts,
                )
            if candidate is not None and candidate.mode != mode:
                logger.debug(
                    "[knowledge-command] provider_output_rejected mode={} attempt={} "
                    "reason=mode_changed",
                    mode,
                    attempts,
                )
                problem = (
                    "Keep the original command on the first line; never change "
                    "the explicit command or its mode."
                )
            else:
                logger.debug(
                    "[knowledge-command] provider_output_rejected mode={} attempt={} "
                    "reason=invalid_command_shape",
                    mode,
                    attempts,
                )
                problem = command_problem(rewritten)

        logger.warning(
            "[knowledge-command] normalization exhausted mode={} attempts={} result=clarification",
            mode,
            attempts,
        )
        return CommandResolution(
            attempts=attempts,
            message=self._exhausted(locale),
        )

    @staticmethod
    def _unsupported(locale: str) -> str:
        if locale.startswith("es"):
            return "La respuesta no empieza con un comando de búsqueda válido."
        return "The reply does not start with a valid search command."

    @staticmethod
    def _unavailable(locale: str) -> str:
        if locale.startswith("es"):
            return (
                "El modelo configurado para interpretar comandos no está "
                "disponible. Revisa la configuración de IA."
            )
        return (
            "The model configured to interpret commands is unavailable. "
            "Check the AI settings."
        )

    @staticmethod
    def _exhausted(locale: str) -> str:
        if locale.startswith("es"):
            return (
                "No se pudo convertir el comando en una consulta válida. "
                "Reformula la búsqueda dentro de `<query>...</query>`."
            )
        return (
            "The command could not be turned into a valid query. "
            "Restate the search inside a `<query>...</query>` block."
        )
