"""Base de los nodos: puertos, definición, y el `execute` que todos comparten.

Una subclase declara sus ClassVars y su modelo, y hereda las tres vistas de
configuración de `ConfigurableMixin`. Escribe un `run` y nada más: validar la
configuración y rechazar un input que ya viene con error son decisiones de la
plataforma, no de cada tipo.
"""

from __future__ import annotations

from typing import ClassVar, cast

from src.addons.automations.config import ConfigurableMixin
from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.expressions import (
    ExpressionError,
    resolve_config_expressions,
)
from src.addons.automations.runtime.registry import NodeDefinition
from src.addons.automations.runtime.results import error_result


class NodeBase(ConfigurableMixin):
    """Un nodo del grafo: puertos declarados, config declarada, un `run`.

    `execute` es la plantilla y no se sobreescribe. El motivo es que las dos
    guardas que tenía duplicadas cada nodo eran las que más se olvidan: un nodo
    nuevo sin la primera acepta una config que nunca se validó, y sin la
    segunda procesa datos que ya vienen corruptos. Aquí son imposibles de
    olvidar porque no hay nada que escribir.
    """

    category: ClassVar[str] = "custom"
    input_ports: ClassVar[tuple[str, ...]] = ("input",)
    output_ports: ClassVar[tuple[str, ...]] = ("output",)
    dynamic_input_ports: ClassVar[bool] = False
    dynamic_output_ports: ClassVar[bool] = False
    allow_error_output: ClassVar[bool] = True
    external: ClassVar[bool] = False

    # `finish` consume el error a propósito (es donde se cierra la rama),
    # `telegram_send` lee el primer registro y `merge` acumula, y ninguno de los
    # dos últimos puede rechazar el sobre: saben qué hacer con un error, o no
    # les llega.
    rejects_error_input: ClassVar[bool] = True

    def definition(self) -> NodeDefinition:
        return NodeDefinition(
            type=self.type,
            version=self.version,
            label=self.label,
            description=self.description,
            category=self.category,
            icon=self.icon,
            input_ports=self.input_ports,
            output_ports=self.output_ports,
            dynamic_input_ports=self.dynamic_input_ports,
            dynamic_output_ports=self.dynamic_output_ports,
            configuration_schema=self.config_schema(),
            allow_error_output=self.allow_error_output,
            external=self.external,
        )

    async def execute(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        try:
            resolved = resolve_config_expressions(context["config"], envelope)
        except ExpressionError as exc:
            return error_result(
                context,
                envelope,
                "expression_invalid",
                str(exc).split(":", 1)[0],
                "node",
            )
        if not isinstance(resolved, dict):
            return error_result(
                context, envelope, "expression_config_invalid", "configuration must be an object"
            )
        report = self.config_verify_payload(resolved)
        if not report.valid:
            return error_result(
                context,
                envelope,
                f"{self.type}_config_invalid",
                f"invalid {self.label} configuration",
            )
        normalized_config = report.config
        if normalized_config is None:
            return error_result(
                context,
                envelope,
                f"{self.type}_config_invalid",
                f"invalid {self.label} configuration",
            )
        # The normalized config replaces the raw one, so the body reads defaults
        # already applied. Keys the model does not declare are kept: the walk
        # puts runtime state in `config` (`merge` reads a branch from it) and a
        # validator has no business deleting what it does not know about. The
        # normalized values win on conflict, because the model is the authority
        # over the fields it declares.
        context["config"] = cast(JsonObject, {**resolved, **normalized_config})
        if self.rejects_error_input and envelope["error"] is not None:
            return error_result(
                context,
                envelope,
                f"{self.type}_input_error",
                f"{self.label} input contains an error",
            )
        return await self.run(context, envelope)

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        """Lo que hace el nodo. La config ya está validada y normalizada."""
        raise NotImplementedError


__all__ = ["NodeBase"]
