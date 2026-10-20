"""Manifiesto del addon automations (spec 020, addon-lifecycle.md).

La ruta física del addon es `src/addons/automations/`. Las fuentes de
presentación se declaran aquí para que el loader genérico las registre.
"""

MANIFEST: dict[str, object] = {
    "name": "automations",
    "version": "0.1.0",
    "enabled": True,
    "entrypoint": "src.addons.automations.addon",
    "route_prefix": "/automations",
    "menu_extension": "automations.menu",
    "model_modules": (
        "src.addons.automations.domain.models",
    ),
    "node_modules": (
        # Un módulo por componente, en este orden. El loader solo los importa
        # (addon_loader.register_node_modules), así que cada uno se registra al
        # importarse: esta tupla *es* el catálogo de nodos y triggers, y un
        # módulo roto deja el resto en pie.
        "src.addons.automations.nodes.finish",
        "src.addons.automations.nodes.decision",
        "src.addons.automations.nodes.delay",
        "src.addons.automations.nodes.retry",
        "src.addons.automations.nodes.loop",
        "src.addons.automations.nodes.merge",
        "src.addons.automations.nodes.filter_transform",
        "src.addons.automations.nodes.javascript",
        "src.addons.automations.nodes.http",
        "src.addons.automations.nodes.telegram",
        "src.addons.automations.triggers.manual",
        "src.addons.automations.triggers.chat",
        "src.addons.automations.triggers.cron",
        "src.addons.automations.triggers.webhook",
    ),
    "api_controllers_path": "src/addons/automations/presentation/api",
    "template_controllers_path": "src/addons/automations/presentation/pages/automations",
    "partial_controllers_path": "src/addons/automations/presentation/partials/automations",
    "static_prefix": "/automations-static",
    "static_path": "src/addons/automations/web/out",
}
