"""Node cards, ports, edges and the expanded workspace.

The three modules this probes — `node-geometry.ts`, `icons.ts` and the view
registration — are the ones the reference screenshot got wrong, and two of the
four defects were not visual at all: the anchors were computed against the wrong
origin and the canvas was configured with two options the installed package
does not have.

`node-geometry.ts` and `icons.ts` import nothing, so `node --experimental-strip-types`
runs them directly: no browser, no bundler, no build step in the test loop, and
the numbers asserted here are the numbers the browser gets.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ASSETS = Path("src/addons/automations/presentation/assets/ts")
GEOMETRY = ASSETS / "canvas/node-geometry.ts"
ICONS = ASSETS / "canvas/icons.ts"
VIEWS = ASSETS / "canvas/workflow-views.ts"
CANVAS = ASSETS / "canvas/canvas.ts"
EDITOR = ASSETS / "pages/editor.ts"
PANEL = Path("src/addons/automations/presentation/pages/automations/index.html")
CSS = Path("src/addons/automations/presentation/assets/css/automations.css")

# `x`, `y` is the node CENTRE in @logicflow/core, so a 200x72 card at (300, 200)
# spans x 200..400 and y 164..236.
CENTRE = {"x": 300, "y": 200}
SIZE = {"width": 200, "height": 72}


def _js(value: object) -> str:
    return json.dumps(value)


def _code(path: Path) -> str:
    """A source file without its comments: a name in a comment is not a usage."""
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//.*", "", source)


def _evaluate(module: Path, body: str, setup: str = "") -> Any:
    """Runs a JS body against a DOM-free module and returns the JSON it returns.

    The body must end in `return`, so it accepts both a single expression and
    several verification steps. `setup` runs before it, which is how a module
    that reads a global gets one: the real global is installed by a page the
    probe does not have.
    """
    node = shutil.which("node")
    assert node is not None, "node is required to verify the canvas geometry"
    # Relative specifier, not a bare one: node would look for it in node_modules.
    script = (
        f"import * as m from {_js('./' + module.as_posix())};\n"
        f"{setup}\n"
        f"const out = () => {{\n{body}\n}};\n"
        "process.stdout.write(JSON.stringify(out()));"
    )
    result = subprocess.run(  # noqa: S603
        [node, "--experimental-strip-types", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"node probe failed:\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def _anchors(ports: dict[str, list[str]], size: dict[str, int] = SIZE) -> list[dict[str, Any]]:
    return _evaluate(
        GEOMETRY,
        f"return m.portAnchors({CENTRE['x']}, {CENTRE['y']}, {_js(size)}, {_js(ports)});",
    )


# ---------------------------------------------------------------------------
# Ports: the origin
# ---------------------------------------------------------------------------


def test_inputs_sit_on_the_left_edge_and_outputs_on_the_right() -> None:
    """`getDefaultAnchor()` must return absolute coordinates around a centre.

    `RectNodeModel.getDefaultAnchor` puts its anchors at `x - width/2` and
    `x + width/2`. The version this replaces returned `x` and `x + width`, which
    put the input port on the node's own centre and the output port a full width
    past its right edge — the edge left into empty canvas, detoured, and arrived
    at the target's bottom. That is the reference screenshot, and it is two
    characters of arithmetic, not a routing problem.
    """
    anchors = _anchors({"inputs": ["input"], "outputs": ["output"]})
    left, right = 300 - SIZE["width"] / 2, 300 + SIZE["width"] / 2

    assert anchors[0] == {"id": "input", "x": left, "y": 200.0}
    assert anchors[1] == {"id": "output", "x": right, "y": 200.0}
    # The whole failure in one assertion: no anchor may fall outside the drawn box.
    assert all(left <= a["x"] <= right for a in anchors)
    assert all(164 <= a["y"] <= 236 for a in anchors)


def test_a_trigger_has_no_input_anchor() -> None:
    assert _anchors({"inputs": [], "outputs": ["output"]}) == [
        {"id": "output", "x": 400.0, "y": 200.0}
    ]


def test_output_ports_keep_the_registry_order_down_the_edge() -> None:
    """`decision` declares `output`, `limit`, `error`; that is the reading order.

    Ordering is per side: the input sits on the left edge and the outputs on the
    right, so their rows are two independent lists and comparing them together
    would say nothing.
    """
    anchors = _anchors({"inputs": ["input"], "outputs": ["output", "limit", "error"]})

    assert [a["id"] for a in anchors] == ["input", "output", "limit", "error"]
    outputs = [a["y"] for a in anchors if a["id"] != "input"]
    assert outputs == sorted(outputs), f"outputs are not in declared order: {outputs}"
    assert len(set(outputs)) == 3, "each port needs its own row"


def test_the_error_port_is_the_last_row_and_stays_its_own_id() -> None:
    """`source_port: "error"` is a contract; the layout must not merge it."""
    anchors = _anchors({"inputs": ["input"], "outputs": ["output", "error"]})
    by_id = {a["id"]: a for a in anchors}

    assert set(by_id) == {"input", "output", "error"}
    assert by_id["error"]["x"] == by_id["output"]["x"]
    assert by_id["error"]["y"] > by_id["output"]["y"]


def test_a_node_with_many_outputs_keeps_every_port_inside_the_card() -> None:
    """Five outputs at the old height put the outer two on the border."""
    anchors = _anchors(
        {"inputs": ["input"], "outputs": ["a", "b", "c", "d", "e"]},
        {"width": 200, "height": 72},
    )
    ys = [a["y"] for a in anchors[1:]]

    assert len(set(ys)) == 5
    assert all(164 < y < 236 for y in ys), f"a port landed on the border: {ys}"


def test_anchors_follow_the_rendered_size_not_the_declared_one() -> None:
    """A resize has to move the ports with the box, or the edge detaches."""
    anchors = _anchors({"inputs": [], "outputs": ["output"]}, {"width": 400, "height": 100})

    assert anchors[0]["x"] == 500.0
    assert anchors[0]["y"] == 200.0


def test_a_wide_category_card_is_larger_and_still_centred() -> None:
    sizes = _evaluate(GEOMETRY, "return ['flow', 'data', 'code', 'integration'].map(m.cardSize);")

    assert sizes[0] == sizes[1], "a minimum applies to every category but the wide one"
    assert sizes[0]["width"] >= 200 and sizes[0]["height"] >= 72
    assert sizes[2] == sizes[3], "code and integration share the long-label card"
    assert sizes[2]["width"] > sizes[0]["width"]


# ---------------------------------------------------------------------------
# Icons
# ---------------------------------------------------------------------------


def _registry() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The palette the backend actually serves, not a hand-written list.

    A hand-written list would keep passing after somebody adds a node type,
    which is the exact moment the map is most likely to be missing an entry.
    """
    from src.addons.automations.runtime.palette import (
        build_node_palette,
        build_trigger_palette,
    )
    from src.addons.automations.tests.conftest import register_builtins

    register_builtins()
    return (
        [
            {
                "type": item.type,
                "category": item.category,
                "icon": item.icon,
                "output_ports": list(item.output_ports),
                "allow_error_output": item.allow_error_output,
            }
            for item in build_node_palette()
        ],
        [{"type": item.type, "icon": item.icon} for item in build_trigger_palette()],
    )


def _fake_icon_set(*names: str) -> str:
    """A stand-in for the global the page installs.

    Built from the names the registry declares, on purpose: what is under test
    is the kebab-to-Pascal lookup, and a hand-written set would be a second
    catalogue to keep in sync. That the real `GitBranch` exists in lucide is a
    separate test that reads the package, below.
    """
    entries = ", ".join(
        "{}: [['path', {{d: {}}}]]".format(_js(_pascal(name)), _js(name))
        for name in names
    )
    return f"globalThis.lucide = {{ icons: {{ {entries}, Boxes: [['path', {{d: 'boxes'}}]] }} }};"


def _pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in name.split("-"))


def test_every_registered_node_type_resolves_to_a_glyph() -> None:
    """A type nobody gave an icon still has to draw something.

    The registry is a runtime list and grows; a new node type that renders as a
    blank card is the failure this closes.
    """
    nodes, triggers = _registry()
    assert nodes, "the registry is empty, so this test would pass for the wrong reason"

    names = [item["icon"] for item in nodes] + [item["icon"] for item in triggers]
    result = _evaluate(
        ICONS,
        "const palette = "
        + _js(nodes)
        + ";\nreturn palette.map((item) => [item.type, m.iconNodes(item.icon, item.category)]);",
        setup=_fake_icon_set(*names),
    )
    missing = [entry[0] for entry in result if not entry[1]]
    assert missing == [], f"these types draw nothing: {missing}"

    # A glyph per type, not one shared placeholder: two types declaring the same
    # icon is a copy-paste in the metadata, and it reads as a bug in the palette.
    by_glyph: dict[str, list[str]] = {}
    for entry in result:
        by_glyph.setdefault(entry[1][0][1]["d"], []).append(entry[0])
    shared = {glyph: types for glyph, types in by_glyph.items() if len(types) > 1}
    assert shared == {}, f"these types share one glyph: {shared}"


def test_the_ring_is_a_trigger_and_not_a_property_of_the_glyph() -> None:
    """The difference has to survive a greyscale screenshot, not just a hue.

    It was a `ring` flag in the icon map, true for exactly the triggers. It is
    `is_trigger` now, which the model already carries, so a fifth trigger is
    ringed without anyone editing a map.
    """
    _, triggers = _registry()
    assert triggers, "no triggers registered"

    source = _code(VIEWS)
    assert "properties.is_trigger === true" in source
    assert "af-node-chip" in source


def test_a_trigger_and_an_action_never_share_a_glyph() -> None:
    nodes, triggers = _registry()
    names = [item["icon"] for item in nodes] + [item["icon"] for item in triggers]
    result = _evaluate(
        ICONS,
        "const t = "
        + _js([t["icon"] for t in triggers])
        + ";\nconst a = "
        + _js([n["icon"] for n in nodes])
        + ";\nconst glyphs = (list) => list.map((name) => m.iconNodes(name, 'flow')[0][1].d);\n"
        "return { triggers: glyphs(t), actions: glyphs(a) };",
        setup=_fake_icon_set(*names),
    )
    assert not set(result["triggers"]) & set(result["actions"]), (
        "a trigger and an action draw the same glyph"
    )


def test_an_unknown_type_falls_back_to_its_category_then_to_a_neutral_glyph() -> None:
    result = _evaluate(
        ICONS,
        "return [\n"
        "  m.iconNodes('', 'integration').length,\n"
        "  m.iconNodes('', 'a_category_nobody_used').length,\n"
        "  m.iconName('', 'a_category_nobody_used'),\n"
        "];",
        setup=_fake_icon_set("globe", "boxes"),
    )

    assert result[0] > 0, "an unknown type must reuse its category's glyph"
    assert result[1] > 0, "the last resort must still be drawable"
    assert result[2] == "boxes", "and so must the HTML-side name"


def test_every_icon_a_component_declares_exists_in_lucide() -> None:
    """The blank-card failure, caught at build time instead of in a browser.

    `icons.ts` resolves names against the set `src/app/assets/ts/icons.ts`
    publishes, and a typo there is a type that renders as an empty card with no
    error anywhere. The package is read as text rather than imported: the 1694
    modules it holds are not worth loading to read a line of `export`.
    """
    from src.addons.automations.runtime.palette import (
        build_node_palette,
        build_trigger_palette,
    )
    from src.addons.automations.tests.conftest import register_builtins

    register_builtins()
    source = Path("node_modules/lucide/dist/esm/iconsAndAliases.js").read_text(
        encoding="utf-8"
    )
    # Every `default as X`, not just the one that ends a line: lucide declares
    # an icon and its renamed alias together, as in
    # `export { default as Filter, default as Funnel } from './icons/funnel.js'`.
    # Matching only the trailing name would report `Filter` as missing.
    exports = set(re.findall(r"default as (\w+)", source))

    declared = [item.icon for item in build_node_palette() + build_trigger_palette()]
    assert declared, "no component declares an icon"
    missing = [name for name in declared if _pascal(name) not in exports]
    assert missing == [], f"lucide has no icon for: {missing}"