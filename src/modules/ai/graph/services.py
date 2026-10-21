"""Runtime de operaciones sobre LangGraph.

El grafo dirige la secuencia de una operación: clasificar, cargar el
contexto autorizado, elegir y ejecutar herramientas permitidas, sintetizar
la respuesta y devolverla. Los nodos son acotados y observables; las
decisiones de autorización, ruta, límite y commit son deterministas y
viven en el código, no en el prompt.

El runtime es **síncrono por petición**: sin cola, sin workers, sin
checkpoint durable y sin reanudación después de un reinicio. Cada
operación tiene un presupuesto de tiempo y de intentos.
"""

import asyncio
from typing import Any, Awaitable, Callable

from core.config.settings import settings
from langgraph.graph import END, StateGraph
from loguru import logger

from ..commands.services import IntentResolver
from ..errors import (
    AIError,
    ClarificationRequiredError,
    OperationTimeoutError,
    ProviderUnavailableError,
)
from ..providers.contracts import (
    ClassifierProvider,
    Source,
    SynthesisProvider,
)
from ..tools.schemas import ToolCall, ToolRegistry, ToolResult
from .schemas import OperationState

#: Nodos del grafo.
NODE_CLASSIFY = "classify"
NODE_LOAD_CONTEXT = "load_context"
NODE_SELECT_TOOL = "select_tool"
NODE_EXECUTE_TOOL = "execute_tool"
NODE_SYNTHESIZE = "synthesize"
NODE_FINALIZE = "finalize"


class OperationRuntime:
    """Ejecuta una operación de principio a fin sobre el grafo.

    El grafo se construye por operación: las herramientas permitidas, el
    contexto autorizado y el provider de síntesis son los de esa
    operación, no los de la aplicación.
    """

    def __init__(
        self,
        intent_resolver: IntentResolver,
        tool_registry: ToolRegistry,
        synthesis_provider: SynthesisProvider | None,
        context_loader: Callable[[OperationState], Awaitable[list[Source]]] | None = None,
        tool_selector: Callable[[OperationState], Awaitable[list[ToolCall]]] | None = None,
        system_prompt: str = "",
    ):
        self._intent_resolver = intent_resolver
        self._tools = tool_registry
        self._synthesis = synthesis_provider
        self._context_loader = context_loader
        self._tool_selector = tool_selector
        self._system_prompt = system_prompt

    # --- Nodos ------------------------------------------------------------

    async def _classify(self, state: OperationState) -> dict[str, Any]:
        """Resuelve la intención. Un comando explícito gana."""
        intent = await self._intent_resolver.resolve(
            state.instruction,
            locale=state.language,
            operation_id=state.operation_id,
        )
        state.intent = intent.action
        state.decision = "allowed"
        if intent.reason_codes:
            for code in intent.reason_codes:
                state.add_reason(code)
        return {"intent": intent.action}

    async def _load_context(self, state: OperationState) -> dict[str, Any]:
        """Carga el contexto autorizado para la operación."""
        if self._context_loader is None:
            return {"context": []}
        sources = await self._context_loader(state)
        state.context = list(sources)
        return {"context": list(sources)}

    async def _select_tool(self, state: OperationState) -> dict[str, Any]:
        """Elige las herramientas permitidas para la operación."""
        if self._tool_selector is None:
            return {"tool_calls": []}
        calls = await self._tool_selector(state)
        for call in calls:
            state.add_tool_call(call)
        return {"tool_calls": list(calls)}

    async def _execute_tool(self, state: OperationState) -> dict[str, Any]:
        """Ejecuta las herramientas permitidas.

        Una herramienta no permitida o con argumentos inválidos no ejecuta:
        se registra el resultado y la operación continúa sin ella.
        """
        results: list[ToolResult] = []
        for call in state.tool_calls:
            result = await self._tools.execute(call)
            results.append(result)
            state.add_tool_result(result)
            if not result.ok and result.error_code:
                state.add_reason(result.error_code)
        return {"tool_results": results}

    async def _synthesize(self, state: OperationState) -> dict[str, Any]:
        """Sintetiza la respuesta a partir del contexto recuperado.

        Sin provider de síntesis no hay respuesta inventada: la operación
        termina con el contexto y las fuentes, y lo dice.
        """
        if self._synthesis is None:
            state.answer = None
            state.add_reason("PROVIDER_UNAVAILABLE")
            return {"answer": None}

        from ..providers.contracts import SynthesisInput

        language = state.resolve_language()
        result = await self._synthesis.generate(
            SynthesisInput(
                system_prompt=self._system_prompt,
                user_prompt=state.instruction,
                context=tuple(state.context),
                language=language,
                token_budget=settings.SYNTHESIS_MAX_TOKENS,
                operation_id=state.operation_id,
                tool_names=self._tools.names,
            )
        )
        state.answer = result.text
        state.citations = list(result.citations)
        return {"answer": result.text, "citations": list(result.citations)}

    async def _finalize(self, state: OperationState) -> dict[str, Any]:
        """Cierra la operación con su decisión y sus motivos."""
        if state.decision is None:
            state.decision = "allowed" if state.answer else "partial"
        return {"decision": state.decision}

    # --- Grafo ------------------------------------------------------------

    def build_graph(self) -> Any:
        """Construye el grafo de la operación."""
        graph = StateGraph(OperationState)
        graph.add_node(NODE_CLASSIFY, self._classify)
        graph.add_node(NODE_LOAD_CONTEXT, self._load_context)
        graph.add_node(NODE_SELECT_TOOL, self._select_tool)
        graph.add_node(NODE_EXECUTE_TOOL, self._execute_tool)
        graph.add_node(NODE_SYNTHESIZE, self._synthesize)
        graph.add_node(NODE_FINALIZE, self._finalize)

        graph.set_entry_point(NODE_CLASSIFY)
        graph.add_edge(NODE_CLASSIFY, NODE_LOAD_CONTEXT)
        graph.add_edge(NODE_LOAD_CONTEXT, NODE_SELECT_TOOL)
        graph.add_edge(NODE_SELECT_TOOL, NODE_EXECUTE_TOOL)
        graph.add_edge(NODE_EXECUTE_TOOL, NODE_SYNTHESIZE)
        graph.add_edge(NODE_SYNTHESIZE, NODE_FINALIZE)
        graph.add_edge(NODE_FINALIZE, END)
        return graph.compile()

    async def run(self, state: OperationState) -> OperationState:
        """Ejecuta la operación dentro de su presupuesto de tiempo.

        El grafo responde de forma síncrona: si se agota el tiempo, la
        operación termina con un estado explícito y no deja trabajo
        pendiente.
        """
        graph = self.build_graph()
        budget = settings.OPERATION_TIMEOUT_SECONDS

        try:
            result = await asyncio.wait_for(
                graph.ainvoke(state, config={"recursion_limit": 24}),
                timeout=budget,
            )
        except asyncio.TimeoutError as exc:
            logger.warning(f"[graph] operation {state.operation_id} timed out")
            state.decision = "timed_out"
            state.add_reason("OPERATION_TIMEOUT")
            raise OperationTimeoutError(
                f"The operation exceeded its {budget} second budget."
            ) from exc
        except ClarificationRequiredError:
            state.decision = "clarification_required"
            state.add_reason("CLARIFICATION_REQUIRED")
            raise
        except AIError:
            state.decision = "failed"
            state.add_reason("AI_ERROR")
            raise
        except ProviderUnavailableError:
            state.decision = "failed"
            state.add_reason("PROVIDER_UNAVAILABLE")
            raise

        final = result if isinstance(result, dict) else getattr(result, "values", {})
        for key, value in (final or {}).items():
            if hasattr(state, key):
                setattr(state, key, value)
        return state
