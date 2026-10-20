"""Contrato de configuración de nodos y triggers.

Un componente —nodo o trigger— es autocontenido: declara su modelo pydantic y
de ahí salen las tres piezas que el resto del addon consume.

- `config_schema()`          la especificación, servible por API
- `config_form_render()`     el formulario, compuesto con `fastcore.xml`
- `config_verify_payload()`  la verificación de lo que el formulario envía

El orden importa: el formulario se renderiza *desde* el schema y el payload se
verifica *contra* él. Un solo documento, tres consumidores, y los widgets que
cada tipo pide viajan en el propio `Field` (`json_schema_extra={"ui": ...}`) de
modo que el schema servido documenta a la vez qué se valida y cómo se edita.

`ui` reconoce, para un `select`: `widget`, `any_label` (la primera opción, que
además es el valor "cualquiera") y `unavailable_note` (por qué la lista está
corta). De dónde salen las opciones no lo dice el schema: las declara un
`OptionsFrom` en el `Annotated` del campo, y el schema solo dice que es un
selector.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, cast

from fastcore.xml import (
    Div,
    Button,
    H3,
    Input,
    Label,
    Option,
    P,
    Select,
    Span,
    Template,
    Textarea,
)
from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

SCALAR_TYPES = frozenset({"string", "integer", "number", "boolean"})
KNOWN_TYPES = SCALAR_TYPES | {"array", "object"}

# Un `$ref` a otro `$defs` más de esto es un ciclo: se corta en lugar de
# colgarse. Ningún modelo de configuración llega a dos niveles.
_MAX_REF_DEPTH = 5


@dataclass(frozen=True)
class ConfigReport:
    """El veredicto sobre un payload: qué campo falló y la config normalizada.

    `config` es `None` cuando algo no cuadra, así que `valid` no necesita un
    campo más. `None` es la única forma de estar inválido: no existe un caso en
    el que haya errores y aun así valga.
    """

    fields: dict[str, str]
    config: dict[str, object] | None

    @property
    def valid(self) -> bool:
        return self.config is not None


# ---------------------------------------------------------------------------
# Lectura del JSON Schema
# ---------------------------------------------------------------------------


def _defs_of(schema: dict[str, object] | None) -> dict[str, dict[str, object]]:
    if not schema:
        return {}
    raw = schema.get("$defs")
    if not isinstance(raw, dict):
        return {}
    return {
        str(name): cast("dict[str, object]", spec)
        for name, spec in raw.items()
        if isinstance(spec, dict)
    }


def _resolve(
    spec: dict[str, object], defs: dict[str, dict[str, object]], depth: int = 0
) -> dict[str, object]:
    """Sigue un `$ref` hasta su `$defs`. Sin esto, un `BaseModel` anidado —el
    caso de `decision.rules`— llega al formulario como un agujero."""
    ref = spec.get("$ref")
    if not isinstance(ref, str) or depth >= _MAX_REF_DEPTH:
        return spec
    target = defs.get(ref.rsplit("/", 1)[-1])
    if target is None:
        return spec
    return _resolve(
        {**target, **{k: v for k, v in spec.items() if k != "$ref"}}, defs, depth + 1
    )


def _declared_type(spec: dict[str, object]) -> str | None:
    """El tipo declarado, resolviendo el `anyOf` que pydantic emite para
    `str | None`. Sin esto, un campo opcional se confundiría con uno
    estructurado y no recibiría un input."""
    declared = spec.get("type")
    if isinstance(declared, str) and declared in KNOWN_TYPES:
        return declared
    if isinstance(declared, list):
        for item in declared:
            if isinstance(item, str) and item in KNOWN_TYPES:
                return item
        return None
    for key in ("anyOf", "oneOf", "allOf"):
        branches = spec.get(key)
        if not isinstance(branches, list):
            continue
        for branch in branches:
            if isinstance(branch, dict):
                nested = _declared_type({str(k): v for k, v in branch.items()})
                if nested is not None:
                    return nested
    return None


def _enum_values(spec: dict[str, object]) -> list[str]:
    raw = spec.get("enum")
    return [str(item) for item in raw] if isinstance(raw, list) else []


# Una opción de un `select`: el valor que se guarda y lo que se lee.
Choice = dict[str, str]

# El contrato del proveedor: recibe el usuario y devuelve sus opciones ya en
# forma de `Choice`. Declararlo asi, en vez de `Callable[..., Any]`, es lo que
# hace que un proveedor que cambia de firma se note al escribirlo y no al
# ejecutar el formulario.
OptionsProvider = Callable[[int], Awaitable[list[Choice]]]


class OptionsFrom:
    """Metadata de un campo cuyas opciones salen de una función.

    Viaja en `Annotated`, al lado del `Field(...)` y en ningun otro sitio. **No**
    es un `FieldInfo` y no debe usarse como default: `FieldInfo` tiene
    `__slots__`, así que no admite atributos nuevos — por eso el proveedor no
    puede colgarse del `FieldInfo` que devuelve `Field()` — y asignar uno a una
    ranura tipada es un error de tipo que Pylance y `ty` rechazan los dos.
    `Annotated` es la via que pydantic sanciona para metadata extra, y de paso
    deja el default del campo siendo el valor que de verdad es.
    """

    __slots__ = ("provider",)

    def __init__(self, provider: OptionsProvider) -> None:
        self.provider = provider


def _provider_of(field: FieldInfo) -> OptionsProvider | None:
    """El proveedor que declara un campo, si declara alguno.

    La metadata de `Annotated` que no es `FieldInfo` queda en
    `FieldInfo.metadata`, que es donde `OptionsFrom` sobrevive a la construccion
    del modelo.
    """
    for item in field.metadata:
        if isinstance(item, OptionsFrom):
            return item.provider
    return None


async def resolve_choices(
    model: type[BaseModel] | None,
    user_id: int,
) -> dict[str, list[Choice]]:
    """Las opciones dinámicas de un modelo, campo por campo.

    Solo atiende los campos declarados con `OptionsFrom`, cuyos proveedores son
    funciones async que reciben el usuario y devuelven `[{value, label}]`. Un
    campo normal no aparece en el resultado: sus opciones salen del `enum` del
    schema, que es estático y no necesita ninguna consulta.

    Un campo con proveedor **siempre** aparece, aunque su lista salga vacía: así
    el formulario lo pinta siempre como selector — con su opción "cualquiera" y
    la nota — en vez de degradar a un input de texto según haya sesión o no. El
    mismo campo renderizándose de dos formas según quién lo pida es
    exactamente lo que hace que un fallo pase desapercibido.

    Un proveedor que falla **no** propaga: el campo degrada a su opción
    "cualquiera" con una nota, porque un selector vacío es peor que un selector
    corto.
    """
    if model is None:
        return {}
    resolved: dict[str, list[Choice]] = {}
    for name, field in model.model_fields.items():
        provider = _provider_of(field)
        if provider is None:
            continue
        if not user_id:
            # Sin sesión no hay nada que preguntar, y es el mismo caso que un
            # proveedor que no devolvió nada: lista vacía, no campo olvidado.
            resolved[name] = []
            continue
        try:
            options = await provider(user_id)
        except Exception:  # noqa: BLE001 — degradar es el contrato, no fallar
            resolved[name] = []
            continue

        resolved[name] = [
            {"value": str(item["value"]), "label": str(item.get("label", item["value"]))}
            for item in options
            if isinstance(item, dict) and "value" in item
        ]
    return resolved


def _ui(spec: dict[str, object]) -> dict[str, object]:
    raw = spec.get("ui")
    return {str(k): v for k, v in raw.items()} if isinstance(raw, dict) else {}


def _constraints(spec: dict[str, object]) -> dict[str, object]:
    """Los límites del schema como atributos de input, para que el navegador
    rechace lo que pydantic iba a rechazar un round-trip después."""
    out: dict[str, object] = {}
    for source, target in (
        ("minimum", "min"),
        ("maximum", "max"),
        ("minLength", "minlength"),
        ("maxLength", "maxlength"),
    ):
        value = spec.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[target] = value
    return out


def _required(schema: dict[str, object] | None) -> list[str]:
    if not schema:
        return []
    raw = schema.get("required")
    return [str(item) for item in raw] if isinstance(raw, list) else []


def _properties(
    schema: dict[str, object] | None, defs: dict[str, dict[str, object]]
) -> dict[str, dict[str, object]]:
    if not schema:
        return {}
    raw = schema.get("properties")
    if not isinstance(raw, dict):
        return {}
    return {
        str(name): _resolve(cast("dict[str, object]", spec), defs)
        for name, spec in raw.items()
        if isinstance(spec, dict)
    }


def _blank(spec: dict[str, object]) -> object:
    """El valor de una fila nueva. Sale del `default` del schema y, si no hay,
    del tipo: un repeater que arranca con `''` en un campo numérico produce un
    payload que pydantic rechaza al primer guardado."""
    if "default" in spec:
        return spec["default"]
    scalar = _declared_type(spec)
    if scalar == "boolean":
        return False
    if scalar in ("integer", "number"):
        return 0
    if scalar == "array":
        return []
    if scalar == "object":
        return {}
    choices = _enum_values(spec)
    return choices[0] if choices else ""


# ---------------------------------------------------------------------------
# Controles
# ---------------------------------------------------------------------------


def _select_control(
    model: str, options: Sequence[Choice], *, cls: str = "select select-sm w-full"
) -> Any:
    return Select(
        *(Option(item["label"], value=item["value"]) for item in options),
        **{"x-model": model},
        cls=cls,
    )


def _scalar_control(
    model: str, spec: dict[str, object], choices: Sequence[Choice] | None = None
) -> Any:
    # `declared` y `choices` son fuentes distintas: el `enum` del schema (fijo,
    # viene de un `Literal`) y las opciones resueltas de un `OptionsFrom` (las
    # del usuario). Reescribir `choices` con el enum las borraba — y un
    # desplegable vacío sin decir nada es peor que un input de texto.

    declared = _enum_values(spec)
    scalar = _declared_type(spec)
    hint = _ui(spec)
    widget = str(hint.get("widget", ""))
    limits = _constraints(spec)

    if widget == "select" and choices is not None and not declared:
        # Un `select` cuyas opciones no son un `enum` del schema —las de un
        # `OptionsFrom`—. Sin este caso caía en el input de texto de abajo y el
        # `widget` que el campo declaraba no hacía nada: un selector que parece
        # un selector y no lo es, que es la forma más costosa de fallar.
        #
        # `any_label` es lo que evita el desplegable vacío: la primera opción
        # vale `""`, que es como estos campos codifican "no me importa" —
        # cualquier gestor, cualquier estado. El campo sigue siendo utilizable
        # aunque el provider fallen o el usuario no tenga nada que elegir.
        any_label = str(hint.get("any_label", ""))
        options = ([{"value": "", "label": any_label}] if any_label else []) + list(choices)
        return _select_control(model, options)

    if declared:
        return _select_control(model, [{"value": c, "label": c} for c in declared])
    if scalar == "boolean":
        return Input(
            type="checkbox", **{"x-model": model}, cls="checkbox checkbox-sm"
        )
    if scalar in ("integer", "number"):
        # `x-model.number` es el *modificador* de Alpine, no un sufijo de ruta.
        # Como ruta —`x-model="…['threshold'].number"`— le decía a Alpine que
        # escribiera en la propiedad `number` de un número, que es `undefined`:
        # el campo nunca llegaba a ser número y un campo requerido se quejaba de
        # "obligatorio" para siempre. El casteo vive en el modificador
        # (`alpinejs/dist/module.esm.js`, `modifiers.includes("number")`); por
        # `type="number"` Alpine no lo infiere.
        return Input(
            type="number",
            **{"x-model.number": model, "step": "any", **limits},
            cls="input input-sm w-full font-mono",
        )
    if widget == "password":
        return Input(
            type="password",
            **{"x-model": model, **limits},
            cls="input input-sm w-full font-mono",
        )
    # Un `string` es un input de una línea salvo que el tipo pida más: código,
    # JSON y mensajes se escriben multilínea, y una URL o un nombre de puerto
    # no. El tipo de widget lo dice el `Field`, no una heurística sobre el
    # schema: adivinar por `format` convertía media URL en un textarea.
    if widget in ("code", "json", "textarea"):
        return Textarea(
            *(),
            **{
                "x-model": model,
                "rows": int(cast(str | int, hint.get("rows", 10))),
                **limits,
            },
            cls="textarea textarea-sm w-full font-mono",
        )
    return Input(
        type="text",
        **{"x-model": model, "placeholder": str(hint.get("placeholder", "")), **limits},
        cls="input input-sm w-full font-mono",
    )


def _strings_control(field: str, spec: dict[str, object]) -> Any:
    """`list[str]`: un input por elemento. `branches` de `merge` son tres
    palabras, no tres objetos — un repeater de objetos ahí sería ruido."""
    return Div(
        Template(
            Div(
                Input(
                    type="text",
                    **{
                        "x-model": "item",
                        "placeholder": str(_ui(spec).get("placeholder", "")),
                    },
                    cls="input input-sm w-full font-mono",
                ),
                Span(
                    "×",
                    **{"@click": f"configValues['{field}'].splice(index, 1)"},
                    cls="btn btn-ghost btn-xs text-error",
                ),
                cls="flex items-center gap-1 mb-1",
            ),
            **{
                "x-for": f"(item, index) in (configValues['{field}'] ?? [])",
                ":key": "index",
            },
        ),
        Span(
            "+ Añadir",
            **{
                "@click": f"(configValues['{field}'] ??= []).push('')",
                "class": "btn btn-ghost btn-xs",
            },
        ),
        cls="mt-1",
    )


def _repeater_control(
    field: str, spec: dict[str, object], defs: dict[str, dict[str, object]]
) -> Any:
    """`list[BaseModel]`: una fila por elemento, con un control por propiedad
    del submodelo. Sustituye al aviso de «structured editing is not
    implemented» que `decision.rules` y `filter_transform.operations` devolvían.
    """
    items = spec.get("items")
    row_spec = (
        _resolve(cast("dict[str, object]", items), defs) if isinstance(items, dict) else {}
    )
    row_fields = _properties(row_spec, defs)
    row_required = _required(row_spec)
    if not row_fields:
        return _json_control(field)

    blank = ", ".join(
        f'{key}: {_json_value(_blank(sub))}' for key, sub in row_fields.items()
    )
    cells = [
        Div(
            Label(
                Span(f"{str(sub.get('title') or key)}{' *' if key in row_required else ''}"),
                cls="block text-[10px] font-medium opacity-70 mb-0.5",
            ),
            Div(_scalar_control(f"row.{key}", sub), cls="min-w-0"),
            cls="flex-1 min-w-0",
        )
        for key, sub in row_fields.items()
    ]
    return Div(
        Template(
            Div(
                *cells,
                Span(
                    "×",
                    **{"@click": f"configValues['{field}'].splice(index, 1)"},
                    cls="btn btn-ghost btn-xs text-error self-end mb-1",
                ),
                cls="flex items-end gap-1 mb-1",
            ),
            **{
                "x-for": f"(row, index) in (configValues['{field}'] ?? [])",
                ":key": "index",
            },
        ),
        Span(
            "+ Añadir",
            **{
                "@click": f"(configValues['{field}'] ??= []).push({{{blank}}})",
                "class": "btn btn-ghost btn-xs",
            },
        ),
        cls="mt-1",
    )


def _keyvalue_control(field: str, spec: dict[str, object]) -> Any:
    """`dict[str, X]`: dos inputs por fila sobre las claves reales del objeto.

    `x-model` escribe en el par directamente y `collectConfigBuffers()` lo lee
    al aplicar, así que la fila no necesita sincronizar nada a mano. Lo que sí
    necesita es el índice: borrar por clave se llevaría dos filas cuando dos
    comparten clave, y una clave repetida es justo lo que el usuario está a
    punto de arreglar."""
    rows = f"pairs['{field}']"
    return Div(
        Template(
            Div(
                Input(
                    type="text",
                    **{"x-model": f"{rows}[index][0]", "placeholder": "clave"},
                    cls="input input-xs w-1/3 font-mono",
                ),
                Input(
                    type="text",
                    **{"x-model": f"{rows}[index][1]", "placeholder": "valor"},
                    cls="input input-xs flex-1 font-mono",
                ),
                Span(
                    "×",
                    **{"@click": f"dropPair('{field}', index)"},
                    cls="btn btn-ghost btn-xs text-error",
                ),
                cls="flex items-center gap-1 mb-1",
            ),
            **{"x-for": f"(pair, index) in {rows}", ":key": "index"},
        ),
        Span(
            "+ Añadir",
            **{"@click": f"addPair('{field}')", "class": "btn btn-ghost btn-xs"},
        ),
        cls="mt-1",
    )


def _json_control(field: str) -> Any:
    """JSON en crudo. Un cuerpo HTTP o los kwargs de un cron se editan aquí en
    vez de bloquear el guardado por no saber describirlos mejor."""
    return Textarea(
        *(),
        **{
            "x-model": f"rawJson['{field}']",
            "rows": 6,
            "x-init": f"rawJson['{field}'] = stringify(configValues['{field}'])",
            "@change": f"parseJson('{field}')",
        },
        cls="textarea textarea-sm w-full font-mono",
    )


def _control(
    field: str,
    model: str,
    spec: dict[str, object],
    defs: dict[str, dict[str, object]],
    choices: Sequence[Choice] | None = None,
) -> Any:
    """Un control por propiedad.

    Recibe el nombre del campo *y* la expresión Alpine porque un repeater
    reutiliza estos mismos controles con `row.campo` en vez de
    `configValues['…']`."""
    scalar = _declared_type(spec)
    if _enum_values(spec) or scalar in SCALAR_TYPES:
        return _scalar_control(model, spec, choices)
    if scalar == "array":
        items = spec.get("items")
        resolved = (
            _resolve(cast("dict[str, object]", items), defs) if isinstance(items, dict) else {}
        )
        if _declared_type(resolved) == "object" and _properties(resolved, defs):
            return _repeater_control(field, spec, defs)
        return _strings_control(field, spec)
    if scalar == "object":
        extra = spec.get("additionalProperties")
        if isinstance(extra, dict) or _ui(spec).get("widget") == "keyvalue":
            return _keyvalue_control(field, spec)
    return _json_control(field)


def _field(
    name: str,
    spec: dict[str, object],
    required: list[str],
    defs: dict[str, dict[str, object]],
    choices: Sequence[Choice] | None = None,
) -> Any:
    label = str(spec.get("title") or name)
    described = str(spec.get("description") or "")
    hint = _ui(spec)
    return Div(
        Label(
            Span(f"{label}{' *' if name in required else ''}"),
            cls="block text-xs font-medium",
        ),
        P(described, cls="text-[10px] opacity-50"),
        Div(
            Div(
                Div(
                    _control(name, f"configValues['{name}']", spec, defs, choices),
                    **{"x-show": f"!isExpressionField('{name}')"},
                    cls="flex-1 min-w-0",
                ),
                Div(
                    Input(
                        type="text",
                        **{
                            "x-model": f"expressionSources['{name}']",
                            "placeholder": "{{ $data.campo }}",
                        },
                        cls="input input-sm w-full font-mono",
                    ),
                    Div(
                        Span("Campos de entrada", cls="text-[10px] opacity-60"),
                        Template(
                            Button(
                                Span("{{ path }}", **{"x-text": "path"}),
                                type="button",
                                **{"@click": f"insertExpression('{name}', path)"},
                                cls="btn btn-ghost btn-xs font-mono justify-start",
                            ),
                            **{"x-for": "path in expressionPaths()", ":key": "path"},
                        ),
                        **{
                            "x-show": f"isExpressionField('{name}') && expressionPaths().length > 0",
                            "x-cloak": True,
                        },
                        cls="mt-1 flex flex-col gap-0.5",
                    ),
                    **{"x-show": f"isExpressionField('{name}')", "x-cloak": True},
                    cls="flex-1 min-w-0",
                ),
                Button(
                    "fx",
                    type="button",
                    title="Usar una expresión",
                    **{
                        "@click": f"toggleExpression('{name}')",
                        ":aria-pressed": f"isExpressionField('{name}')",
                        "data-expression-field": name,
                    },
                    cls="btn btn-ghost btn-xs font-mono",
                ),
                cls="flex items-start gap-1",
            ),
            cls="mt-1",
        ),
        (
            # Un selector dinámico que se quedó sin opciones: el proveedor no
            # devolvió nada, o falló. `any_label` es el marcador porque es
            # justamente lo que hace que el campo siga siendo usable — sin él
            # un select vacío no tendría ni la opción de "cualquiera". La nota
            # explica por qué la lista está corta en vez de dejar un
            # desplegable a medio hacer.
            P(
                str(hint.get("unavailable_note", "No se pudo cargar la lista.")),
                cls="text-[10px] text-warning mt-1",
            )
            if choices is not None and not choices and hint.get("any_label")
            else None
        ),
        Span(
            "",
            **{
                "x-show": f"configFieldErrors['{name}']",
                "x-text": f"configFieldErrors['{name}']",
            },
            cls="text-error text-xs",
        ),
        cls="mb-3",
    )


def _json_value(value: object) -> str:
    """Un literal JS para el `@click` de «+ Añadir» de un repeater."""
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return "null"


def _field_errors(exc: ValidationError) -> dict[str, str]:
    """Un mensaje por campo, listo para `configFieldErrors`. El `loc` de
    pydantic es una tupla: la primera parte es el campo y el resto el índice
    dentro de un repeater, que el formulario ya sabe colocar."""
    errors: dict[str, str] = {}
    for error in exc.errors():
        loc = error.get("loc") or ()
        key = str(loc[0]) if loc else ""
        if key and key not in errors:
            errors[key] = str(error.get("msg", "valor inválido"))
    return errors


class ConfigurableMixin:
    """Lo que un nodo y un trigger comparten: un modelo y sus tres vistas.

    Los subclases añaden sus puertos, su `execute` o su `normalize`. Aquí no hay
    nada de un tipo concreto, que es lo que permite que `partial.py` y la API
    traten a los catorce igual.
    """

    # Defaults vacíos a propósito: una clase que olvide declarar `type` o
    # `label` falla en el decorador diciendo cuál falta, no con un
    # `AttributeError` desde la construcción de la definición.
    type: ClassVar[str] = ""
    version: ClassVar[int] = 1
    label: ClassVar[str] = ""
    description: ClassVar[str] = ""
    # Un nombre de lucide, el mismo que consume `data-lucide` en el HTML. Lo
    # elige la clase y viaja en la palette, así que un nodo de otro addon
    # llega con su icono sin que nadie edite un mapa de glifos.
    icon: ClassVar[str] = "boxes"
    # ponytail: sin modelo no hay schema ni verificación, y un `finish` no
    # necesita ninguno. El formulario lo dice en vez de fingir un campo vacío.
    config: ClassVar[type[BaseModel] | None] = None

    def config_schema(self) -> dict[str, object] | None:
        """La especificación servible: qué acepta este componente y cómo lo
        edita el formulario. `None` cuando no hay nada que configurar."""
        if self.config is None:
            return None
        return cast("dict[str, object]", dict(self.config.model_json_schema()))

    def config_verify_payload(self, payload: object) -> ConfigReport:
        """Verifica lo que el formulario —o cualquier vía futura— envía.

        Un pydantic con defaults acepta un payload parcial a propósito: un
        cliente de API puede mandar `{"url": "..."}` y recibir de vuelta la
        config completa, ya normalizada."""
        if not isinstance(payload, dict):
            return ConfigReport({"": "la configuración debe ser un objeto"}, None)
        if self.config is None:
            return ConfigReport({}, cast("dict[str, object]", dict(payload)))
        try:
            validated = self.config.model_validate(payload)
        except ValidationError as exc:
            return ConfigReport(_field_errors(exc), None)
        return ConfigReport(
            {}, cast("dict[str, object]", validated.model_dump(mode="python"))
        )

    async def config_choices(self, user_id: int) -> dict[str, list[Choice]]:
        """Las opciones de los campos `OptionsFrom`, resueltas para este usuario.

        Vive en el componente y no en el partial para que quien compone el
        formulario no tenga que saber de modelos, de metadata ni de proveedores:
        pregunta al tipo qué campos dinámicos tiene y los recibe listos para
        pintar.
        """
        return await resolve_choices(self.config, user_id)

    def config_form_render(
        self, choices: Mapping[str, Sequence[Choice]] | None = None
    ) -> Any:
        """El formulario como elemento `fastcore.xml`.

        Devuelve el elemento y no el `str` para que quien lo compone pueda
        envolverlo; `partial.py` es quien serializa con `to_xml`.

        `choices` son las opciones que `config_choices` resolvió para este
        usuario, por nombre de campo. Sigue siendo sync a propósito: la consulta
        ocurre en el partial —que tiene el request— y no dentro de la
        composición del formulario.
        """
        schema = self.config_schema()
        defs = _defs_of(schema)
        required = _required(schema)
        options = choices or {}
        fields = [
            _field(name, spec, required, defs, options.get(name))
            for name, spec in _properties(schema, defs).items()
        ]
        return Div(
            H3(self.label, cls="font-bold text-lg"),
            P(self.type, cls="font-mono text-xs opacity-50"),
            P(self.description, cls="text-xs opacity-60") if self.description else None,
            Div(*fields, cls="mt-3"),
            (
                P("Este tipo no declara configuración.", cls="text-xs opacity-50")
                if not fields
                else None
            ),
            cls="p-4",
        )


__all__ = [
    "Choice",
    "ConfigReport",
    "ConfigurableMixin",
    "OptionsFrom",
    "OptionsProvider",
    "SCALAR_TYPES",
    "resolve_choices",
]
