"""Partials HTMX del panel de automatizaciones (spec 020, ui-shell.md).

Cubre el modal de configuración por nodo (T042), los drawers de
input/output/debug (T043) y el listado de ejecuciones (T046). Los fragments se
componen con `fastcore.xml`; no hay lógica JS inline.

El formulario de un tipo no se construye aquí: lo compone su propia clase
(`config_form_render`). Este partial solo lo sirve, y por eso trata igual a un
nodo que a un trigger.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from fastcore.xml import (
    Div,
    H3,
    I,
    P,
    Pre,
    Span,
    to_xml,
)
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators import Get
from core.lib.decorators.services import Services
from core.lib.register import Partial
from core.security.shield import Shield

from src.addons.automations.domain.services import AutomationService, ExecutionService
from src.addons.automations.runtime.palette import build_node_palette
from src.addons.automations.runtime.registry import resolve_handler
from src.addons.automations.runtime.results import success
from src.addons.automations.domain.types import NodeEnvelope
from src.modules.users.services import UsersService

PARTIALS_PREFIX = "/partials/automations"


@Services(AutomationService, ExecutionService, UsersService)
@Shield.register(context="AutomationsPartials")
class AutomationsPartial(Partial):
    AutomationService: AutomationService
    ExecutionService: ExecutionService
    UsersService: UsersService

    async def _user_id(self, request: Request, db: AsyncSession) -> int:
        """El usuario de la petición, o 0.

        Del cookie `access_token`, igual que `presentation/api/helpers.py`.
        Leer `request.state.user` sonaba razonable y **no lo rellena nadie** en
        todo el repo, así que esto devolvía 0 siempre — y un 0 aquí no es un
        detalle: para `config_choices` significa "sin opciones", y por eso el
        selector de gestores salía como un input de texto; para
        `execution_list` significa consultar por `owner_id=0`, o sea nunca.

        Un 0 legítimo sigue siendo 0: sin sesión no hay opciones, y eso no es un
        error. Un partial que revienta por estar sin sesión no ayuda a nadie.
        """
        token = request.cookies.get("access_token", "") if request is not None else ""
        user, _ = await self.UsersService.get_current_user_api(token=token, db=db)
        return int(user.id) if user is not None and isinstance(user.id, int) else 0

    @Get("/palette", response_class=HTMLResponse, response_model=None)
    @Shield.need(
        name="automations.palette",
        action="read",
        type="partial",
        description="Render the node palette grouped by category",
    )
    async def palette(self, request: Request) -> HTMLResponse:
        grouped: dict[str, list[Any]] = {}
        for item in build_node_palette():
            grouped.setdefault(item.category, []).append(item)

        blocks = []
        for category in sorted(grouped):
            entries = [
                Div(
                    Span(item.label, cls="text-xs"),
                    Span(item.type, cls="text-[10px] opacity-40 font-mono"),
                    cls="flex items-center justify-between px-2 py-1 rounded hover:bg-base-200",
                )
                for item in grouped[category]
            ]
            blocks.append(
                Div(
                    Span(category.upper(), cls="text-[10px] tracking-wider opacity-40"),
                    *entries,
                    cls="mt-1 space-y-0.5",
                )
            )

        return HTMLResponse(content=to_xml(Div(*blocks, cls="p-2")), status_code=200)

    @Get("/nodes/{node_type}/config", response_class=HTMLResponse, response_model=None)
    @Shield.need(
        name="automations.nodes.config",
        action="read",
        type="partial",
        description="Render the configuration modal for a node type",
    )
    async def node_config(
        self,
        request: Request,
        node_type: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        """El formulario de un tipo, tal como su clase lo compone.

        El tipo decide qué campos existen, cómo se editan y qué cuenta como
        válido. Este partial no sabe nada del schema: por eso un nodo custom
        recibe un formulario completo sin tocar el editor, y por eso un trigger
        deja de recibir un 404.

        Las opciones dinámicas se resuelven aquí y no dentro del formulario,
        porque es el único sitio de la cadena que tiene el `request` —y con él
        el usuario—. El tipo declara sus campos dinámicos con un `OptionsFrom`
        que lleva su propio proveedor, y este partial solo pregunta: no importa
        el dominio de nadie, y por eso la dependencia sigue siendo de una sola
        dirección.
        """
        try:
            handler = resolve_handler(node_type)
        except KeyError:
            return HTMLResponse(
                content=to_xml(
                    Div(P(f"Tipo desconocido: {node_type}", cls="text-error p-4"))
                ),
                status_code=404,
            )
        choices = await handler.config_choices(await self._user_id(request, db))
        return HTMLResponse(
            content=to_xml(handler.config_form_render(choices)), status_code=200
        )

    @Get(
        "/automations/{automation_id}/executions",
        response_class=HTMLResponse,
        response_model=None,
    )
    @Shield.need(
        name="automations.executions.partial",
        action="read",
        type="partial",
        description="List recent executions of an automation",
    )
    async def execution_list(
        self,
        request: Request,
        automation_id: UUID,
        limit: int = 20,
        db: AsyncSession = Depends(get_async_db),
    ) -> HTMLResponse:
        owner_id = await self._user_id(request, db)
        executions, error = await self.ExecutionService.list_for_owned(
            owner_id, automation_id, limit
        )
        if error:
            return HTMLResponse(
                content=to_xml(Div(P(str(error), cls="text-error p-4"))),
                status_code=200,
            )

        rows = [
            Div(
                Span(item.status, cls="badge badge-sm"),
                Span(item.mode, cls="text-xs opacity-60"),
                Span(item.trigger_type, cls="text-xs opacity-40"),
                cls="flex items-center gap-2 px-2 py-1",
            )
            for item in (executions or [])
        ]
        if not rows:
            rows = [Div(P("Sin ejecuciones todavía.", cls="text-xs opacity-50 p-2"))]

        return HTMLResponse(
            content=to_xml(Div(*rows, cls="divide-y divide-base-200")),
            status_code=200,
        )

    @Get("/drawer/{kind}", response_class=HTMLResponse, response_model=None)
    @Shield.need(
        name="automations.drawer",
        action="read",
        type="partial",
        description="Render an input, output or debug drawer",
    )
    async def drawer(self, request: Request, kind: str) -> HTMLResponse:
        if kind not in ("input", "output", "debug"):
            return HTMLResponse(
                content=to_xml(Div(P("Drawer desconocido", cls="text-error p-4"))),
                status_code=404,
            )

        envelope: NodeEnvelope = {"data": [], "error": None}
        result = success(envelope)
        body = json.dumps(result["envelope"], indent=2, default=str)

        content = to_xml(
            Div(
                Div(
                    I(
                        data_lucide={"input": "log-in", "output": "log-out"}.get(kind, "bug"),
                        cls="size-4",
                    ),
                    H3(kind.capitalize(), cls="font-bold text-sm"),
                    cls="flex items-center gap-2",
                ),
                Pre(body, cls="text-[10px] bg-base-200 p-2 rounded mt-2 overflow-auto"),
                cls="p-3",
            )
        )
        return HTMLResponse(content=content, status_code=200)


__all__ = [
    "AutomationsPartial",
]
