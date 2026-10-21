"""Estado tipado de una operación del grafo.

El estado es explícito y acotado: lo que el grafo puede leer y escribir
está declarado aquí. El grafo no guarda el estado completo entre
peticiones —en el MVP no hay checkpoint durable— y nunca persiste el
razonamiento del modelo.
"""

from dataclasses import dataclass, field
from typing import Any

from ..providers.contracts import Source, resolve_language
from ..tools.schemas import ToolCall


@dataclass
class OperationState:
    """Estado de una operación en curso.

    ``tool_calls`` y ``tool_results`` son las únicas trazas que se
    conservan: no hay cadena de pensamiento en ninguna parte.
    """

    operation_id: str
    workspace_id: int
    user_id: int
    actor_profile_id: int | None = None
    session_id: int | None = None
    instruction: str = ""
    language: str = "en"
    intent: str | None = None
    context: list[Source] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[Any] = field(default_factory=list)
    answer: str | None = None
    citations: list[str] = field(default_factory=list)
    decision: str | None = None
    reason_codes: list[str] = field(default_factory=list)
    draft: str | None = None

    def add_tool_call(self, call: ToolCall) -> None:
        self.tool_calls.append(call)

    def resolve_language(self) -> str:
        """Idioma de la respuesta de esta operación.

        Precedencia: el idioma que la persona pide de forma explícita, el
        idioma detectado en su texto y, por último, el del servidor. El
        prompt de sistema permanece en inglés en los tres casos.
        """
        return resolve_language(self.language or None, self.instruction)

    def add_tool_result(self, result: Any) -> None:
        self.tool_results.append(result)

    def add_reason(self, code: str) -> None:
        if code not in self.reason_codes:
            self.reason_codes.append(code)

    def audit_payload(self) -> dict[str, Any]:
        """Carga útil de auditoría.

        Incluye usuario, Actor, sesión, workspace y operación, más las
        herramientas invocadas y el resultado. Nunca incluye el
        razonamiento del modelo ni el cuerpo de los prompts.
        """
        return {
            "operation_id": self.operation_id,
            "workspace_id": self.workspace_id,
            "user_id": self.user_id,
            "actor_profile_id": self.actor_profile_id,
            "session_id": self.session_id,
            "intent": self.intent,
            "decision": self.decision,
            "reason_codes": list(self.reason_codes),
            "tool_calls": [
                {"name": call.name, "arguments": sorted(call.arguments)}
                for call in self.tool_calls
            ],
            "tool_results": [
                {
                    "name": result.name,
                    "ok": result.ok,
                    "error_code": result.error_code,
                }
                for result in self.tool_results
            ],
            "citations": list(self.citations),
        }
