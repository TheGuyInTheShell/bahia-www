"""El contrato de configuración de cada nodo y trigger.

Una clase es autocontenida: declara su modelo, y de ahí salen el schema que
viaja por la API, el formulario del inspector y la verificación del payload.
Estos tests fijan las tres cosas, y sobre todo que no se separen: un campo
declarado y no renderizado es un dato que el usuario no puede introducir, y un
campo renderizado y no declarado es un dato que nunca se guardará.
"""

from __future__ import annotations

import re
from typing import Any, cast

import pytest

from src.addons.automations.config import ConfigReport
from src.addons.automations.runtime import registry
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.results import error_result

# Las expresiones Alpine de un campo pueden aparecer en `x-model`, en un
# `x-for` o dentro del cuerpo de un `@click`. Buscar el nombre allí donde se
# lea `configValues` cubre los tres sin depender del atributo.
_BINDING = re.compile(r"(?:configValues|pairs|rawJson)\['([A-Za-z_][A-Za-z0-9_]*)'\]")

# Un control escribe *en el valor*, no en una propiedad del valor. `_BINDING`
# se queda con el nombre y tira lo que venga después del `]`, así que una ruta
# —`x-model="…['threshold'].number"`— puntuaba igual que un enlace correcto:
# los diez campos numéricos del addon perdían lo que se escribía y solo se
# quejaba el único que era requerido.
#
# Solo `x-model`, y solo su expresión: `@click="…splice(index, 1)"` también es
# una ruta sobre `configValues`, y esa es legítima —le quita una fila al array—.
# El editor de clave-valor indexa igual (`pairs['f'][index][0]`, plegado por
# `collectConfigBuffers`) y las filas de un repeater usan `row.<key>`.
_X_MODEL = re.compile(r"x-model(?:\.[a-z]+)*\s*=\s*\"([^\"]*)\"")
_CONFIG_PATH = re.compile(r"^\s*configValues\['[A-Za-z_][A-Za-z0-9_]*'\]\s*\.")


def suffixed_bindings(html: str) -> list[str]:
    """Bindings que escriben en una propiedad del valor en vez del valor."""
    return [
        expression
        for expression in _X_MODEL.findall(html)
        if _CONFIG_PATH.match(expression)
    ]

# Los métodos que el formulario invoca en el componente Alpine del editor.
_CALL = re.compile(r"@(?:click|change)=[\"'](?:\{)?\s*([A-Za-z_][A-Za-z0-9_]*)\(")


def form_fields(html: str) -> set[str]:
    return set(_BINDING.findall(html))


def envelope(data: list[dict[str, Any]] | None = None, error: str | None = None) -> dict:
    return {"data": data or [], "error": error}


def context(config: dict[str, Any] | None = None) -> NodeContext:
    return NodeContext(
        config=config or {},
        mode="test",
        automation_id="a-1",
        version_id="v-1",
        execution_id="e-1",
        allowed_ports=["output", "error"],
    )


def types(components: None) -> list[str]:
    return registry.list_nodes() + registry.list_triggers()


# ---------------------------------------------------------------------------
# El contrato
# ---------------------------------------------------------------------------


def test_the_registry_is_populated_from_the_manifest(components: None) -> None:
    assert registry.list_nodes(), "the manifest registered no nodes"
    assert len(registry.list_nodes()) == 10
    assert len(registry.list_triggers()) == 4


def test_every_module_in_nodes_and_triggers_is_in_the_manifest(components: None) -> None:
    """Un archivo nuevo que nadie listó se registraría solo al importarse y por
    tanto tampoco aparecería en la app: el manifest es el catálogo, y esta
    es la comprobación de que el catálogo está completo."""
    from pathlib import Path

    from src.addons.automations.manifest import MANIFEST

    declared = set(cast(list[str], MANIFEST["node_modules"]))
    for folder in ("nodes", "triggers"):
        root = Path("src/addons/automations") / folder
        for path in root.glob("*.py"):
            if path.stem.startswith(("_", "base")) or path.stem == "__init__":
                continue
            module = f"src.addons.automations.{folder}.{path.stem}"
            assert module in declared, f"{module} is not in node_modules"


def test_every_component_owns_its_form_schema_and_verification(components: None) -> None:
    for name in types(components):
        handler = registry.resolve_handler(name)

        schema = handler.config_schema()
        assert schema is None or isinstance(schema, dict), name

        # Verificar nunca lanza: un payload raro es un reporte inválido, no una
        # excepción. El partial y `compile_graph` asumen eso.
        for payload in ({}, None, [], "nope", 3):
            assert isinstance(handler.config_verify_payload(payload), ConfigReport), name

        # Sin campos requeridos, una config vacía tiene que ser válida. Con
        # ellos, no: `decision.rules` es de verdad obligatorio y un `decision`
        # sin reglas no es un `decision`.
        if schema is not None and not schema.get("required"):
            report = handler.config_verify_payload({})
            assert report.valid, f"{name} rejects an empty config: {report.fields}"


def test_a_component_without_a_model_says_so_instead_of_faking_a_field(
    components: None,
) -> None:
    from fastcore.xml import to_xml

    finish = registry.resolve_handler("finish")
    assert finish.config_schema() is None
    assert "no declara configuración" in to_xml(finish.config_form_render())


# ---------------------------------------------------------------------------
# El formulario no puede separarse del schema
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", [
    "finish", "decision", "delay", "retry", "loop", "merge",
    "filter_transform", "javascript", "http_request", "telegram_send",
    "manual", "chat", "cron", "webhook",
])
def test_the_form_renders_exactly_the_fields_the_schema_declares(
    components: None, name: str
) -> None:
    """La deriva que importa: un campo del schema que el formulario no pinta
    es un dato que el usuario no puede meter, y uno pintado que el schema no
    declara es un dato que se pierde al guardar."""
    from fastcore.xml import to_xml

    handler = registry.resolve_handler(name)
    schema = handler.config_schema()
    declared = set(cast(dict[str, Any], schema.get("properties", {}))) if schema else set()
    rendered = form_fields(to_xml(handler.config_form_render()))

    assert rendered == declared, f"{name}: only in schema {declared - rendered}, only in form {rendered - declared}"


@pytest.mark.parametrize("name", [
    "finish", "decision", "delay", "retry", "loop", "merge",
    "filter_transform", "javascript", "http_request", "telegram_send",
    "manual", "chat", "cron", "webhook",
])
def test_no_control_writes_into_a_property_of_the_value(
    components: None, name: str
) -> None:
    """Que un campo aparezca en el formulario es otra cosa que que se pueda
    escribir en él.

    `x-model` toma una *expresión*, así que `configValues['x'].number` le dice a
    Alpine que escriba en la propiedad `number` de `configValues['x']` — que no
    existe. El campo se ve, acepta el foco y no guarda nada; y para un campo
    requerido la validación no deja de decir que falta. El casteo a número es el
    *modificador* `x-model.number`, y por `type="number"` Alpine no lo infiere.
    """
    from fastcore.xml import to_xml

    handler = registry.resolve_handler(name)
    assert suffixed_bindings(to_xml(handler.config_form_render())) == []


def test_a_number_control_binds_the_value_with_the_number_modifier(
    components: None,
) -> None:
    """El positivo del caso anterior: si el arreglo fuera "no hay nada que
    reprobar" el test anterior pasaría siempre."""
    from fastcore.xml import to_xml

    body = to_xml(registry.resolve_handler("delay").config_form_render())
    assert "x-model.number=\"configValues['seconds']\"" in body


def test_every_top_level_field_has_an_expression_toggle(components: None) -> None:
    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("http_request").config_form_render())

    for field in ("method", "url", "headers", "params", "body", "timeout_seconds"):
        assert f"toggleExpression('{field}')" in html
        assert f"expressionSources['{field}']" in html


@pytest.mark.parametrize("name", [
    "decision", "delay", "retry", "loop", "merge",
    "filter_transform", "javascript", "http_request", "telegram_send",
    "manual", "chat", "cron", "webhook",
])
def test_every_field_carries_a_label_and_a_description(components: None, name: str) -> None:
    """Un campo sin descripción se llama `event_key_field` y no dice qué hacer
    con él. La descripción es la documentación, y aquí no hay API de docs."""
    handler = registry.resolve_handler(name)
    schema = handler.config_schema()
    assert schema is not None
    properties = cast(dict[str, dict[str, Any]], schema.get("properties", {}))
    for field, spec in properties.items():
        assert spec.get("description"), f"{name}.{field} has no description"
        assert spec.get("title"), f"{name}.{field} has no title"


# ---------------------------------------------------------------------------
# Los widgets: lo que antes era un callejón sin salida
# ---------------------------------------------------------------------------


def test_a_repeated_object_is_editable_instead_of_refused(components: None) -> None:
    """`rules` y `operations` devolvían «structured editing is not
    implemented». Ahora son filas repetibles con un control por propiedad."""
    from fastcore.xml import to_xml

    for name in ("decision", "filter_transform"):
        html = to_xml(registry.resolve_handler(name).config_form_render())
        assert "x-for" in html, name
        assert "+ Añadir" in html, name
        assert "Structured editing is not implemented" not in html, name

    rules = registry.resolve_handler("decision").config_form_render()
    assert rules is not None


def test_a_dict_is_a_key_value_editor(components: None) -> None:
    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("http_request").config_form_render())
    assert "x-for" in html
    assert "pairs['headers']" in html
    # The key and the value bind straight to the row, and deleting takes the
    # index: a grid that syncs on change is a grid whose rows fight each other.
    assert "x-model=\"pairs['headers'][index][0]\"" in html
    assert "x-model=\"pairs['headers'][index][1]\"" in html
    assert "dropPair('headers', index)" in html
    assert "addPair" in html


def test_the_key_value_editor_never_reads_a_key_to_find_its_row(components: None) -> None:
    """Regression: `setPair(field, key, value)` wrote `value` into the key slot,
    so typing a key replaced it with the value column and typing a value copied
    itself into the key column.

    The rows are found by index, and `x-model` already keeps them current, so
    there is nothing left for a handler to do — and nothing left to get wrong.
    """
    from pathlib import Path

    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("http_request").config_form_render())
    assert "setPair" not in html

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")
    assert "setPair" not in source
    assert "dropPair(field: string, index: number)" in source


def test_an_unmodelled_object_is_json(components: None) -> None:
    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("http_request").config_form_render())
    assert "rawJson['body']" in html


def test_a_closed_set_is_a_select_not_a_text_box(components: None) -> None:
    """`http.method` era un textarea de cuatro filas para escribir GET."""
    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("http_request").config_form_render())
    assert "<select" in html
    assert "configValues['method']" in html


def test_limits_reach_the_input(components: None) -> None:
    from fastcore.xml import to_xml

    html = to_xml(registry.resolve_handler("retry").config_form_render())
    assert 'min="1"' in html and 'max="10"' in html


# ---------------------------------------------------------------------------
# La verificación
# ---------------------------------------------------------------------------


def test_a_valid_payload_comes_back_normalized(components: None) -> None:
    """Un cliente de API puede mandar lo mínimo y recibir la config completa:
    los defaults del modelo son la documentacion ejecutable de lo opcional."""
    report = registry.resolve_handler("http_request").config_verify_payload(
        {"url": "https://example.com/datos"}
    )
    assert report.valid, report.fields
    assert report.config is not None
    assert report.config["method"] == "GET"
    assert report.config["headers"] == {}
    assert report.config["parse_json"] is True


def test_an_invalid_payload_names_the_field(components: None) -> None:
    report = registry.resolve_handler("javascript").config_verify_payload({"code": ""})
    assert not report.valid
    assert report.config is None
    assert "code" in report.fields


def test_a_field_out_of_range_names_the_field(components: None) -> None:
    report = registry.resolve_handler("delay").config_verify_payload({"seconds": 99999})
    assert not report.valid
    assert "seconds" in report.fields


def test_a_closed_set_rejects_a_value_outside_it(components: None) -> None:
    report = registry.resolve_handler("http_request").config_verify_payload(
        {"url": "https://e.com", "method": "FETCH"}
    )
    assert not report.valid
    assert "method" in report.fields


def test_a_non_object_is_rejected(components: None) -> None:
    report = registry.resolve_handler("http_request").config_verify_payload("nope")
    assert not report.valid


# ---------------------------------------------------------------------------
# El otro lado del cable
# ---------------------------------------------------------------------------


def test_every_method_the_form_calls_exists_in_the_editor() -> None:
    """El formulario se compone en Python y se enlaza en TypeScript, y los dos
    se renombran por separado. Este test es el que falla cuando uno cambia y el
    otro no: un `addPair` que el editor ya no expone deja un campo que parece
    editable y no guarda nada."""
    from pathlib import Path

    from fastcore.xml import to_xml

    from src.addons.automations.tests.conftest import builtin_modules

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")

    called: set[str] = set()
    for module in builtin_modules():
        import importlib

        imported = importlib.import_module(module)
        component = getattr(imported, "NODE", None) or getattr(imported, "TRIGGER", None)
        assert component is not None
        called |= set(_CALL.findall(to_xml(component.config_form_render())))

    assert called, "no form emitted a call, so this test proves nothing"
    for name in sorted(called):
        assert re.search(rf"\b{name}\b", source), f"the form calls {name}() and the editor has no such member"


def test_the_state_the_form_binds_to_is_declared_in_the_editor() -> None:
    from pathlib import Path

    assert "pairs: {} as Record" in Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")
    assert "rawJson: {} as Record" in Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")


def test_expression_form_bindings_have_editor_state_and_actions() -> None:
    from pathlib import Path

    source = Path(
        "src/addons/automations/presentation/assets/ts/pages/editor.ts"
    ).read_text(encoding="utf-8")

    assert "expressionSources: {} as Record" in source
    assert "toggleExpression(field: string)" in source
    assert "insertExpression(field: string, path: string)" in source
    assert "expressionPaths(): string[]" in source


# ---------------------------------------------------------------------------
# execute: una config inválida es un error, no una excepción
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_every_node_reports_a_bad_config_instead_of_raising(
    components: None,
) -> None:
    """Una config que no es un objeto la rechaza todo menos `finish`, que no
    declara modelo y por eso se lo come. Lo que importa es que ninguno lance:
    un `execute` que revienta tumba la ejecución entera, y una config mala es
    un error del nodo, no una excepción del runtime."""
    for name in set(registry.list_nodes()) - {"finish"}:
        handler = registry.get_node(name)
        broken = cast(NodeContext, {**context(), "config": "not a config"})
        result = await handler.execute(broken, cast(Any, envelope()))
        assert isinstance(result, dict), name
        assert result["error_type"] is not None, f"{name} accepted a bad config"


@pytest.mark.asyncio
async def test_every_node_returns_a_result_for_an_empty_valid_config(
    components: None,
) -> None:
    """Con la config por defecto un nodo debe responder, no reventar. `http`
    y `telegram` sin destino no pueden completarse: se les inyecta un cliente
    en sus propios tests."""
    skipped = {"http_request", "telegram_send"}
    for name in set(registry.list_nodes()) - skipped:
        handler = registry.get_node(name)
        result = await handler.execute(context(), cast(Any, envelope()))
        assert isinstance(result, dict), name
