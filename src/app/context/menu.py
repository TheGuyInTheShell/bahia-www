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


class BanksChildren:
    overview = Shield.can(
        "banks.overview",
        "read",
        "ui",
        description="Configuración por banco y corte de emergencia",
        meta=[
            ("icon", "landmark"),
            ("route", "/banks"),
            ("name", "Bancos"),
        ],
    )
    payments = Shield.can(
        "banks.payments",
        "read",
        "ui",
        description="Pagos manuales, OTP, avisos y auditoría bancaria",
        meta=[
            ("icon", "receipt-text"),
            ("route", "/banks/payments"),
            ("name", "Pagos manuales"),
        ],
    )


class FinanceChildren:
    values = Shield.can(
        "finance.values",
        "read",
        "ui",
        description="Valores financieros, monedas y unidades de cuenta",
        meta=[
            ("icon", "coins"),
            ("route", "/finance"),
            ("name", "Valores"),
        ],
    )

    comparisons = Shield.can(
        "finance.comparisons",
        "read",
        "ui",
        description="Relaciones y tasas entre valores",
        meta=[
            ("icon", "arrow-left-right"),
            ("route", "/finance#comparisons"),
            ("name", "Comparaciones"),
        ],
    )
    operations = Shield.can(
        "finance.operations",
        "read",
        "ui",
        description="Operaciones de inventario, invoices y transacciones",
        meta=[
            ("icon", "receipt-text"),
            ("route", "/finance#operations"),
            ("name", "Operaciones"),
        ],
    )


class InventoryChildren:
    elements = Shield.can(
        "inventory.elements",
        "read",
        "ui",
        description="Elementos de inventario",
        meta=[
            ("icon", "package"),
            ("route", "/inventory/elements"),
            ("name", "Elementos"),
        ],
    )
    create_element = Shield.can(
        "inventory.elements.create",
        "read",
        "ui",
        description="Crear un elemento",
        meta=[
            ("icon", "plus"),
            ("route", "/inventory/elements/create"),
            ("name", "Crear elemento"),
        ],
    )
    categories = Shield.can(
        "inventory.categories",
        "read",
        "ui",
        description="Taxonomías jerárquicas de inventario",
        meta=[
            ("icon", "folder-tree"),
            ("route", "/inventory/categories"),
            ("name", "Categorías"),
        ],
    )
    tags = Shield.can(
        "inventory.tags",
        "read",
        "ui",
        description="Etiquetas independientes de inventario",
        meta=[
            ("icon", "tags"),
            ("route", "/inventory/tags"),
            ("name", "Etiquetas"),
        ],
    )
    configurations = Shield.can(
        "inventory.configurations",
        "read",
        "ui",
        description="Configuración de inventario",
        meta=[
            ("icon", "settings-2"),
            ("route", "/inventory/configurations"),
            ("name", "Configuraciones"),
        ],
    )


class FiatChildren:
    currencies = Shield.can(
        "options.fiat.currencies",
        "read",
        "ui",
        description="Crear y administrar monedas Fiat",
        meta=[
            ("icon", "coins"),
            ("route", "/options/fiat/monedas"),
            ("name", "Monedas"),
        ],
    )
    rates = Shield.can(
        "options.fiat.rates",
        "read",
        "ui",
        description="Tasas directas y comparaciones libres",
        meta=[
            ("icon", "arrow-left-right"),
            ("route", "/options/fiat/tasas"),
            ("name", "Tasas"),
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
    fiat = Shield.can(
        "options.fiat",
        "read",
        "ui",
        description="Configuración de monedas y tasas Fiat",
        meta=[
            ("icon", "coins"),
            ("route", "/options/fiat/monedas"),
            ("name", "Fiat"),
        ],
    ).children(FiatChildren)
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

    banks = Shield.can(
        "banks",
        "read",
        "ui",
        description="Suite bancaria Venezuela (spec 019, slice dry-run)",
        meta=[
            ("icon", "landmark"),
            ("route", "/banks"),
            ("name", "Bancos"),
            ("summary", "Configuración bancaria y pagos manuales"),
        ],
    ).children(BanksChildren)

    finance = Shield.can(
        "finance",
        "read",
        "ui",
        description="Operaciones financieras",
        meta=[
            ("icon", "chart-no-axes-combined"),
            ("route", "/finance"),
            ("name", "Finanzas"),
            ("summary", "Valores, tasas y operaciones"),
        ],
    ).children(FinanceChildren)

    inventory = Shield.can(
        "inventory",
        "read",
        "ui",
        description="Clasificación de inventario",
        meta=[
            ("icon", "boxes"),
            ("route", "/inventory"),
            ("name", "Inventario"),
            ("summary", "Elementos, categorías, etiquetas y configuración"),
        ],
    ).children(InventoryChildren)

    options = Shield.can(
        "options",
        "read",
        "ui",
        description="Configuración operativa de valores y comparaciones",
        meta=[
            ("icon", "settings-2"),
            ("route", "/options"),
            ("name", "Opciones"),
            ("summary", "Monedas y configuraciones operativas"),
        ],
    ).children(OptionsChildren)
