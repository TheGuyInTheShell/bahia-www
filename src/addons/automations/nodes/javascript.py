"""Nodo JavaScript: ejecuta código aislado sobre el envelope."""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.javascript import (
    JavascriptExecutionError,
    JavascriptRunner,
    NodeJavascriptRunner,
)
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success


class JavascriptConfig(BaseModel):
    code: str = Field(
        min_length=1,
        title="Código",
        description="Recibe `data` y `error`; devuelve un envelope nuevo.",
        json_schema_extra={"ui": {"widget": "code", "rows": 12}},
    )
    timeout_ms: int = Field(
        default=500,
        ge=10,
        le=30_000,
        title="Timeout (ms)",
        description="Se corta al superarlo.",
        json_schema_extra={"ui": {"widget": "number"}},
    )
    max_output_bytes: int = Field(
        default=64 * 1024,
        gt=0,
        le=1_000_000,
        title="Salida máxima (bytes)",
        description="Techo de lo que el código puede devolver.",
        json_schema_extra={"ui": {"widget": "number"}},
    )


class JavascriptNode(NodeBase):
    type = "javascript"
    label = "JavaScript"
    external = True
    icon = "code"
    description = "Código aislado que transforma el envelope. Con timeout y tope de salida."
    category = "code"
    config = JavascriptConfig

    def __init__(self, runner: JavascriptRunner | None = None) -> None:
        self.runner = runner or NodeJavascriptRunner()

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        settings = cast("dict[str, object]", context["config"])
        try:
            result = await self.runner.run(
                cast("str", settings["code"]),
                envelope,
                cast("int", settings["timeout_ms"]),
                cast("int", settings["max_output_bytes"]),
            )
        except JavascriptExecutionError as exc:
            message = (
                "javascript timed out" if "timeout" in str(exc) else "JavaScript execution failed"
            )
            return error_result(
                context, envelope, "javascript_execution_failed", message, "code"
            )
        except Exception:
            return error_result(
                context,
                envelope,
                "javascript_execution_failed",
                "JavaScript execution failed",
                "code",
            )
        if result["error"] is not None:
            return error_result(
                context, envelope, "javascript_returned_error", result["error"], "code"
            )
        return success(result)


NODE = JavascriptNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["JavascriptConfig", "JavascriptNode", "NODE"]
