"""Entrada de menú del addon automations (spec 020, menu-extension.md)."""

from core.app.menu.extension import MenuExtension, register_app_menu
from core.security.shield import Shield, ShieldGroup


@register_app_menu(
    slug="automations",
    label="Automatizaciones",
    icon="workflow",
    permission="automations.read",
    route="/automations",
    order=40,
    summary="Diseña, prueba y publica flujos automatizados",
)
class AutomationsMenu:
    __menu_extension__: MenuExtension


class AutomationsMenuShields(ShieldGroup):
    """Permiso `ui` que hace visible la entrada en el menú de apps."""

    __context__ = "Automations"

    automations = Shield.can(
        "automations.read",
        "read",
        "ui",
        description="Acceso al panel de automatizaciones",
        meta=[
            ("icon", "workflow"),
            ("route", "/automations"),
            ("name", "Automatizaciones"),
        ],
    )
