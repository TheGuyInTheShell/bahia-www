from core.lib.decorators import Get, Services
from core.lib.register import Partial

from src.modules.users.services import UsersService
from src.domain.services.menu import MenuService
from fastapi.responses import HTMLResponse
from core.security.shield.shield import Shield
from fastapi import Request


@Services(UsersService, MenuService)
@Shield.register(context="Menu")
class MenuPartial(Partial):

    UsersService: "UsersService"
    MenuService: "MenuService"

    @Get("/", response_class=HTMLResponse)
    @Shield.need(
        name="menu",
        action="read",
        type="ui",
        description="Permite renderizar dinámicamente la barra de navegación del menú",
    )
    async def get_menu_partial(self, request: Request) -> HTMLResponse:
        app = request.query_params.get("app")

        # get_menu_component resuelve usuario/permisos y renderiza el menú
        # completo (app=None) o scoped a una app (ej. "finance").
        content = await self.MenuService.get_menu_component(request, app=app)
        return HTMLResponse(content=content, status_code=200)
