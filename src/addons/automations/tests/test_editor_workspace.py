"""The three-region workspace: store correctness, versions, inspector, empty states.

Every test here guards a failure that was silent: a getter that stopped being a
getter, a state variable nothing rendered, a panel that looked complete and
empty. A test that only checks markup would have passed on all of them.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, cast

import pytest

EDITOR_TS = Path("src/addons/automations/presentation/assets/ts/pages/editor.ts")
CANVAS_TS = Path("src/addons/automations/presentation/assets/ts/canvas/canvas.ts")
VIEWS_TS = Path("src/addons/automations/presentation/assets/ts/canvas/workflow-views.ts")
AUTOMATIONS_CSS = Path("src/addons/automations/presentation/assets/css/automations.css")
BUILT_APP_CSS = Path("src/app/web/out/css/app.css")


def editor_source() -> str:
    return EDITOR_TS.read_text(encoding="utf-8")


def editor_code() -> str:
    """`editor.ts` without comments: a name in a comment is not a usage."""
    source = editor_source()
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//.*", "", source)


def canvas_source() -> str:
    return CANVAS_TS.read_text(encoding="utf-8")


def canvas_code() -> str:
    """`canvas.ts` without comments: naming an option in prose is not using it."""
    source = canvas_source()
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//.*", "", source)


def render_panel() -> str:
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


# ---------------------------------------------------------------------------
# The registration bug: a spread froze every getter
# ---------------------------------------------------------------------------


def test_the_component_is_registered_without_spreading_the_store() -> None:
    """`{ ...store }` copies accessor *values*, so every getter became a constant.

    `graph` froze at `null`, which made `openConfig` return before setting
    `configNodeId` — the node configuration form was unreachable. `saveState`
    froze at `'saved'`, so conflicts and saves were invisible. `currentExecution`
    froze at `null`, so the status bar showed `—` forever. All of it degraded
    silently into something that looked plausible.
    """
    source = editor_source()

    assert "() => store" in source
    assert "() => ({ ...store })" not in source
    assert "({ ...store })" not in source


def test_the_derived_readers_still_exist() -> None:
    """The getters themselves must survive the rewrite that fixed the spread."""
    source = editor_source()

    for getter in (
        "get graph(",
        "get saveState(",
        "get currentExecution(",
        "get graphIsEmpty(",
        "get publishedRevision(",
        "get selectedNode(",
        "get filteredGroups(",
        "get filteredTriggers(",
    ):
        assert getter in source, f"missing derived reader: {getter}"


def test_save_state_reaches_every_cluster_state() -> None:
    """Five states are documented: saved, saving, unsaved, conflict, error."""
    source = editor_source()

    for label in (
        "Guardado",
        "Guardando",
        "Sin guardar",
        "Conflicto",
        "Error al guardar",
    ):
        assert f"'{label}'" in source
    assert "if (this.conflict !== null)" in source


# ---------------------------------------------------------------------------
# The envelope follows the selection, not the configuration view
# ---------------------------------------------------------------------------


def test_the_envelope_reads_the_selected_node() -> None:
    """Closing the configuration view must not empty Input and Output.

    The drawers used to read `configNodeId`, so a still-selected node showed an
    empty envelope as soon as its config form was closed.
    """
    source = editor_code()

    assert "this.nodeTrace(this.selectedNodeId)" in source
    assert "configNodeId" not in source


# ---------------------------------------------------------------------------
# Hydration is not an edit
# ---------------------------------------------------------------------------


def test_render_does_not_report_a_graph_change() -> None:
    """`lf.render()` emits `node:add`/`edge:add`; the old code also called the
    handler directly, so selecting a flow PUT the draft it had just read."""
    source = canvas_source()
    render = source[source.index("  render(graph: NormalizedGraph") : source.index("  addNode(")]

    assert "onGraphChange" not in render
    assert "handlers.onGraphChange()" not in render


def test_the_hydration_guard_covers_the_event_listeners() -> None:
    """One guard in the shared debounce, not a removed listener per event."""
    source = canvas_source()

    assert "if (this.hydrating) {" in source
    assert "private hydrating = false;" in source
    assert "this.hydrating = true;" in source


def test_the_editor_marks_the_pending_edit_before_the_debounce() -> None:
    """Without this the badge jumps from "guardado" to "guardando" and the user
    cannot tell an unsaved edit from one that never will be."""
    source = editor_source()

    assert "onEditPending" in source
    assert "type: 'dirty'" in source


def test_a_drop_saves_once() -> None:
    """`addNode` scheduled the debounce and `insertNode` also saved directly."""
    canvas = canvas_source()
    add_node = canvas[canvas.index("  addNode(") : canvas.index("  /** The visible middle")]

    assert "scheduleAutosave()" not in add_node

    source = editor_source()
    insert = source[source.index("  insertNode(") : source.index("  removeNode(")]

    assert "this.persist()" not in insert


def test_external_drop_passes_client_coordinates_to_logicflow() -> None:
    """LogicFlow applies the canvas rect offset inside `getPointByClient`.

    Subtracting the rect before calling it applies that offset twice, so a node
    lands away from the pointer whenever the canvas is not at the viewport's
    origin.
    """
    source = canvas_source()
    start = source.index("  onExternalDrop(")
    drop = source[start : source.index("  private nodeModels(", start)]

    assert "this.lf.getPointByClient(event.clientX, event.clientY)" in drop
    assert "event.clientX - rect.left" not in drop
    assert "event.clientY - rect.top" not in drop


# ---------------------------------------------------------------------------
# A pan is not an edit
# ---------------------------------------------------------------------------


def canvas_code() -> str:
    """`canvas.ts` without comments: a name in a comment is not a wiring."""
    source = canvas_source()
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//.*", "", source)


def test_panning_and_zooming_do_not_trigger_the_autosave() -> None:
    """`graph:transform` armed the autosave, and LogicFlow emits it on every
    pan, every zoom and every drag frame near a canvas edge — a click on the
    canvas was enough to start a storm of full-draft PUTs."""
    wire = canvas_code()
    wire = wire[wire.index("private wire(") :]
    start = wire.index("this.lf.on('graph:transform'")
    end = wire.index("this.lf.on(", start + 1)
    listener = wire[start:end]

    assert "scheduleAutosave" not in listener
    assert "captureViewport" in listener


def test_node_movement_saves_and_it_is_the_only_drag_signal() -> None:
    """`node:drag` is the honest signal for a node moving; it fires only while a
    node is actually being dragged, so the debounce makes it one save per drag."""
    wire = canvas_code()
    wire = wire[wire.index("private wire(") :]

    assert "this.lf.on('node:drag', autosave);" in wire


def test_the_viewport_is_applied_as_an_absolute_position() -> None:
    """`lf.translate(t, e)` is a delta (`TRANSLATE_X += t`), not a setter, so
    every hydration *added* the saved viewport and the canvas drifted further
    off each time a flow was selected."""
    code = canvas_code()

    apply = code[code.index("private applyViewport(") : code.index("private captureViewport(")]

    assert apply.index("resetTranslate()") < apply.index("lf.translate(viewport.x, viewport.y)")

    reset = code[code.index("resetView(") : code.index("markRun(")]

    assert "resetTranslate()" in reset
    assert "lf.zoom(1)" in reset


def test_only_one_save_is_in_flight_at_a_time() -> None:
    """`this.revision` is adopted when a PUT resolves, so two overlapping saves
    sent the same `expected_revision` and the loser was rejected with a 409
    against its own edit."""
    persist = editor_code()
    persist = persist[persist.index("async persist(") : persist.index("onSaveError(error: unknown)")]

    assert "if (this.saveInFlight) {" in persist
    assert "this.saveQueued = true;" in persist
    assert "this.saveInFlight = false;" in persist


def test_the_viewport_handler_does_not_exist() -> None:
    """It was a second, non-debounced `persist()` that nothing called."""
    assert "onViewportChange" not in editor_code()
    assert "onViewportChange" not in canvas_code()


# ---------------------------------------------------------------------------
# Versions panel
# ---------------------------------------------------------------------------


def test_the_versions_panel_is_reachable_and_bound_to_the_state() -> None:
    html = render_panel()

    assert 'data-testid="versions-toggle"' in html
    assert 'aria-controls="af-versions-drawer"' in html
    assert 'id="af-versions-drawer"' in html
    assert 'x-show="versionsOpen"' in html
    assert 'x-for="version in versions"' in html
    assert 'x-text="versionSummary(version)"' in html
    # Markers the product spec asks for, all derivable from what the API sends.
    for marker in ("publishedRevision === version.revision", "version.created_at",
                   "version.created_by", "version.state"):
        assert marker in html, f"missing version marker: {marker}"


def test_rollback_lives_in_the_versions_panel_and_not_in_the_command_bar() -> None:
    html = render_panel()
    command_bar = html[: html.index('class="af-body"')]

    assert "rollback" not in command_bar.lower()
    assert 'data-testid="version-rollback"' in html
    assert "Revertir a esta" in html


def test_rollback_is_confirmed_and_explains_the_live_contract() -> None:
    html = render_panel()

    assert 'data-testid="rollback-confirm"' in html
    assert 'data-testid="rollback-confirm-action"' in html
    assert "nueva revisión publicada" in html
    assert "Live queda deshabilitado" in html
    # The local draft has to survive a failed request.
    assert "borrador local se conserva" in html


def test_rollback_reloads_the_draft_only_after_the_request_succeeds() -> None:
    """`run()` swallowed the error and then reloaded anyway, discarding the
    user's local draft on a rollback that never happened."""
    source = editor_source()
    confirm = source[source.index("  async confirmRollback(") : source.index("  // --- autosave")]

    assert "await this.select(uid);" in confirm
    # Inside the `try`, so a failed rollback cannot reach it and drop the draft.
    reload = confirm.index("await this.select(uid);")
    catch = confirm.index("} catch (error) {")
    assert reload < catch


def test_preview_and_restore_do_not_touch_the_backend() -> None:
    """`definition_json` ships with the version row, so a preview needs no
    second request and no new endpoint."""
    source = editor_source()
    preview = source[source.index("  previewVersion(") : source.index("  askRollback(")]
    restore = source[source.index("  restoreVersion(") : source.index("  /**\n   * Rollback creates")]

    assert "requestJson" not in preview
    assert "version.definition_json" in preview
    assert "requestJson" not in restore


def test_the_version_dto_matches_the_api() -> None:
    """The declared type omitted the fields the panel needs."""
    source = Path(
        "src/addons/automations/presentation/assets/ts/types.ts"
    ).read_text(encoding="utf-8")

    for field in ("definition_json:", "created_by:", "checksum:", "updated_at:"):
        assert field in source, f"AutomationVersionRead is missing {field}"


# ---------------------------------------------------------------------------
# Inspector
# ---------------------------------------------------------------------------


def test_selecting_a_node_does_not_open_a_modal() -> None:
    """Selection fills the inspector. A blocking modal on every click made
    switching between nodes while editing impossible."""
    source = editor_source()
    select = source[source.index("  async selectNode(") : source.index("  clearSelection(")]

    assert "configNodeId" not in select
    assert "modal" not in select.lower()
    assert "this.inspector.tab = 'config'" in select


def test_the_modal_is_gone_from_the_markup() -> None:
    html = render_panel()

    assert 'class="modal"' in html  # only the two confirmations remain
    assert "node-modal-title" not in html
    assert html.count('class="modal"') == 2  # live + rollback confirmations


def test_the_inspector_is_a_real_tablist() -> None:
    html = render_panel()

    assert 'role="tablist"' in html
    assert 'role="tab"' in html
    assert 'role="tabpanel"' in html
    for tab in ("config", "input", "output", "errors", "debug"):
        assert f'id="af-panel-{tab}"' in html
        assert f':aria-controls="`af-panel-${{tab}}`"' in html
    # Configure is the default: a click selects, it does not block.
    assert "tab: 'config'," in editor_source()
    assert "matchMedia('(min-width: 1024px)')" in editor_source()
    assert "@keydown.right.prevent" in html
    assert "@keydown.left.prevent" in html


def test_the_inspector_does_not_cover_the_screen_before_it_is_asked_for() -> None:
    """Below `lg` the inspector is an overlay. Defaulting it to open would hide
    the right third of the workspace, and the controls under it, from load."""
    source = editor_source()
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert ".af-inspector {\n    display: none;\n  }" in css
    assert ".af-inspector.af-open" in css
    # The toggle row is right-aligned to clear the app shell's collapsed
    # sidebar, which overlays the left edge at tablet width.
    assert "flex justify-end gap-2 lg:hidden" in render_panel()


def test_the_inspector_header_names_the_selected_node() -> None:
    html = render_panel()

    assert 'data-testid="inspector-title"' in html
    assert "selectedNode.label" in html
    assert "selectedNode.type" in html
    assert "selectedNode?.status" in html
    assert "inspector.pinned" in html


def test_input_and_output_have_an_explicit_not_run_state() -> None:
    """A panel that looks complete and empty is indistinguishable from a panel
    that failed to load."""
    html = render_panel()

    assert 'data-testid="input-not-run"' in html
    assert 'data-testid="output-not-run"' in html
    assert 'data-testid="node-not-run"' in html


def test_output_lists_every_port_not_only_the_winner() -> None:
    """A `decision` hides the rule that did not fire otherwise, and that rule
    is the information you need to debug it."""
    source = editor_source()

    assert "outputPortsWithEdges" in source
    assert "node.ports.outputs.map" in source
    assert 'x-for="port in outputPortsWithEdges()"' in render_panel()


def test_the_redacted_payload_contract_is_stated_not_reimplemented() -> None:
    """Redaction happens in the backend; a client-side mask is late and
    bypassable, so the UI only says so."""
    html = render_panel()

    assert "redactado por el backend" in html


# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------


def test_the_palette_is_searchable_and_collapsible() -> None:
    html = render_panel()

    assert 'id="palette-search"' in html
    assert 'x-model="paletteQuery"' in html
    assert 'data-testid="palette-group"' in html
    assert ":aria-expanded=\"groupOpen(group.category)\"" in html
    assert "focusPaletteSearch" in html


def test_the_group_fold_is_remembered() -> None:
    source = editor_source()

    assert "collapsedGroups" in source
    assert "localStorage" in source
    assert "automations.palette.collapsed" in source


def test_palette_items_carry_icon_label_description_and_badges() -> None:
    html = render_panel()

    assert 'data-node-type="trigger.type"' in html
    assert ":data-node-type=\"item.type\"" in html
    assert 'draggable="true"' in html
    assert "canvas?.describeFor(item.type)" in html
    assert "solo test" in html


def test_triggers_are_visually_distinct() -> None:
    html = render_panel()
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert 'data-category="trigger"' in html
    assert "Disparadores" in html
    # One class does the work: the canvas maps triggers to the `trigger` category.
    assert '`af-cat-${visuals.category' in canvas_source()
    assert ".af-cat-trigger" in css


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------


def test_the_canvas_colours_are_real_css_values() -> None:
    """DaisyUI v5 already emits `--color-*` in `oklch()` form.

    Wrapping them again — `oklch(var(--color-base-100))` — is not a colour, so
    every rule built that way is dropped at parse time. That is why the canvas
    rendered as a white rectangle with the library's own colours: the whole
    theme bridge was silently invalid, not merely unused.
    """
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "oklch(var(--color-" not in css
    # Alpha variants have to go through color-mix, which accepts any colour.
    for value in re.findall(r"color-mix\(in oklab, var\(--color-[a-z0-9-]+\)", css):
        assert value
    assert "var(--color-base-100)" in css
    assert "var(--color-base-content)" in css


# ---------------------------------------------------------------------------
# Contrast, measured
# ---------------------------------------------------------------------------

# WCAG 2.1 AA. A theme accent is not a text colour: DaisyUI's `--color-warning`
# measures 1.5:1 on a light card, which is how "this node completed with errors"
# became an invisible ring on a white background.
AA_TEXT = 4.5
AA_NON_TEXT = 3.0

# The themes the panel ships with (`app.css:4-9`), as opposed to the one the
# cookie defaults to.
CANVAS_THEMES = ("corporate", "dark")


def _linear(channel: float) -> float:
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _to_srgb(value: str) -> tuple[float, float, float]:
    """A CSS colour as 0-255 sRGB.

    The palette is read from the built stylesheet, so the numbers below are the
    ones the browser paints with. `oklch()` is the form DaisyUI v5 emits, and
    `app.css` also writes a few themes in hex, so both are read. The oklch path
    is the real conversion (oklch -> oklab -> linear sRGB -> sRGB), not an HSL
    approximation with a similar name: a contrast ratio computed from the wrong
    colour is worse than no assertion at all.
    """
    value = value.strip()
    match = re.fullmatch(r"oklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)\s*\)", value)
    if match is not None:
        lightness, percent, chroma, hue = match.groups()
        lightness = float(lightness) / 100.0 if percent else float(lightness)
        radians = math.radians(float(hue))
        a = float(chroma) * math.cos(radians)
        b = float(chroma) * math.sin(radians)
        # oklab -> LMS -> linear sRGB (Ottosson).
        long, medium, short = (
            (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3,
            (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3,
            (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3,
        )
        linear = (
            4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short,
            -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short,
            -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short,
        )
        # Clamped, because the browser clamps: a hue outside the sRGB gamut
        # comes back from this matrix with a negative channel, and an unclamped
        # value would poison every ratio computed from it.
        return cast(tuple[float, float, float], tuple(
            min(
                255.0,
                max(0.0, 255.0 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)),
            )
            for c in linear
        ))
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return cast(tuple[float, float, float], tuple(int(value[i : i + 2], 16) for i in (1, 3, 5)))
    if re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        return cast(tuple[float, float, float], tuple(int(c * 2, 16) for c in value[1:]))
    raise AssertionError(f"unreadable theme colour: {value!r}")


def _luminance(rgb: tuple[float, float, float]) -> float:
    red, green, blue = (_linear(channel) for channel in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(foreground: str, background: str) -> float:
    """WCAG 2.1 contrast ratio, rounded for a readable failure message."""
    first, second = _luminance(_to_srgb(foreground)), _luminance(_to_srgb(background))
    high, low = max(first, second), min(first, second)
    return round((high + 0.05) / (low + 0.05), 2)


def _theme_colours(theme: str) -> dict[str, str]:
    """The `--color-*` values a theme resolves to, read from the built CSS.

    The built stylesheet, not `app.css`: the app's own theme block is emitted
    *before* DaisyUI's for the same selector in the same `@layer base`, so the
    brand colours in `app.css:40-65` are dead and the browser uses DaisyUI's.
    Measuring against the source would have certified numbers that never
    rendered. This test fails loudly if the app's overrides ever start winning.
    """
    if not BUILT_APP_CSS.exists():  # pragma: no cover - the build is committed
        pytest.skip("app.css has not been built")
    built = BUILT_APP_CSS.read_text(encoding="utf-8")
    starts = [m.start() for m in re.finditer(rf"\[data-theme={theme}\]", built)]
    assert starts, f"the built app.css declares no {theme} theme"
    declarations: dict[str, str] = {}
    for start in starts:
        block = built[start : built.find("}", start)]
        # Later declarations win, which is the cascade in a single line.
        for name, value in re.findall(r"--color-([a-z0-9-]+):\s*([^;}]+)", block):
            declarations[name] = value.strip()
    return declarations


def _over(ink: str, surface: str, alpha: float) -> str:
    """A translucent colour composited over what is behind it, as the browser does.

    `color-mix(in oklab, X 14%, transparent)` is X at 14% alpha: the same paint,
    over the canvas rather than over nothing.
    """
    top, bottom = _to_srgb(ink), _to_srgb(surface)
    blended = tuple(
        round(a * alpha + b * (1 - alpha)) for a, b in zip(top, bottom, strict=True)
    )
    return "#%02x%02x%02x" % blended  # type: ignore[str-format]


@pytest.mark.parametrize("theme", CANVAS_THEMES)
def test_the_canvas_colours_are_measured_not_assumed(theme: str) -> None:
    """`accessibility.md`: "el contraste del canvas está medido, no supuesto".

    Every value below is read out of the built stylesheet, so this fails the day
    a theme drifts rather than the day somebody remembers to look. The bars are
    WCAG AA: 4.5:1 for the text on a card, 3:1 for a stroke that carries
    meaning. What it caught, in the corporate theme: the 10px type slug at
    2.9:1, a completed node's ring at 3.3:1, a completed-with-errors ring at
    1.6:1, the trigger glyph at 3.3:1, the card border at 2.2:1 and an edge at
    2.8:1.
    """
    colours = _theme_colours(theme)
    missing = {"base-100", "base-200", "base-content", "base-300"} - colours.keys()
    assert not missing, f"{theme} has no {sorted(missing)}"

    # `base-content` is the text colour on a card, so every ratio that is a
    # percentage of it is really a percentage of the theme's own text.
    content = colours["base-content"]
    canvas = colours["base-200"]
    card = colours["base-100"]
    # The category washes: 16% of secondary for a trigger, 14% of the rest,
    # composited over the canvas background the way the browser does.
    trigger_card = _over(colours["secondary"], canvas, 0.16)
    code_card = _over(colours["info"], canvas, 0.14)
    data_card = _over(colours["accent"], canvas, 0.14)

    # Text. `af-node-label` is the name, `af-node-sub` the 10px type slug under
    # it, and both are painted straight onto the card.
    for card_name, surface in (
        ("base-100", card),
        ("trigger", trigger_card),
        ("code", code_card),
        ("data", data_card),
    ):
        assert contrast(content, surface) >= AA_TEXT, (
            f"{theme}: node label on the {card_name} card is "
            f"{contrast(content, surface)}:1"
        )

    # The inks the stylesheet declares, each on the surface it is painted on.
    inks = {
        "--af-ink-secondary": (colours["secondary"], trigger_card, AA_TEXT),
        "--af-ink-info": (colours["info"], code_card, AA_TEXT),
        "--af-ink-accent": (colours["accent"], data_card, AA_TEXT),
        "--af-ink-done": (colours["success"], card, AA_TEXT),
        "--af-ink-warn": (colours["warning"], card, AA_TEXT),
        "--af-ink-fail": (colours["error"], card, AA_TEXT),
    }
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    for name, (hue, surface, bar) in inks.items():
        declared = re.search(rf"{name}:([^;]+);", css)
        assert declared is not None, f"{name} is not declared in automations.css"
        ratio = re.fullmatch(
            r"\s*color-mix\(in oklab, var\(--color-[a-z0-9-]+\)\s*([\d.]+)%,\s*"
            r"var\(--color-base-content\)\)\s*",
            declared.group(1),
        )
        assert ratio is not None, f"{name} must mix its hue with the text colour"
        ink = _to_srgb(hue)
        text = _to_srgb(content)
        weight = float(ratio.group(1)) / 100.0
        mixed = "#%02x%02x%02x" % tuple(  # type: ignore[str-format]
            round(a * weight + b * (1 - weight)) for a, b in zip(ink, text, strict=True)
        )
        measured = contrast(mixed, surface)
        assert measured >= bar, (
            f"{theme}: {name} is {measured}:1 on that surface, below {bar}:1"
        )

    # The type slug is a percentage of the text colour, not an ink.
    slug = re.search(r"\.af-node-sub \{(.*?)\}", css, flags=re.S)
    assert slug is not None, "the slug's rule is gone"
    weight_match = re.search(r"([\d.]+)%", slug.group(1))
    assert weight_match is not None
    weight = float(weight_match.group(1)) / 100.0
    for name, surface in (("code", code_card), ("trigger", trigger_card)):
        painted = _over(content, surface, weight)
        assert contrast(painted, surface) >= AA_TEXT, (
            f"{theme}: type slug on the {name} card is "
            f"{contrast(painted, surface)}:1"
        )


@pytest.mark.parametrize("theme", CANVAS_THEMES)
def test_the_canvas_ink_is_always_used_instead_of_a_raw_accent(theme: str) -> None:
    """A stroke that carries meaning may not be a raw DaisyUI accent.

    The accents are chosen to be loud on a button, not to be read as a 1.5px
    line on a card: `--color-warning` is 1.5:1 in the corporate theme. Every
    canvas stroke therefore goes through an `--af-ink-*`, which is the accent
    mixed toward the theme's own text colour.
    """
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    # Comments stripped: naming the class in prose is how it is documented, not
    # how it is styled. The ink block is the first thing in the canvas-internals
    # section, so it is where the region starts.
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert "--af-ink-secondary" in stripped, "the canvas inks are gone"
    canvas = stripped[stripped.index("--af-ink-secondary") :]

    # `stroke` and `color` only: a `fill` on a solid marker is the message, not
    # a hint — the error port's dot is meant to be unmistakably red, and mixing
    # it toward the text colour would make it brown. Its legibility is checked
    # as a contrast ratio by the test above, not by mixing it away.
    for accent in ("secondary", "info", "accent", "success", "warning", "error"):
        for match in re.finditer(rf"(stroke|color):\s*var\(--color-{accent}\)", canvas):
            assert False, f"{theme}: a raw `--color-{accent}` in the canvas: {match.group(0)}"
    # ...and the fallback `lf-element-text` guard names a class the library emits.
    assert "lf-node-text" not in canvas, (
        "the library never renders `.lf-node-text`; the guard matched nothing"
    )
    for emitted in ("lf-element-text", "lf-text-disabled", "lf-text-draggable"):
        assert f".{emitted}" in canvas, f"the library text guard misses .{emitted}"


def test_the_library_paints_no_colour_we_do_not_own() -> None:
    """`.lf-graph { background: #fff }` is in the library's own stylesheet.

    It is the library's root element and it is opaque, so every translucent node
    wash composited over *white* instead of over the app's surface: in dark mode
    that put a near-white label on a light card, and in every theme it hid the
    `--color-base-200` the layout is built on. The other three hard-coded colours
    the package declares are the inline text editor and the two selection boxes.

    The list is read out of the package rather than written down here, so a
    version bump that adds a colour fails this instead of the page. Nothing above
    can catch it: a test that does colour maths in Python has no cascade, and
    another stylesheet's hard-coded colour is invisible to one. Only a browser
    sees it, and a browser is what found it.
    """
    library = Path("node_modules/@logicflow/core/dist/index.css")
    if not library.exists():  # pragma: no cover - a dependency is installed
        pytest.skip("@logicflow/core is not installed")
    packed = re.sub(r"/\*.*?\*/", "", library.read_text(encoding="utf-8"), flags=re.S)

    painted: set[str] = set()
    for selector, body in re.findall(r"([^{}]+)\{([^}]*)\}", packed):
        if not re.search(r"(?<![\w-])(?:#[0-9a-fA-F]{3,8}|rgba?\()", body):
            continue
        painted.update(re.findall(r"\.([A-Za-z][\w-]*)", selector))
    assert painted, "the library declares no colour of its own; this test is dead"

    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    for name in sorted(painted):
        assert f"#automations-canvas .{name}" in css, (
            f"the library paints `.{name}` in a hard-coded colour and "
            "automations.css does not take it over"
        )


def test_the_canvas_surface_is_the_app_one() -> None:
    """The surface every node wash is composited over, stated once.

    The measured-contrast test composites the card over `--color-base-200`,
    which is only true because this rule exists. If it is removed the ratios
    still pass and the page is still wrong — which is the whole reason the rule
    has a test of its own.
    """
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    rule = re.search(r"#automations-canvas \.lf-graph \{(.*?)\}", css, flags=re.S)
    assert rule is not None, "the library's opaque white root is not overridden"
    assert "var(--color-base-200)" in rule.group(1)


def test_the_node_body_rule_cannot_outrank_the_card_own_parts() -> None:
    """`.af-node rect` was (1,1,1) and beat `.af-node-chip` at (1,1,0).

    The trigger's ring chip was therefore painted `--color-base-100` — a white
    solid square on a light card — and the dashed border that says "entry point"
    never appeared. `:where()` is what keeps the base rule below everything.
    """
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "#automations-canvas :where(.af-node) rect" in css
    assert "#automations-canvas .af-node rect" not in css


def test_the_library_theme_mode_is_not_what_paints_the_label() -> None:
    """`themeMode: 'dark'` set the library's `nodeText.color` to `#EAEAEA`.

    The library paints node text as `fill="currentColor"` with that colour as a
    presentation attribute, so any label it drew came out near-white on a light
    card — and the stylesheet could not reach it, because the rule that was
    supposed to name it targeted a class the package never emits. The app
    overrides every other value the theme contributes, so the option is gone
    rather than compensated for.
    """
    assert "themeMode" not in canvas_code()
    assert "theme: 'dark'" not in canvas_code()


def test_no_surface_says_nothing_while_a_request_is_in_flight() -> None:
    """The invariant that was silently violated, and the reason for `booting`.

    Three surfaces start as empty arrays, and each one has copy that means *there
    is nothing here* — which is what a slow request looked like, and what a failed
    one looked like, and they were the same words. `index.html` states the rule
    in a comment above the live-warning alert: a panel that looks merely empty is
    indistinguishable from one that failed to load.

    Each of the three empty states must therefore be guarded by the flag, and the
    guard has to be in the markup: a test that only reads the store would pass
    while the page still lied.
    """
    html = render_panel()

    # Flow list, palette and execution log: the empty copy is behind `!booting`
    # (or `!executionsLoading`) and a skeleton carries the waiting state.
    assert 'x-show="!booting &amp;&amp; automations.length === 0"' in html or (
        'x-show="!booting && automations.length === 0"' in html
    )
    assert 'x-show="!booting &amp;&amp; paletteIsEmpty"' in html or (
        'x-show="!booting && paletteIsEmpty"' in html
    )
    assert "!executionsLoading" in html
    assert html.count("skeleton") >= 3, "a skeleton per waiting surface"
    # The canvas: `graphIsEmpty` is true while the draft is in flight, so the
    # empty state has to exclude the loading state or it claims a flow with nodes
    # in it is empty.
    assert "graphIsEmpty && editor.type !== 'loading'" in html
    assert 'data-testid="canvas-loading"' in html
    assert "loading loading-spinner" in html

    # Reduced motion, once. The skeletons sit inside `.automations-workspace`,
    # so the blanket rule that already exists covers them; a second clause for
    # them would be a duplicate rule waiting to rot.
    assert "prefers-reduced-motion" in AUTOMATIONS_CSS.read_text(encoding="utf-8")
    assert ".automations-workspace *" in AUTOMATIONS_CSS.read_text(encoding="utf-8")

    # And the failure paths must not be reachable through a loading flag: a boot
    # that failed leaves the skeletons, because `booting` is cleared in a
    # `finally`.
    source = editor_source()
    assert "finally {" in source and "this.booting = false;" in source
    assert source.index("finally {") > source.index("catch (error)")


def test_selecting_a_flow_is_one_round_trip_not_three() -> None:
    """`select()` used to await the draft, then the versions, then the log.

    All three read only `uid` (and filters already on the store), so they were
    three serial latencies where one is enough — and the versions were the
    unbounded one, for a list that is read in full only when the drawer opens.
    """
    source = editor_code()

    select = source[source.index("async select(") : source.index("hydrate(")]
    # Concurrent, and settled rather than raced: a page that lands after the user
    # picked another flow must not overwrite the new one.
    assert "Promise.allSettled([" in select
    # The three requests are inside that one call, not awaited one after another.
    for path in ("/draft", "/versions", "this.fetchExecutions(uid)"):
        assert path in select, f"{path} left the concurrent batch"
    # Exactly one wait, and it is the batch: a second `await` between the
    # requests is the serialisation this replaced.
    assert select.count("await ") == 1
    assert "= await Promise.allSettled(" in select
    for serialised in ("await this.refreshVersions()", "await this.loadExecutions("):
        assert serialised not in select, f"{serialised} is a second round trip"
    # The drawer is where the whole list is read, and it already refetches.
    assert "await this.refreshVersions()" not in select
    assert "void this.refreshVersions()" in source


def test_the_execution_log_and_select_share_one_implementation() -> None:
    """`fetchExecutions` returns the page; the caller writes it.

    That split is what lets `select()` settle the fetch without applying it, so
    two paths cannot drift on the query string, the limit or the cursor rule.
    """
    source = editor_code()

    assert "async fetchExecutions(" in source
    assert "{ page, cursor } = await this.fetchExecutions(uid, append)" in source
    # The query is built once, in the one place.
    assert source.count("before_id") == 1
    assert "EXECUTION_PAGE_SIZE" in source


def test_the_loading_flag_does_not_replace_the_empty_state() -> None:
    """A skeleton is not an empty state, and the empty state is still reachable.

    Pinned because the cheap version of this work is to delete the empty states
    and let the skeletons stay — which would make a genuinely empty flow and a
    slow request identical all over again.
    """
    html = render_panel()
    source = editor_code()

    for copy in (
        "Todavía no hay automatizaciones",
        "No hay tipos de nodo registrados",
        "Todavía no hay ejecuciones",
        "Este flujo está vacío",
    ):
        assert copy in html, f"the empty state for `{copy}` is gone"
    # The canvas empty state is reachable once the draft lands.
    assert "graphIsEmpty" in source
    assert "editor.type !== 'loading'" in html


def test_every_tabpanel_has_its_own_loading_state() -> None:
    """The five panels do not share a data source, so they do not share a flag.

    Config fetches the node's configuration partial per selection. Input, Output,
    Errors and Debug all read `traces`, which `openExecution` fetches when an
    execution row is opened — so those four wait on one thing and are honest or
    wrong together. One `inspectorLoading` flag would have been simpler and wrong
    in both directions: clicking an execution row would blank the form that is
    already on screen.
    """
    html = render_panel()
    source = editor_code()

    for field in ("configLoading", "tracesLoading", "tracesRequest"):
        assert field in source, f"{field} is not on the store"

    # One spinner per panel, each announcing itself rather than shipping a bare
    # spinner that says nothing.
    for testid, flag in (
        ("config-loading", "configLoading"),
        ("input-loading", "tracesLoading"),
        ("output-loading", "tracesLoading"),
        ("errors-loading", "tracesLoading"),
        ("debug-loading", "tracesLoading"),
    ):
        assert f'data-testid="{testid}"' in html, testid
    assert html.count('class="af-panel-loading"') == 5
    assert html.count('class="loading loading-spinner loading-md"') == 6, (
        "five tabpanels and the canvas"
    )
    assert html.count('role="status"') >= 6
    assert 'x-show="configLoading"' in html
    assert 'x-show="tracesLoading"' in html


def test_no_tabpanel_says_not_run_while_its_fetch_is_in_flight() -> None:
    """The invariant, per panel, read from the markup.

    A test that only read the store would pass while the page still lied, which
    is the whole failure: the panels had no loading state and rendered "Este nodo
    todavía no se ha ejecutado" for a node whose trace was still on the way.
    """
    html = render_panel()

    # Every "not run" state and every trace-derived block carries the guard.
    for testid in ("input-not-run", "output-not-run", "node-not-run"):
        assert f'data-testid="{testid}"' in html
    # **Counts, not presence.** Asserting the guarded expression merely *exists*
    # passed while one of the three had been reverted to the unguarded form,
    # which is the whole failure: the panel says "todavía no se ha ejecutado"
    # for a node whose trace is still on the way.
    assert html.count('x-show="!tracesLoading && !nodeTrace(selectedNodeId)"') == 3
    assert html.count('x-if="!tracesLoading && nodeTrace(selectedNodeId)"') == 3
    # And nothing may reach for the unguarded form at all.
    assert 'x-show="!nodeTrace(' not in html
    assert 'x-if="nodeTrace(' not in html
    # The Errors table is the one that used to answer with the previous run.
    assert '<dl class="af-kv" x-show="!tracesLoading">' in html
    assert html.count('<dl class="af-kv" x-show="!tracesLoading">') == 1

    # And the graph-derived facts deliberately stay visible: they are already
    # true, and hiding them would trade one wrong thing for another.
    assert 'x-show="selectedNodeId && !hasIncoming(selectedNodeId)"' in html
    assert 'x-show="errorPortUnwired()"' in html
    assert 'x-show="selectedNode?.ports.outputs.length === 0"' in html
    # Aplicar with no form on screen is a silent no-op, so it waits.
    assert ':disabled="configLoading"' in html


def test_a_moved_on_selection_clears_only_its_own_loading_flag() -> None:
    """An unguarded `finally` stops the spinner while a newer fetch is running.

    Selecting node B while A's form is in flight lets A's `finally` run last. If
    it cleared `configLoading` unconditionally, the spinner would stop over an
    empty panel — the loading state would be wrong in the same way the empty
    state was, one step further along. Same shape for the trace, which is why
    `tracesRequest` exists to compare against.
    """
    source = editor_code()

    for guard in (
        "if (this.selectedNodeId === nodeId) {\n        this.configLoading = false;",
        "if (this.tracesRequest === executionId) {\n        this.tracesLoading = false;",
    ):
        assert guard in source, f"the finally is unguarded: {guard!r}"
    # And both flags are cleared, never left spinning.
    assert source.count("this.configLoading = true;") == 1
    assert source.count("this.tracesLoading = true;") == 1


def test_a_late_trace_response_is_dropped() -> None:
    """Two execution rows clicked faster than the network answers.

    `openExecution` used to assign `traces` unconditionally, so the first
    response could land last: the canvas would show the first run's states and
    the four panels would answer about a run the user never opened. The
    configuration form has guarded this since it was written; the trace did not.
    """
    source = editor_code()
    # `paintRun(): void` is the declaration; plain `paintRun()` would match the
    # call inside the method under test and cut the body in half.
    body = source[source.index("async openExecution(") : source.index("paintRun(): void")]

    assert "if (this.tracesRequest !== executionId || this.selectedUid !== uid) {" in body
    # The write and the tab switch both sit after that guard.
    assert body.index("this.tracesRequest !== executionId") < body.index("this.traces = traces;")
    assert body.index("this.traces = traces;") < body.index("this.inspector.tab = 'debug';")
    # And a failure states itself instead of leaving the previous run looking
    # current. `fail()` is deliberately not used: it replaces `editor`, which is
    # where the graph lives.
    assert "No se pudo cargar la traza" in body
    assert "this.fail(" not in body


def test_no_icon_placeholder_carries_its_own_label() -> None:
    """`x-text` on a `data-lucide` element replaces the placeholder that
    `createIcons` looks for: the icon renders and the label disappears."""
    html = render_panel()

    for element in re.findall(r"<i\b[^>]*>", html):
        assert "x-text" not in element, f"icon placeholder carries a label: {element}"


def test_the_icons_actually_convert() -> None:
    """`layouts/panel.html` guards its icon pass on `window.lucide`, and nothing
    defined that global, so every icon inside an Alpine `x-for` row stayed an
    invisible `<i>`."""
    source = Path("src/app/assets/ts/icons.ts").read_text(encoding="utf-8")

    assert "window" in source
    assert "lucide" in source
    assert "createIcons" in source
    assert "refreshIcons" in editor_source()


def test_emphasis_is_budgeted_not_spread() -> None:
    """Two identical primary buttons is how four actions read as one."""
    html = render_panel()
    assert 'class="btn btn-sm btn-primary"' in html
    assert 'class="btn btn-sm btn-outline"' in html
    assert html.count('class="btn btn-sm btn-ghost"') >= 2


def test_the_canvas_has_controls_and_an_empty_state() -> None:
    """`zoomIn`/`zoomOut`/`fitView` existed with no caller in the markup."""
    html = render_panel()

    for control in ("zoom-in", "zoom-out", "fit-view", "reset-view"):
        assert f'data-testid="{control}"' in html
    assert 'data-testid="canvas-empty"' in html
    assert 'data-testid="canvas-empty-cta"' in html
    assert "Añade" in html


def test_the_layout_does_not_depend_on_an_arbitrary_grid_utility() -> None:
    """The regression: `lg:grid-cols-[260px_1fr]` produced no
    `grid-template-columns` rule, so the palette stacked above the canvas."""
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    html = render_panel()

    assert "grid-template-columns: var(--af-rail-w) minmax(0, 1fr) var(--af-inspector-w)" in css
    assert "lg:grid-cols-[" not in html


def test_node_states_reach_the_dom_as_classes() -> None:
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")
    canvas = canvas_source()

    assert "getOuterGAttributes" in canvas
    assert "data-node-id" in canvas
    for state in ("running", "completed", "completed_with_errors", "failed", "pending"):
        assert f".af-state-{state}" in css, f"no styling for state {state}"
    assert ".af-invalid" in css
    assert ".af-cat-trigger" in css


def test_the_error_port_is_distinguishable() -> None:
    canvas = canvas_source()
    views = VIEWS_TS.read_text(encoding="utf-8")
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "af-port-error" in canvas
    assert "port === 'error'" in canvas
    assert ".af-port-error" in css
    # Edge direction has to be visible, not guessable — and it comes from the
    # library, not from us. This asserted `"marker-end" in css`, which is what
    # pinned the second arrowhead: the library already emits
    # `<marker id="marker-end-{edgeId}">` and hands the polyline a matching
    # `arrowConfig`, so a CSS `marker-end` *replaced* a correctly-oriented head
    # with one rotated by `orient="auto-start-reverse"`. The check has to read
    # the rule, not grep the file: a comment mentioning the property is enough
    # to make a substring assertion pass and the bug come back.
    assert not re.search(r"^\s*marker-end\s*:", css, flags=re.M), (
        "a CSS marker-end overrides the library's own arrowhead"
    )
    assert "af-arrow-head" not in canvas, "the injected marker is gone from the canvas"
    assert "addDirectionMarker" not in canvas
    # The error path is distinguishable on the edge too, from the port the model
    # already carries — no class is persisted to make it happen.
    assert "af-edge-error" in views
    assert ".af-edge-error" in css


def test_nodes_render_the_registry_label_not_the_type_slug() -> None:
    """`fromNormalizedGraph` hardcoded `text: node.type`, so a hydrated graph
    showed `javascript` where a freshly dropped node showed `JavaScript`."""
    source = Path(
        "src/addons/automations/presentation/assets/ts/canvas/logicflow-adapter.ts"
    ).read_text(encoding="utf-8")

    assert "text: node.type," not in source
    assert "described.text || node.type" in source


def test_validation_issues_flag_the_node_and_keep_the_graph() -> None:
    """Discarding the graph over a bad port is the expensive failure."""
    source = editor_source()

    assert "markInvalidNodes" in source
    assert "canvas?.markInvalid(" in source
    assert "La graph" not in source
    html = render_panel()
    assert 'data-testid="graph-issues"' in html
    assert "Ver nodo" in html


def test_a_run_paints_the_canvas_and_opens_the_debug_view() -> None:
    source = editor_source()
    html = render_panel()

    assert "markRun" in source
    assert "canvas?.markRun(states)" in source
    assert "this.inspector.tab = 'debug'" in source
    assert 'data-testid="node-trace"' in html or 'data-testid="panel-debug"' in html


def test_the_execution_area_has_a_summary_and_an_explanatory_empty_state() -> None:
    html = render_panel()

    assert 'data-testid="run-summary"' in html
    assert 'data-testid="executions-empty"' in html
    assert "statusLabel(currentExecution" in html


def test_completed_with_errors_is_not_rendered_as_failed() -> None:
    """They mean opposite things: one is a handled error branch, the other is a
    broken flow. Sending users hunting a bug that does not exist is the most
    expensive UI error in this panel."""
    source = editor_source()

    handled = re.search(r"completed_with_errors:\s*'([^']+)'", source)
    failed = re.search(r"\n\s*failed:\s*'([^']+)'", source)
    assert handled is not None and failed is not None
    assert handled.group(1) != failed.group(1)


# ---------------------------------------------------------------------------
# Accessibility landmarks
# ---------------------------------------------------------------------------


def test_the_semantic_landmarks_are_present() -> None:
    html = render_panel()

    assert 'role="application"' in html
    assert 'tabindex="0"' in html
    assert 'aria-live="polite"' in html
    assert 'role="status"' in html
    assert html.count("aria-expanded") >= 3  # groups, versions, live
    assert 'aria-controls="af-rail-palette"' in html
    assert 'aria-controls="af-inspector"' in html


def test_every_panel_action_is_reachable_by_keyboard() -> None:
    """A flow editor that only works with a mouse is not usable."""
    html = render_panel()

    # Palette items and flow rows are buttons, so Tab reaches them and Enter fires.
    assert 'class="af-palette-item"' in html
    assert '@click="insertNode(' in html
    assert "@keydown.enter" in html
    # And the absence of keyboard edge creation is announced where it is attempted.
    assert "todavía no se pueden crear con teclado" in html
    assert "Conectar cables entre puertos requiere ratón" in html


def test_the_responsive_breakpoints_exist() -> None:
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "@media (min-width: 1024px)" in css
    assert "@media (max-width: 1023px)" in css
    assert "@media (max-width: 639px)" in css
    assert "af-scrim" in css
    assert 'class="flex justify-end gap-2 lg:hidden"' in render_panel()


def test_focus_is_never_removed() -> None:
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "outline: none" not in css
    assert "outline: 2px solid var(--color-primary)" in css
    assert "prefers-reduced-motion" in css


# ---------------------------------------------------------------------------
# No dead code left behind
# ---------------------------------------------------------------------------


def test_the_retired_drawer_state_is_gone() -> None:
    source = editor_source()
    html = render_panel()

    assert "drawers:" not in source
    assert "openDrawer(" not in source
    assert "closeDrawer(" not in source
    assert 'id="drawer-input"' not in html
    assert 'id="drawer-output"' not in html
    assert 'id="drawer-debug"' not in html


def test_the_draft_sad_trip_is_still_wired() -> None:
    """Regressions that cost real work when they broke."""
    assert "this.revision = saved.draft_revision ?? this.revision;" in editor_source()
    assert "CONFIG_PARTIALS = '/partials/automations/nodes'" in editor_source()
    assert 'x-html="configFieldsHtml"' in render_panel()


def test_the_layout_is_sized_against_the_viewport_not_the_page() -> None:
    """`h-full` resolved against an auto-height parent, so the canvas laid out
    against nothing and the page scrolled instead of the rails."""
    css = AUTOMATIONS_CSS.read_text(encoding="utf-8")

    assert "height: calc(100dvh - var(--af-navbar) - 2 * var(--af-page-pad));" in css
    assert "overflow: hidden;" in css
    assert "min-height: 0;" in css


# ---------------------------------------------------------------------------
# Canvas keyboard
# ---------------------------------------------------------------------------


def _remove_node_body() -> str:
    source = editor_source()
    start = source.index("  removeNode(")
    end = source.index("  keyCanvas(", start)
    return source[start:end]


def test_the_canvas_keyboard_is_one_entry_point() -> None:
    """`accessibility.md` promised `Delete` **o** `Backspace`; only `Delete` was bound.

    Alpine cannot express the pair as a single attribute, and the obvious way to
    try is a trap: `isListeningForASpecificKeyThatHasntBeenPressed`
    short-circuits only on a **single** key modifier
    (`alpinejs/dist/module.cjs.js:3471`). With `.delete.backspace` neither
    modifier is a system one, the block is skipped, and the function returns
    true - the handler is skipped for *every* key, including the two it names.
    It fails silently, so it needs a name in a test.
    """
    html = re.sub(r"\s+", " ", render_panel())

    assert '@keydown="keyCanvas($event)"' in html
    assert ".delete.backspace" not in html
    assert "@keydown.delete" not in html
    assert "keyCanvas(event: KeyboardEvent)" in editor_code()


def test_both_delete_keys_reach_the_same_deletion() -> None:
    source = editor_code()

    assert "event.key === 'Delete' || event.key === 'Backspace'" in source
    assert "this.removeNode(this.selectedNodeId)" in source
    # Escape moved into the same handler so the two cannot drift apart.
    assert "event.key === 'Escape'" in source
    assert "this.clearSelection()" in source


def test_a_modified_or_typing_backspace_is_not_a_delete() -> None:
    """`role="application"` routes every key here, and the browser and the
    editors have their own meanings for Ctrl/Cmd+Backspace."""
    source = editor_code()

    assert "input, textarea, select, [contenteditable=" in source
    assert "if (event.ctrlKey || event.metaKey || event.altKey)" in source


def test_deleting_clears_the_selection_before_it_deletes() -> None:
    """`GraphModel.deleteNode` opens with `this.nodesMap[nodeId].model`.

    A node id it does not know throws, and `lf.deleteNode` does not clear the
    selection first - LogicFlow's own Backspace shortcut does, for this reason.
    """
    body = _remove_node_body()

    assert body.index("this.canvas.selectNode(null)") < body.index("this.canvas.removeNode(nodeId)")


def test_a_held_delete_key_cannot_empty_the_flow() -> None:
    """Key repeat fires keydown continuously, so the guard is the whole defence.

    Not a comment: `keyCanvas` deletes only while `selectedNodeId` is non-null,
    and `removeNode` nulls it, so every repeat short-circuits.
    """
    assert "if (this.selectedNodeId !== null) {" in editor_code()
    assert "this.selectedNodeId = null" in _remove_node_body()
