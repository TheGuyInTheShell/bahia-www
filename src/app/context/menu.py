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
    knowledge_areas = Shield.can(
        "settings.knowledge_areas",
        "read",
        "ui",
        description="Asignación de acceso a áreas de Knowledge por rol",
        meta=[
            ("icon", "database"),
            ("route", "/settings/knowledge-areas"),
            ("name", "Knowledge areas"),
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
    ai_models = Shield.can(
        "options.ai.read",
        "read",
        "ui",
        description="Configuración de modelos de IA",
        meta=[
            ("icon", "brain-circuit"),
            ("route", "/options"),
            ("name", "Modelos de IA"),
        ],
    )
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


class PlatformChildren:
    manifests = Shield.can(
        "platforms.manage",
        "read",
        "ui",
        description="Administración de plataformas de chat y manifiestos DOM",
        meta=[
            ("icon", "globe"),
            ("route", "/platforms"),
            ("name", "Plataformas de chat"),
        ],
    )


class BahiaChildren:
    """Vistas de la app bahía.

    El acceso lo resuelve el RBAC: un rol con el permiso ``bahia.read``
    ve la app entera, y un rol sin él no la ve. No hay una vista por
    rol: los roles ya se manejan.
    """

    overview = Shield.can(
        "bahia.overview",
        "read",
        "ui",
        description="Resumen de la plataforma",
        meta=[
            ("icon", "layout-dashboard"),
            ("route", "/bahia"),
            ("name", "Resumen"),
        ],
    )
    workspaces = Shield.can(
        "bahia.workspaces",
        "read",
        "ui",
        description="Workspaces y su actividad",
        meta=[
            ("icon", "layers"),
            ("route", "/bahia/workspaces"),
            ("name", "Workspaces"),
        ],
    )
    commands = Shield.can(
        "bahia.commands",
        "read",
        "ui",
        description="Log de comandos entrantes",
        meta=[
            ("icon", "terminal"),
            ("route", "/bahia/commands"),
            ("name", "Comandos"),
        ],
    )
    laboratory = Shield.can(
        "bahia.laboratory",
        "read",
        "ui",
        description="Laboratorio de prueba de los comandos de Knowledge",
        meta=[
            ("icon", "flask-conical"),
            ("route", "/bahia/laboratory"),
            ("name", "Laboratorio"),
        ],
    )
    users = Shield.can(
        "bahia.users",
        "read",
        "ui",
        description="Usuarios y su Actor activo",
        meta=[
            ("icon", "users"),
            ("route", "/bahia/users"),
            ("name", "Usuarios"),
        ],
    )
    files = Shield.can(
        "bahia.files",
        "read",
        "ui",
        description="Explorador del corpus",
        meta=[
            ("icon", "folder-tree"),
            ("route", "/bahia/files"),
            ("name", "Archivos"),
        ],
    )
    areas = Shield.can(
        "bahia.areas",
        "read",
        "ui",
        description="Áreas de conocimiento y su índice",
        meta=[
            ("icon", "folder-plus"),
            ("route", "/bahia/areas"),
            ("name", "Áreas"),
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

    bahia = Shield.can(
        "bahia",
        "read",
        "ui",
        description="Espacios de trabajo, comandos, usuarios y corpus",
        meta=[
            ("icon", "layers"),
            ("route", "/bahia"),
            ("name", "Bahía"),
            ("summary", "Workspaces, comandos, usuarios y archivos"),
        ],
    ).children(BahiaChildren)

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

    platforms = Shield.can(
        "platforms",
        "read",
        "ui",
        description="Configuración global de integraciones de chat",
        meta=[
            ("icon", "globe"),
            ("route", "/platforms"),
            ("name", "Plataformas"),
            ("summary", "Proveedores y selectores DOM"),
        ],
    ).children(PlatformChildren)
