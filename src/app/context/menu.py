from core.security.shield import Shield, ShieldGroup


# ---------------------------------------------------------------------------
# Children classes — permisos hijos de cada sección del menú
# ---------------------------------------------------------------------------


class SettingsChildren:
    profile = Shield.can(
        "settings.profile",
        "read",
        "ui",
        description="Perfil del usuario autenticado",
        meta=[
            ("icon", "user"),
            ("route", "/settings/profile"),
            ("name", "Perfil"),
        ],
    )
    users = Shield.can(
        "settings.users",
        "read",
        "ui",
        description="Gestión de usuarios del sistema",
        meta=[
            ("icon", "user"),
            ("route", "/settings/users"),
            ("name", "Usuarios"),
        ],
    )
    roles = Shield.can(
        "settings.roles",
        "read",
        "ui",
        description="Gestión de roles del sistema",
        meta=[
            ("icon", "users"),
            ("route", "/settings/roles"),
            ("name", "Roles"),
        ],
    )
    permissions = Shield.can(
        "settings.permissions",
        "read",
        "ui",
        description="Gestión de permisos del sistema",
        meta=[
            ("icon", "lock"),
            ("route", "/settings/permissions"),
            ("name", "Permisos"),
        ],
    )


class OptionsChildren:
    personalization = Shield.can(
        "settings.personalization",
        "read",
        "ui",
        description="Personalización global del sistema",
        meta=[
            ("icon", "palette"),
            ("route", "/options/personalization"),
            ("name", "Personalización"),
        ],
    )


# ---------------------------------------------------------------------------
# Árbol raíz del menú de la aplicación
# ---------------------------------------------------------------------------


class MenuShields(ShieldGroup):
    """
    Árbol de permisos de UI para el menú principal de la aplicación.

    Al ser importado, registra automáticamente todos sus permisos en el
    PermissionRegistry global.

    Uso::

        MenuShields.to_dict()     # schema del registry (para el gestor de permisos)
        MenuShields.to_consume()  # schema simplificado (para el frontend)
    """

    __context__ = "Menu"

    home = Shield.can(
        "home",
        "read",
        "ui",
        description="Selector de apps de la aplicación",
        meta=[
            ("icon", "layout-grid"),
            ("route", "/home"),
            ("name", "Inicio"),
        ],
    )

    settings = Shield.can(
        "settings",
        "read",
        "ui",
        description="Acceso al módulo de configuración del sistema",
        meta=[
            ("icon", "cog"),
            ("route", "/settings"),
            ("name", "Settings"),
            ("summary", "Usuarios, roles, permisos y perfil"),
        ],
    ).children(SettingsChildren)

    options = Shield.can(
        "options",
        "read",
        "ui",
        description="Configuración del sistema",
        meta=[
            ("icon", "settings-2"),
            ("route", "/options"),
            ("name", "Opciones"),
            ("summary", "Personalización y opciones"),
        ],
    ).children(OptionsChildren)
