"""Phase 6: API, menú, palette y adaptador Drawflow."""

from __future__ import annotations

import asyncio
import importlib
import re
import sys
from datetime import datetime, timezone
from typing import Any, cast
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.security.shield.registry import permission_registry
from src.addons.automations.domain.types import VersionState
from src.addons.automations.runtime import registry
from src.addons.automations.runtime.palette import (
    build_node_palette,
    build_trigger_palette,
)
from src.addons.automations.tests.conftest import register_builtins


@pytest.fixture(autouse=True)
def _clean():
    registry.clear()
    permission_registry.clear()
    yield
    registry.clear()
    permission_registry.clear()


def load_menu_module() -> Any:
    """Importa (o recarga) el menú del addon para obtener un registro limpio."""
    from core.app.menu.extension import clear_menu_extensions

    clear_menu_extensions()
    module = sys.modules.get("src.addons.automations.menu")
    if module is None:
        return importlib.import_module("src.addons.automations.menu")
    return importlib.reload(module)


# ---------------------------------------------------------------------------
# T041 — palette desde metadata del registry
# ---------------------------------------------------------------------------


def test_palette_exposes_registered_node_metadata() -> None:
    register_builtins()
    by_type = {item.type: item for item in build_node_palette()}

    assert "javascript" in by_type
    javascript = by_type["javascript"]
    assert javascript.label == "JavaScript"
    assert javascript.input_ports == ("input",)
    assert javascript.capabilities.test is True
    assert javascript.capabilities.live is True

    schema = javascript.configuration_schema
    assert schema is not None
    properties = cast(dict[str, Any], schema["properties"])
    code_field = cast(dict[str, Any], properties["code"])
    assert code_field["type"] == "string"


def test_palette_reports_dynamic_ports_for_decision_and_merge() -> None:
    register_builtins()
    by_type = {item.type: item for item in build_node_palette()}

    assert by_type["decision"].dynamic_output_ports is True
    assert by_type["merge"].dynamic_input_ports is True
    assert by_type["finish"].output_ports == ()


def test_palette_is_empty_and_sorted_without_registrations() -> None:
    assert build_node_palette() == []
    assert build_trigger_palette() == []

    register_builtins()
    types = [item.type for item in build_node_palette()]
    assert types == sorted(types)


def test_trigger_palette_exposes_configuration_schema() -> None:
    register_builtins()
    by_type = {item.type: item for item in build_trigger_palette()}

    assert set(by_type) == {
        "manual", "chat", "cron", "webhook",
    }
    assert by_type["webhook"].configuration_schema is not None


# ---------------------------------------------------------------------------
# T038 — API protegida
# ---------------------------------------------------------------------------


def test_api_controller_declares_shield_permissions() -> None:
    from src.addons.automations.presentation.api.controller import AutomationsController

    assert getattr(AutomationsController, "__shield_context__", None) == "AutomationsAPI"

    declared: list[str] = []
    for attribute in dir(AutomationsController):
        method = getattr(AutomationsController, attribute, None)
        for spec in getattr(method, "__shield_permissions__", []):
            declared.append(spec["name"])

    assert {
        "automations.list",
        "automations.get",
        "automations.create",
        "automations.update",
        "automations.draft.read",
        "automations.draft.save",
        "automations.versions.list",
        "automations.test",
        "automations.publish",
        "automations.rollback",
        "automations.live.enable",
        "automations.live.disable",
        "automations.node_types.read",
        "automations.trigger_types.read",
        "automations.expression_functions.read",
        "automations.executions.nodes",
        "automations.executions.list",
        "automations.executions.get",
        "automations.executions.cancel",
        "automations.members.list",
        "automations.members.grant",
        "automations.members.revoke",
        "automations.templates.list",
        "automations.templates.create",
        "automations.templates.delete",
    } == set(declared)
    # `permissions` es única por (name, type): reutilizar un nombre descarta el
    # resto de los permisos del controller al escanearlo.
    assert len(declared) == len(set(declared))


@pytest.mark.asyncio
async def test_registry_endpoints_return_palette() -> None:
    from src.addons.automations.presentation.api.controller import AutomationsController

    register_builtins()
    controller = AutomationsController.__new__(AutomationsController)

    nodes = await controller.list_node_types()
    triggers = await controller.list_trigger_types()

    assert any(item["type"] == "finish" for item in nodes)
    assert any(item["type"] == "webhook" for item in triggers)


@pytest.mark.asyncio
async def test_current_user_id_rejects_anonymous_request() -> None:
    from fastapi import HTTPException

    from src.addons.automations.presentation.api.helpers import current_user_id

    class UsersStub:
        async def get_current_user_api(self, token: str, db: Any) -> tuple[Any, Any]:
            return None, "unauthenticated"

    class RequestStub:
        cookies: dict[str, str] = {}

    with pytest.raises(HTTPException) as exc:
        await current_user_id(
            cast(Any, RequestStub()), cast(Any, UsersStub()), cast(Any, None)
        )

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_current_user_id_returns_authenticated_id() -> None:
    from types import SimpleNamespace

    from src.addons.automations.presentation.api.helpers import current_user_id

    class UsersStub:
        async def get_current_user_api(self, token: str, db: Any) -> tuple[Any, Any]:
            assert token == "valid-token"
            return SimpleNamespace(id=42), None

    class RequestStub:
        cookies = {"access_token": "valid-token"}

    user_id = await current_user_id(
        cast(Any, RequestStub()), cast(Any, UsersStub()), cast(Any, None)
    )

    assert user_id == 42


# ---------------------------------------------------------------------------
# T039 — menu extension
# ---------------------------------------------------------------------------


def test_menu_extension_is_registered_for_automations() -> None:
    from core.app.menu.extension import get_menu_extensions

    load_menu_module()

    extensions = get_menu_extensions()
    assert [item.slug for item in extensions] == ["automations"]
    automations = extensions[0]
    assert automations.permission == "automations.read"
    assert automations.route == "/automations"
    assert automations.icon == "workflow"


def test_menu_extension_duplicate_slug_is_rejected() -> None:
    from core.app.menu.extension import (
        MenuExtension,
        clear_menu_extensions,
        register_menu_extension,
    )

    clear_menu_extensions()
    extension = MenuExtension(
        slug="automations", label="A", icon="workflow",
        permission="automations.read", route="/automations",
    )
    register_menu_extension(extension)
    with pytest.raises(ValueError, match="menu_extension_duplicate"):
        register_menu_extension(extension)


def test_merge_menu_extensions_injects_app_with_sidebar_entry() -> None:
    from core.app.menu.extension import merge_menu_extensions
    from src.domain.services.menu import MenuService

    load_menu_module()

    tree = merge_menu_extensions({"home": {"name": "home", "meta": []}})

    assert "automations" in tree
    assert "home" in tree
    meta = MenuService._meta_dict(tree["automations"]["meta"])
    assert meta["permission"] == "automations.read"
    assert meta["route"] == "/automations"
    assert meta["name"] == "Automatizaciones"
    child = tree["automations"]["children"]["automations.read"]
    assert child["name"] == "automations.read"
    assert MenuService._meta_dict(child["meta"])["route"] == "/automations"


def test_merge_menu_extensions_is_safe_without_registrations() -> None:
    from core.app.menu.extension import clear_menu_extensions, merge_menu_extensions

    clear_menu_extensions()
    original = {"home": {"name": "home"}}
    assert merge_menu_extensions(original) == original


# ---------------------------------------------------------------------------
# T044 — publish / rollback sobre services
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_versions_requires_ownership() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=2)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    result, error = await service.list_versions(1, uuid4())

    assert result is None
    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_rollback_creates_new_published_version_from_target() -> None:
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=1)
    service.AutomationRepository.attach_version.return_value = automation_read(owner_id=1)
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = [
        _version(1, "draft"),
        _version(2, "published"),
        _version(3, "published"),
    ]
    service.AutomationVersionRepository.create.side_effect = lambda payload: _version(
        payload.revision, payload.state
    )

    result, error = await service.rollback(1, uuid4(), 2)

    assert error is None
    assert result is not None
    created = service.AutomationVersionRepository.create.await_args.args[0]
    assert created.state == "published"
    assert created.revision == 4
    assert created.definition_json == {"nodes": [], "tag": "rev2"}
    service.AutomationRepository.attach_version.assert_awaited_once()
    assert service.AutomationRepository.attach_version.await_args.kwargs == {
        "live_enabled": False
    }


@pytest.mark.asyncio
async def test_rollback_rejects_unknown_revision() -> None:
    from src.addons.automations.domain.exceptions import VersionNotFoundError
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=1)
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = [
        _version(1, "draft")
    ]

    result, error = await service.rollback(1, uuid4(), 9)

    assert result is None
    assert isinstance(error, VersionNotFoundError)
    service.AutomationVersionRepository.create.assert_not_called()


@pytest.mark.asyncio
async def test_enable_live_requires_a_published_version() -> None:
    from src.addons.automations.domain.exceptions import LiveNotEnabledError
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=1)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    result, error = await service.enable_live(1, uuid4())

    assert result is None
    assert isinstance(error, LiveNotEnabledError)
    service.AutomationRepository.update.assert_not_called()


@pytest.mark.asyncio
async def test_enable_then_disable_live_flips_the_flag() -> None:
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    resource = automation_read(owner_id=1).model_copy(
        update={"published_version_id": 7, "is_live_enabled": False}
    )
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationRepository.update.side_effect = lambda uid, changes: resource.model_copy(
        update=changes
    )
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.get_by_id.return_value = SimpleNamespace(
        definition_json={"schema_version": 1, "nodes": [], "edges": []}
    )

    enabled, enable_error = await service.enable_live(1, resource.uid)
    assert enable_error is None
    assert enabled is not None and enabled.is_live_enabled is True

    disabled, disable_error = await service.disable_live(1, resource.uid)
    assert disable_error is None
    assert disabled is not None
    assert (disabled.is_live_enabled, disabled.status) == (False, "disabled")


# ---------------------------------------------------------------------------
# T042 / T043 / T046 — partials y template
# ---------------------------------------------------------------------------


class _AnonymousUsers:
    """`UsersService` de mentira para un partial sin sesión.

    `_partial()` se construye con `__new__` y salta el `__init__` de
    `@Services`, así que las requests sin cookie tienen que seguir teniendo un
    servicio al que preguntar. Devolver `None` es lo que hace el servicio real
    con un token ausente, y es lo que dispara el camino de "sin opciones".
    """

    async def get_current_user_api(self, token: str, db: Any) -> tuple[Any, Any]:
        return None, "unauthenticated"


def _partial(users: Any = None) -> Any:
    from src.addons.automations.presentation.partials.automations.partial import (
        AutomationsPartial,
    )

    instance = AutomationsPartial.__new__(AutomationsPartial)
    instance.UsersService = users or _AnonymousUsers()
    return instance


@pytest.mark.asyncio
async def test_partial_palette_groups_nodes_by_category() -> None:
    from src.addons.automations.presentation.partials.automations.partial import (
        AutomationsPartial,
    )

    register_builtins()
    response = await _partial().palette(cast(Any, None))

    assert response.status_code == 200
    assert "JavaScript" in response.body.decode()
    assert AutomationsPartial is not None


@pytest.mark.asyncio
async def test_partial_node_config_renders_the_fields_its_class_declares() -> None:
    """El partial no sabe qué campos tiene un tipo: se los pide."""
    register_builtins()
    response = await _partial().node_config(cast(Any, None), "javascript")

    body = response.body.decode()
    assert response.status_code == 200
    assert "JavaScript" in body
    assert "Código" in body
    assert "*" in body  # marcador de requerido
    assert "Recibe `data`" in body  # la descripción del campo


@pytest.mark.asyncio
async def test_partial_node_config_serves_a_trigger() -> None:
    """Antes un trigger recibía un 404 «nodo desconocido» de un formulario que
    sí existía: el lookup solo miraba la palette de nodos."""
    register_builtins()
    response = await _partial().node_config(cast(Any, None), "cron")

    body = response.body.decode()
    assert response.status_code == 200
    assert "Cron" in body
    assert "zona horaria" in body.lower() or "Zona horaria" in body


@pytest.mark.asyncio
async def test_partial_node_config_rejects_unknown_type() -> None:
    response = await _partial().node_config(cast(Any, None), "nope")

    assert response.status_code == 404
    assert "Tipo desconocido" in response.body.decode()


@pytest.mark.asyncio
async def test_partial_drawer_rejects_unknown_kind() -> None:
    response = await _partial().drawer(cast(Any, None), "nope")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_partial_drawer_renders_each_supported_kind() -> None:
    for kind in ("input", "output", "debug"):
        response = await _partial().drawer(cast(Any, None), kind)
        assert response.status_code == 200
        assert kind.capitalize() in response.body.decode()


def test_template_declares_read_permission_and_renders_panel() -> None:
    from src.addons.automations.presentation.pages.automations.template import (
        AutomationsTemplate,
    )

    assert getattr(AutomationsTemplate, "__shield_context__", None) == "AutomationsWEB"
    names = {
        spec["name"]
        for spec in getattr(
            AutomationsTemplate.automations_index, "__shield_permissions__", []
        )
    }
    assert "automations.read" in names


def test_template_env_carries_app_globals_so_the_panel_renders() -> None:
    """El panel extiende layouts/panel.html, que usa `_injectable` de la app."""
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    from core.lib.consts.template import CONTEXT_INJECTABLE
    from src.addons.automations.presentation.pages.automations.template import (
        AutomationsTemplate,
    )

    app_templates = Jinja2Templates(directory="src/app/web")
    app_globals: dict[str, Any] = app_templates.env.globals
    app_globals["_injectable"] = CONTEXT_INJECTABLE

    controller = AutomationsTemplate(
        template_provider=app_templates,
        app=FastAPI(),
        prefix="/automations",
        controllers_path="src/addons/automations/presentation/pages/automations",
        statics_prefix="",
        statics_path="",
    )

    html = controller.templates.get_template("automations/index.html").render()
    assert "Automatizaciones" in html


def _render_panel() -> str:
    """Renderiza el HTML del panel con los globals que la app inyecta."""
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    from core.lib.consts.template import CONTEXT_INJECTABLE
    from src.addons.automations.presentation.pages.automations.template import (
        AutomationsTemplate,
    )

    app_templates = Jinja2Templates(directory="src/app/web")
    app_globals: dict[str, Any] = app_templates.env.globals
    app_globals["_injectable"] = CONTEXT_INJECTABLE

    controller = AutomationsTemplate(
        template_provider=app_templates,
        app=FastAPI(),
        prefix="/automations",
        controllers_path="src/addons/automations/presentation/pages/automations",
        statics_prefix="",
        statics_path="",
    )
    return controller.templates.get_template("automations/index.html").render()


def _editor_source() -> str:
    """El estado del editor vive en TypeScript; el marcado solo lo enlaza."""
    from pathlib import Path

    return Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# T180 / FR-026 / FR-028 — the panel fails the build if the editor does not mount
# ---------------------------------------------------------------------------


def test_the_rendered_panel_has_no_canvas_placeholder_left() -> None:
    """The placeholder is the exact bug this bundle exists to close."""
    html = _render_panel()

    assert "se monta aquí" not in html
    # Scoped to the canvas region: `layouts/panel.html` legitimately uses
    # `placeholder` on its own search input.
    canvas = html[html.index('id="automations-canvas"') :][:800]
    assert "placeholder" not in canvas.lower()


def test_the_rendered_panel_mounts_a_real_canvas() -> None:
    html = _render_panel()

    assert 'id="automations-canvas"' in html
    assert 'data-testid="logicflow-canvas"' in html
    # A canvas with no explicit height is invisible and reports no error.
    assert 'role="application"' in html
    assert 'tabindex="0"' in html


def test_the_rendered_panel_no_longer_carries_the_retired_canvas_test_id() -> None:
    assert "drawflow-canvas" not in _render_panel()


def test_the_palette_iterates_over_the_registry_metadata() -> None:
    """The data already arrived; what was missing was the markup that paints it."""
    html = _render_panel()

    # Triggers lead, then one collapsible group per registry category.
    assert 'x-for="trigger in filteredTriggers"' in html
    assert 'x-for="group in filteredGroups"' in html
    assert 'x-for="item in group.items"' in html
    # The store filters `paletteGroups`, so a search that only hid markup would
    # still ship every node to the canvas.
    assert "this.paletteGroups" in _editor_source()
    assert "paletteQuery" in _editor_source()
    assert ':data-node-type=' in html
    assert "draggable=\"true\"" in html


def test_the_panel_renders_the_three_workspace_regions() -> None:
    """The seven zones of `ui-shell.md` became three regions.

    Command bar, builder (rail + canvas + inspector) and the execution area. The
    old layout put the flow list and the palette above the canvas, which is what
    pushed the actual editing task below the fold.
    """
    html = _render_panel()

    for marker in (
        "Guardar",              # 1. command bar
        "Publicar",
        "Probar",
        "data-testid=\"versions-toggle\"",   # rollback lives here, not in the bar
        "Nuevo",                # 2a. flow list
        'data-testid="rail"',   # 2a. left rail
        'id="automations-canvas"',       # 2b. canvas
        'data-testid="inspector"',       # 2c. inspector
        'data-testid="execution-log"',   # 3. execution area
    ):
        assert marker in html, f"missing region marker: {marker}"


def test_the_inspector_exposes_the_five_tabs() -> None:
    """The five views moved from a blocking modal to the inspector.

    `general` is now `config`; the other four kept their meaning.
    """
    html = _render_panel()

    for tab in ("config", "input", "output", "errors", "debug"):
        assert f'id="af-panel-{tab}"' in html
    assert 'role="tablist"' in html
    assert 'role="tab"' in html
    assert 'role="tabpanel"' in html
    # There is no node modal left to expose them.
    assert "node-modal-title" not in html


def test_completed_with_errors_is_distinguishable_from_failed() -> None:
    """They mean opposite things: confusing them sends users hunting a bug."""
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")

    assert "completed_with_errors:" in source
    assert "failed:" in source
    handled = re.search(r"completed_with_errors:\s*'([^']+)'", source)
    failed = re.search(r"\n\s*failed:\s*'([^']+)'", source)
    assert handled is not None and failed is not None
    assert handled.group(1) != failed.group(1)


def test_the_canvas_css_is_enqueued() -> None:
    """Without this the panel works and looks unstyled: the silent failure mode."""
    captured = _render_automations_page()

    assert "/automations-static/css/automations.css" in captured["head"]


def test_every_palette_action_is_reachable_by_keyboard() -> None:
    """A flow editor that only works with a mouse is not usable (NFR-005)."""
    html = _render_panel()

    # Palette items are buttons, not divs, so Tab reaches them and Enter fires.
    assert 'class="af-palette-item"' in html
    assert "@click=\"insertNode(" in html
    # And the absence of keyboard port wiring is announced where it is attempted.
    assert "todavía no se pueden crear con teclado" in html
    assert "ratón" in html


# ---------------------------------------------------------------------------
# The node-config partial: the 400 and the uneditable General tab
# ---------------------------------------------------------------------------


def test_the_panel_has_no_empty_htmx_attribute() -> None:
    """`hx-get=""` made htmx request the page itself, which answered 400."""
    html = _render_panel()

    assert 'hx-get=""' not in html
    assert 'hx-trigger="load"' not in html


def test_the_config_form_is_loaded_per_selection_not_on_page_load() -> None:
    """A node type is unknown until a node is picked, so page load cannot ask."""
    html = _render_panel()

    assert 'x-html="configFieldsHtml"' in html
    assert "configPartialUrl" not in html


def test_the_config_partial_path_is_not_prefixed_twice() -> None:
    """The real route is `/partials/automations/nodes/{type}/config`."""
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")
    prefix = re.search(r"CONFIG_PARTIALS = '([^']+)'", source)
    assert prefix is not None
    assert prefix.group(1) == "/partials/automations/nodes"
    assert "automations/automations" not in prefix.group(1)


def test_the_panel_surfaces_an_explicit_failure_message() -> None:
    """A panel that looks merely empty is indistinguishable from a broken one."""
    html = _render_panel()

    assert 'data-testid="editor-notice"' in html
    assert 'x-text="notice"' in html


def test_the_client_adopts_the_revision_it_just_saved() -> None:
    """Otherwise the next autosave is stale and the guard rejects our own edit.

    Regression: `persist()` only stored the response, so after creating a draft
    the client kept `expected_revision: 0` and every later save 409'd.
    """
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")
    assert "this.revision = saved.draft_revision ?? this.revision;" in source


def test_the_summary_dto_declares_the_saved_revision() -> None:
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/types.ts"
    ).read_text(encoding="utf-8")
    assert "draft_revision: number | null;" in source


@pytest.mark.asyncio
async def test_the_config_partial_renders_an_editable_field() -> None:
    """Regression: the fields were static text, so a new node was unconfigurable."""
    register_builtins()
    body = (await _partial().node_config(cast(Any, None), "javascript")).body.decode()

    assert "<textarea" in body
    assert "x-model=\"configValues['code']\"" in body
    assert "Código *" in body  # marcador de requerido
    # Numeric leaves get numeric inputs, not text boxes, and they bind with the
    # `.number` *modifier*. Esta asercion llevaba la ruta `['timeout_ms'].number`,
    # que es lo que hacia que los diez campos numericos no guardaran nada: el
    # test fijaba la forma que vio, no el comportamiento que queria.
    assert '<input type="number"' in body
    assert "x-model.number=\"configValues['timeout_ms']\"" in body


@pytest.mark.asyncio
async def test_an_optional_field_gets_an_input_and_a_repeated_one_gets_rows() -> None:
    """Pydantic emite `anyOf` para `str | None`, no `type`: se confunde con
    un campo estructurado si no se resuelve. Y un `list[BaseModel]` sí lo es:
    antes salía un aviso de que no estaba implementado."""
    register_builtins()
    body = (await _partial().node_config(cast(Any, None), "decision")).body.decode()

    assert "x-model=\"configValues['else_port']\"" in body
    assert "x-for" in body
    assert "configValues['rules']" in body
    assert "Structured editing is not implemented" not in body


@pytest.mark.asyncio
async def test_a_type_without_a_schema_says_so() -> None:
    register_builtins()
    body = (await _partial().node_config(cast(Any, None), "finish")).body.decode()

    assert "no declara configuración" in body
    assert "x-model" not in body


def _render_automations_page() -> dict[str, str]:
    """Invoca el handler y captura los scripts encolados durante el render."""
    import copy
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    from core.lib.consts.template import CONTEXT_INJECTABLE
    from src.addons.automations.presentation.pages.automations.template import (
        AutomationsTemplate,
    )

    app_templates = Jinja2Templates(directory="src/app/web")
    app_globals: dict[str, Any] = app_templates.env.globals
    app_globals["_injectable"] = CONTEXT_INJECTABLE

    controller = AutomationsTemplate(
        template_provider=app_templates,
        app=FastAPI(),
        prefix="/automations",
        controllers_path="src/addons/automations/presentation/pages/automations",
        statics_prefix="",
        statics_path="",
    )
    injected = copy.deepcopy(CONTEXT_INJECTABLE)
    env = controller.templates.env
    env_globals: dict[str, Any] = env.globals
    env_globals["_injectable"] = injected
    captured: dict[str, str] = {}

    def capture(*args: Any, **kwargs: Any) -> str:
        # `enqueue_js` limpia el dict en un finally para no filtrar tags entre
        # peticiones: hay que leerlos mientras se renderiza.
        captured["head"] = injected["head"]["scripts"] + injected["head"].get("styles", "")
        captured["body_after"] = injected["body"]["scripts_after"]
        return "rendered"

    controller.templates = cast(Any, SimpleNamespace(env=env, TemplateResponse=capture))
    controller.MenuService = cast(
        Any, SimpleNamespace(get_menu_component=AsyncMock(return_value=""))
    )
    asyncio.run(controller.automations_index(cast(Any, MagicMock())))
    return captured


def test_page_starts_alpine_after_the_components_register() -> None:
    """`index.js` arranca Alpine: debe ser el último módulo en evaluarse.

    Los `<script type=module defer>` se evalúan en orden de documento, así que
    quien llama a `Alpine.start()` dispara `alpine:init` antes de que se
    registren los componentes si va antes que ellos. Sin ese orden, ni
    `toastComponent` (app) ni `automationsEditor` (addon) quedan registrados.
    """
    captured = _render_automations_page()
    page = captured["head"] + captured["body_after"]

    assert "/app-static/ts/includes/toast.js" in page
    assert "/automations-static/ts/pages/editor.js" in page
    assert "/app-static/ts/index.js" in page
    assert page.index("/app-static/ts/includes/toast.js") < page.index("/app-static/ts/index.js")
    assert page.index("/automations-static/ts/pages/editor.js") < page.index(
        "/app-static/ts/index.js"
    )


def test_editor_script_does_not_own_an_alpine_instance() -> None:
    """El addon se engancha al Alpine de la app; no empaqueta el suyo."""
    import re
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")
    # Los comentarios explican el contrato y mencionan Alpine: se ignoran.
    code = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    code = re.sub(r"//.*", "", code)

    assert "from 'alpinejs'" not in code
    assert 'from "alpinejs"' not in code
    assert "Alpine.start()" not in code
    assert "window.Alpine" in code


def _scan_addon_permissions() -> list[Any]:
    """Escanea las fuentes del addon como hace main.py y devuelve los permisos."""
    from core.lib.register.addon_loader import discover
    from core.security.shield.shield import Shield
    from src.modules.auth.shields import AuthShieldApi, AuthShieldApp

    for manifest in discover():
        if manifest.name != "automations":
            continue
        Shield.scan(
            path=manifest.api_controllers_path,
            callback=lambda data: None,
            context="API",
            resolver=AuthShieldApi(),
        )
        for path in (manifest.template_controllers_path, manifest.partial_controllers_path):
            if path:
                Shield.scan(
                    path=path,
                    callback=lambda data: None,
                    context="WEB",
                    resolver=AuthShieldApp(),
                )

    collected: list[Any] = []

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            collected.extend(node.get("permissions", []))
            walk(node.get("childs", []))

    walk(permission_registry.to_dict().get("permissions", []))
    return collected


def test_static_api_routes_are_not_shadowed_by_the_uuid_route() -> None:
    """`/{automation_id}` no puede comerse `/node-types` ni `/trigger-types`.

    Starlette matchea en orden de registro; si la dinámica va primero, la
    literal responde 422 parseando "node-types" como UUID.
    """
    import importlib

    extract = importlib.import_module("core.lib.register.auto_router_api")._extract_route_definitions
    from src.addons.automations.presentation.api.controller import AutomationsController

    paths: list[str] = []
    for definition in extract(AutomationsController):
        raw = definition.route_path
        paths.extend(raw if isinstance(raw, list) else [raw])

    for literal in ("/node-types", "/trigger-types", "/expression-functions", "/templates"):
        assert paths.index(literal) < paths.index("/{automation_id}")


def test_every_addon_endpoint_reaches_the_registry() -> None:
    permissions = _scan_addon_permissions()
    endpoints = {
        (item["name"], item["type"])
        for item in permissions
        if item.get("context") == "AutomationsAPI"
    }

    assert len(endpoints) == 25
    assert ("automations.read", "endpoint") not in endpoints

    for context, expected in (("AutomationsPartials", 4), ("AutomationsWEB", 1)):
        got = {item["name"] for item in permissions if item.get("context") == context}
        assert len(got) == expected, f"{context}: {sorted(got)}"


def test_the_two_new_endpoints_are_registered() -> None:
    """T125: the draft read needs its own GET, not just a shared path with PUT."""
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    from core.lib.decorators.http_methods import route_registry
    from core.lib.register.addon_loader import load_addons

    route_registry.clear()
    app = FastAPI()
    load_addons(app=app, template_provider=Jinja2Templates(directory="src/app/web"))
    paths = app.openapi()["paths"]

    assert "/api/v1/automations/{automation_id}/draft" in paths
    assert "get" in paths["/api/v1/automations/{automation_id}/draft"]
    assert "put" in paths["/api/v1/automations/{automation_id}/draft"]
    assert (
        "/api/v1/automations/{automation_id}/executions/{execution_id}/nodes" in paths
    )
    assert "get" in paths["/api/v1/automations/{automation_id}/executions/{execution_id}/nodes"]


def test_addon_routes_are_registered_in_the_app() -> None:
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

    from core.lib.decorators.http_methods import route_registry
    from core.lib.register.addon_loader import load_addons

    route_registry.clear()
    app = FastAPI()
    load_addons(app=app, template_provider=Jinja2Templates(directory="src/app/web"))
    paths = set(app.openapi()["paths"])

    assert "/api/v1/automations/" in paths
    assert "/api/v1/automations/node-types" in paths
    assert "/api/v1/automations/trigger-types" in paths
    assert "/api/v1/automations/expression-functions" in paths
    assert "/api/v1/automations/{automation_id}/draft" in paths
    assert "/api/v1/automations/{automation_id}/publish" in paths
    assert "/api/v1/automations/{automation_id}/rollback" in paths
    assert "/api/v1/automations/{automation_id}/test" in paths
    assert "/api/v1/automations/{automation_id}/members" in paths
    assert "/api/v1/automations/{automation_id}/members/{member_user_id}" in paths
    assert "/automations/" in paths
    assert "/partials/automations/palette" in paths


# ---------------------------------------------------------------------------
# T039 — integración del menú con MenuService
# ---------------------------------------------------------------------------


def test_menu_filter_requires_permission_for_registered_extensions() -> None:
    from core.app.menu.extension import merge_menu_extensions
    from src.domain.services.menu import MenuService

    load_menu_module()
    service = MenuService()
    tree = merge_menu_extensions({"home": {"name": "home", "meta": []}})

    allowed = service._filter_menu_tree(tree, {"automations.read"})

    assert "automations" in allowed
    assert "automations.read" in allowed["automations"]["children"]
    assert "home" in allowed

    denied = service._filter_menu_tree(tree, set())
    assert "automations" not in denied
    assert "home" in denied


def test_menu_service_merges_registered_extensions() -> None:
    from core.app.menu.extension import merge_menu_extensions
    from src.app.context.menu import MenuShields

    load_menu_module()

    merged = merge_menu_extensions(MenuShields.to_consume())

    assert "automations" in merged
    assert merged["automations"]["name"] == "automations"


# ---------------------------------------------------------------------------
# Stubs
# ---------------------------------------------------------------------------


def automation_read(owner_id: int = 1, published_version_id: int | None = None) -> Any:
    from src.addons.automations.domain.schemas import AutomationRead, AutomationStatus

    return AutomationRead(
        uid=uuid4(),
        id=1,
        owner_id=owner_id,
        name="demo",
        slug="demo",
        description=None,
        status=AutomationStatus.DRAFT,
        draft_version_id=1,
        published_version_id=published_version_id,
        is_live_enabled=False,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def _version(revision: int, state: VersionState) -> Any:
    from src.addons.automations.domain.schemas import AutomationVersionRead

    return AutomationVersionRead(
        uid=uuid4(),
        automation_id=1,
        revision=revision,
        state=state,
        definition_json={"nodes": [], "tag": f"rev{revision}"},
        editor_state_json={},
        checksum="c" * 64,
        created_by=1,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        published_at=None,
    )
