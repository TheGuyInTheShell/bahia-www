"""El menú lateral se traduce y marca la ruta activa."""

from types import SimpleNamespace

import pytest

from src.domain.services.menu import MenuService


class FakeUsersService:
    async def get_current_user_app(self, request):
        return SimpleNamespace(role=1), None


@pytest.mark.asyncio
async def test_the_bahia_menu_uses_translations_and_marks_the_active_child(
    monkeypatch,
):
    service = object.__new__(MenuService)
    service.UsersService = FakeUsersService()

    async def resolved_menu(*, role_id):
        return {
            "bahia": {
                "children": {
                    "overview": {
                        "description": "Resumen",
                        "meta": [
                            {"key": "icon", "value": "layout-dashboard"},
                            {"key": "route", "value": "/bahia"},
                            {"key": "name", "value": "Resumen"},
                        ],
                    },
                    "laboratory": {
                        "description": "Laboratorio",
                        "meta": [
                            {"key": "icon", "value": "flask-conical"},
                            {"key": "route", "value": "/bahia/laboratory"},
                            {"key": "name", "value": "Laboratorio"},
                        ],
                    },
                }
            }
        }

    service.get_resolved_menu = resolved_menu

    translations = {
        "menu.bahia.overview": "Overview",
        "menu.bahia.laboratory": "Laboratory",
    }

    def translator(key, fallback, area="menu"):
        return translations.get(key, fallback)

    monkeypatch.setattr(
        "src.domain.services.menu.get_translator", lambda request: translator
    )

    request = SimpleNamespace(url=SimpleNamespace(path="/bahia/laboratory/"))
    html = await service.get_menu_component(request, app="bahia")

    assert 'href="/bahia/laboratory"' in html
    assert "Laboratory" in html
    assert "menu-active" in html
    assert html.index("menu-active") > html.index('href="/bahia/laboratory"')
