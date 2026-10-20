"""Adapter contract: round trip, port mapping and the retired-library guard.

`serializeGraph(toNormalizedGraph(canvas_shape))` must equal the canvas shape.
That is the property that guarantees no canvas edit loses a port on save, and it
is asserted here rather than trusted.

The adapter only imports types, so `node --experimental-strip-types` runs it
directly: no browser, no bundler, no build step in the test loop.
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
ADAPTER = ASSETS / "canvas/logicflow-adapter.ts"
CANVAS = ASSETS / "canvas/canvas.ts"
EDITOR = ASSETS / "pages/editor.ts"
ADDON = Path("src/addons/automations")
RETIRED = "drawflow"

MANUAL: dict[str, Any] = {
    "type": "manual",
    "input_ports": [],
    "output_ports": ["output"],
    "dynamic_input_ports": False,
    "dynamic_output_ports": False,
}

JAVASCRIPT: dict[str, Any] = {
    "type": "javascript",
    "input_ports": ["input"],
    "output_ports": ["output", "error"],
    "dynamic_input_ports": False,
    "dynamic_output_ports": False,
}

GRAPH: dict[str, Any] = {
    "schema_version": 1,
    "nodes": [
        {
            "id": "t",
            "type": "manual",
            "version": 1,
            "x": 0,
            "y": 0,
            "config": {},
            "is_trigger": True,
        },
        {
            "id": "n1",
            "type": "javascript",
            "version": 3,
            "x": 240,
            "y": 80,
            "config": {"code": "return {}"},
            "is_trigger": False,
        },
    ],
    "edges": [
        {"source": "t", "target": "n1", "source_port": "output", "target_port": "input"}
    ],
}


def _js(value: object) -> str:
    return json.dumps(value)


def _evaluate(body: str) -> Any:
    """Runs a JS body against the adapter and returns the JSON it returns.

    The body must end in `return`, so it accepts both a single expression and
    several verification steps.
    """
    node = shutil.which("node")
    assert node is not None, "node is required to verify the canvas adapter"
    # Relative specifier, not a bare one: node would look for it in node_modules.
    specifier = f"./{ADAPTER.as_posix()}"
    script = (
        f"import * as a from {_js(specifier)};\n"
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


def _graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "nodes": [
            {"version": 1, "x": 0, "y": 0, "config": {}, "is_trigger": False, **node}
            for node in nodes
        ],
        "edges": [
            {"source_port": "output", "target_port": "input", **edge} for edge in edges
        ],
    }


# ---------------------------------------------------------------------------
# T111 — round trip
# ---------------------------------------------------------------------------


def test_round_trip_preserves_the_backend_dto() -> None:
    """Invariant 6 of `contracts/canvas.md`, in the shape the backend consumes."""
    result = _evaluate(
        f"return a.serializeGraph(a.toNormalizedGraph({_js(GRAPH)}).graph);"
    )
    assert result == GRAPH


def test_round_trip_is_idempotent_through_the_canvas_shape() -> None:
    """Canvas -> DTO -> canvas -> DTO. No pass loses a port."""
    canvas = {
        "nodes": [
            {
                "id": "n1",
                "type": "javascript",
                "x": 40,
                "y": 60,
                "properties": {"config": {"code": "x"}, "is_trigger": False, "version": 2},
            },
            {
                "id": "n2",
                "type": "finish",
                "x": 320,
                "y": 60,
                "properties": {"config": {}, "is_trigger": False, "version": 1},
            },
        ],
        "edges": [
            {
                "id": "e1",
                "sourceNodeId": "n1",
                "sourceAnchorId": "error",
                "targetNodeId": "n2",
                "targetAnchorId": "input",
            }
        ],
    }
    first, again = _evaluate(
        f"const first = a.toNormalizedGraph({_js(canvas)}).graph;"
        "const again = a.toNormalizedGraph(a.serializeGraph(first)).graph;"
        "return [a.serializeGraph(first), a.serializeGraph(again)];"
    )
    assert first == again
    assert first["edges"] == [
        {"source": "n1", "target": "n2", "source_port": "error", "target_port": "input"}
    ]
    assert first["nodes"][0]["x"] == 40
    assert first["nodes"][0]["version"] == 2


def test_canvas_anchors_map_one_to_one_onto_ports() -> None:
    """A named anchor *is* a port: the edge keeps its identity."""
    edge = _evaluate(
        f"return a.fromNormalizedGraph(a.toNormalizedGraph({_js(GRAPH)}).graph).edges[0];"
    )
    assert edge["sourceNodeId"] == "t"
    assert edge["sourceAnchorId"] == "output"
    assert edge["targetNodeId"] == "n1"
    assert edge["targetAnchorId"] == "input"


def test_missing_anchors_fall_back_to_registry_defaults() -> None:
    result = _evaluate(
        "return a.toNormalizedGraph({ nodes: [{ id: 'a', type: 'x' }, { id: 'b', type: 'y' }],"
        " edges: [{ source: 'a', target: 'b' }] }).graph.edges[0];"
    )
    assert result == {
        "source": "a",
        "target": "b",
        "source_port": "output",
        "target_port": "input",
    }


def test_version_position_and_config_defaults_are_applied() -> None:
    result = _evaluate(
        "return a.toNormalizedGraph({ nodes: [{ id: 'a', type: 'x' }], edges: [] })"
        ".graph.nodes[0];"
    )
    assert result == {
        "id": "a",
        "type": "x",
        "version": 1,
        "x": 0,
        "y": 0,
        "config": {},
        "is_trigger": False,
    }


# ---------------------------------------------------------------------------
# Validation codes — `contracts/canvas.md`
# ---------------------------------------------------------------------------


def test_unsupported_schema_version_is_reported_not_coerced() -> None:
    result = _evaluate(
        "return a.toNormalizedGraph({ schema_version: 99, nodes: [], edges: [] }).issues;"
    )
    assert result == [
        {
            "path": "schema_version",
            "code": "version_not_supported",
            "message": "unsupported graph schema version: 99",
        }
    ]


def test_a_non_object_graph_is_rejected() -> None:
    result = _evaluate("return a.toNormalizedGraph('nope').issues;")
    assert result == [
        {"path": "root", "code": "graph_invalid", "message": "graph must be an object"}
    ]


def test_node_issues_use_the_documented_codes() -> None:
    result = _evaluate(
        "return a.toNormalizedGraph({ nodes: [{ id: 'a' }, 'nope', { id: 'b', type: 't' },"
        " { id: 'b', type: 't' }], edges: [] }).issues.map((issue) => issue.code);"
    )
    assert result == ["node_invalid", "node_invalid", "node_duplicate"]


def test_an_edge_without_endpoints_is_rejected() -> None:
    result = _evaluate(
        "return a.toNormalizedGraph({ nodes: [{ id: 'a', type: 't' }],"
        " edges: [{ source: 'a' }] }).issues.map((issue) => issue.code);"
    )
    assert result == ["connection_invalid"]


def test_port_validation_compares_against_registry_metadata() -> None:
    """T114: still compares against `output_ports` / `input_ports` of the registry."""
    graph = _graph(
        [{"id": "a", "type": "javascript"}, {"id": "b", "type": "javascript"}],
        [{"source": "a", "target": "b", "source_port": "nope", "target_port": "nope"}],
    )
    result = _evaluate(
        f"return a.validateGraphPorts(a.toNormalizedGraph({_js(graph)}).graph,"
        f" [{_js(JAVASCRIPT)}]);"
    )
    assert [issue["code"] for issue in result] == ["port_unknown", "port_unknown"]
    assert result[0]["path"] == "edges[0].source_port"
    assert result[1]["path"] == "edges[0].target_port"


def test_a_valid_graph_produces_no_port_issue() -> None:
    result = _evaluate(
        f"return a.validateGraphPorts(a.toNormalizedGraph({_js(GRAPH)}).graph,"
        f" [{_js(JAVASCRIPT)}, {_js(MANUAL)}]);"
    )
    assert result == []


def test_dynamic_ports_never_report_an_issue() -> None:
    dynamic = {**JAVASCRIPT, "dynamic_output_ports": True, "dynamic_input_ports": True}
    graph = _graph(
        [{"id": "a", "type": "javascript"}, {"id": "b", "type": "javascript"}],
        [{"source": "a", "target": "b", "source_port": "branch_3", "target_port": "merge_2"}],
    )
    result = _evaluate(
        f"return a.validateGraphPorts(a.toNormalizedGraph({_js(graph)}).graph,"
        f" [{_js(dynamic)}]);"
    )
    assert result == []


def test_an_edge_to_a_missing_node_is_reported() -> None:
    graph = _graph([{"id": "a", "type": "javascript"}], [{"source": "a", "target": "ghost"}])
    result = _evaluate(
        f"return a.validateGraphPorts(a.toNormalizedGraph({_js(graph)}).graph,"
        f" [{_js(JAVASCRIPT)}]).map((issue) => issue.code);"
    )
    assert result == ["edge_endpoint_unknown"]


def test_an_unknown_node_type_is_reported() -> None:
    graph = _graph([{"id": "a", "type": "nope"}], [])
    result = _evaluate(
        f"return a.validateGraphPorts(a.toNormalizedGraph({_js(graph)}).graph,"
        f" [{_js(JAVASCRIPT)}]).map((issue) => issue.code);"
    )
    assert result == ["node_unknown"]


def test_triggers_validate_as_nodes_without_input_ports() -> None:
    result = _evaluate(f"return a.triggerAsNodeMetadata({_js(MANUAL)});")
    assert result == MANUAL


# ---------------------------------------------------------------------------
# Edge routing graphs — every one the canvas has to draw left to right
# ---------------------------------------------------------------------------


def _edge_through(graph: dict[str, Any]) -> dict[str, Any]:
    """`serialize -> render -> serialize` for a whole graph, plus its edges.

    The rendering half is `fromNormalizedGraph`; `serializeGraph` is the same
    `toNormalizedGraph` round trip the autosave performs. Asserting on both ends
    of that is what proves an edge leaves the source output and arrives at the
    target input by name, rather than merely existing.
    """
    return _evaluate(
        f"const g = a.toNormalizedGraph({_js(graph)}).graph;"
        "const rendered = a.fromNormalizedGraph(g);"
        "return { saved: a.serializeGraph(g), rendered: rendered.edges };"
    )


def test_manual_to_http_request_to_finish_keeps_its_endpoints() -> None:
    graph = _graph(
        [
            {"id": "t", "type": "manual", "is_trigger": True},
            {"id": "http", "type": "http_request"},
            {"id": "done", "type": "finish"},
        ],
        [
            {"source": "t", "target": "http"},
            {"source": "http", "target": "done"},
        ],
    )
    result = _edge_through(graph)

    assert result["saved"]["edges"] == [
        {"source": "t", "target": "http", "source_port": "output", "target_port": "input"},
        {"source": "http", "target": "done", "source_port": "output", "target_port": "input"},
    ]
    # No dangling endpoint: every rendered edge names a node and a port on both
    # sides, and the two survive a second pass unchanged.
    again = _evaluate(
        f"const g = a.toNormalizedGraph({_js(result['saved'])}).graph;"
        "return a.serializeGraph(g);",
    )
    assert again == result["saved"]


def test_a_decision_keeps_its_branches_in_order() -> None:
    graph = _graph(
        [
            {"id": "t", "type": "manual", "is_trigger": True},
            {"id": "d", "type": "decision"},
            {"id": "yes", "type": "finish"},
            {"id": "no", "type": "finish"},
        ],
        [
            {"source": "t", "target": "d"},
            {"source": "d", "target": "yes", "source_port": "output"},
            {"source": "d", "target": "no", "source_port": "limit"},
        ],
    )
    saved = _edge_through(graph)["saved"]

    assert [(e["source"], e["source_port"], e["target"]) for e in saved["edges"]] == [
        ("t", "output", "d"),
        ("d", "output", "yes"),
        ("d", "limit", "no"),
    ], "two branches out of one node must not collapse into each other"


def test_the_error_output_stays_its_own_port() -> None:
    graph = _graph(
        [
            {"id": "t", "type": "manual", "is_trigger": True},
            {"id": "js", "type": "javascript"},
            {"id": "rescue", "type": "finish"},
            {"id": "ok", "type": "finish"},
        ],
        [
            {"source": "t", "target": "js"},
            {"source": "js", "target": "rescue", "source_port": "error"},
            {"source": "js", "target": "ok", "source_port": "output"},
        ],
    )
    result = _edge_through(graph)
    ports = {(e["source"], e["source_port"]): e["target"] for e in result["saved"]["edges"]}

    assert ports[("js", "error")] == "rescue"
    assert ports[("js", "output")] == "ok"
    # The error port rides the wire by name and the renderer is told which anchor
    # to start from, which is what the edge view turns into the error style.
    assert result["rendered"][1]["sourceAnchorId"] == "error"


def test_dynamic_output_ports_round_trip_by_name() -> None:
    """`decision` gains its ports from its rules, so the name is only known later."""
    graph = _graph(
        [
            {"id": "t", "type": "manual", "is_trigger": True},
            {"id": "d", "type": "decision"},
            {"id": "a", "type": "finish"},
            {"id": "b", "type": "finish"},
            {"id": "c", "type": "finish"},
            {"id": "m", "type": "merge"},
        ],
        [
            {"source": "t", "target": "d"},
            {"source": "d", "target": "a", "source_port": "rule_1"},
            {"source": "d", "target": "b", "source_port": "rule_2"},
            {"source": "d", "target": "c", "source_port": "rule_3"},
            {"source": "d", "target": "m", "source_port": "error"},
        ],
    )
    result = _edge_through(graph)
    names = [e["source_port"] for e in result["saved"]["edges"] if e["source"] == "d"]

    assert names == ["rule_1", "rule_2", "rule_3", "error"]
    anchors = [e["sourceAnchorId"] for e in result["rendered"] if e["sourceNodeId"] == "d"]
    assert anchors == names, "the anchor is the port; a rename here loses a branch"


def test_a_graph_read_from_json_renders_again_identically() -> None:
    """Hydration has to be a fixed point, or a flow drifts every time it is opened."""
    graph = _graph(
        [
            {"id": "t", "type": "manual", "is_trigger": True},
            {"id": "js", "type": "javascript", "config": {"code": "return 1"}},
        ],
        [{"source": "t", "target": "js"}],
    )
    result = _evaluate(
        f"const first = a.toNormalizedGraph({_js(graph)}).graph;"
        "const once = a.serializeGraph(first);"
        "const again = a.toNormalizedGraph(once).graph;"
        "return { once, twice: a.serializeGraph(again), rendered: a.fromNormalizedGraph(again) };",
    )

    assert result["once"] == result["twice"]
    assert result["once"] == graph
    # Re-rendering what came back produces the same endpoints, not fresh ones.
    assert result["rendered"]["edges"] == [
        {
            "id": result["rendered"]["edges"][0]["id"],
            "type": "polyline",
            "sourceNodeId": "t",
            "sourceAnchorId": "output",
            "targetNodeId": "js",
            "targetAnchorId": "input",
        }
    ]
    assert result["rendered"]["nodes"][1]["text"], "a hydrated node keeps its label"
    assert result["rendered"]["nodes"][1]["properties"]["config"] == {"code": "return 1"}


# ---------------------------------------------------------------------------
# T116 / FR-026 / FR-028 — guard on the retired library
# ---------------------------------------------------------------------------


def _code_without_comments(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//.*", "", source)


def test_no_executable_reference_to_the_retired_library_in_the_bundle() -> None:
    """FR-028: imports, paths, test ids and generated artifacts."""
    offenders = [
        path.as_posix()
        for path in [
            *ASSETS.rglob("*.ts"),
            *(p for p in ADDON.rglob("*.py") if "tests" not in p.parts),
        ]
        if RETIRED in _code_without_comments(path).lower()
        or RETIRED in path.as_posix().lower()
    ]
    assert offenders == []


def test_the_retired_library_is_gone_from_the_dependency_tree() -> None:
    manifest = json.loads((ADDON / "package.json").read_text("utf-8"))
    dependencies = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
    assert RETIRED not in dependencies
    assert "@logicflow/extension" not in dependencies
    assert dependencies["@logicflow/core"] == "^2.2.5"


def test_the_canvas_dependency_lives_in_the_addon_workspace_only() -> None:
    root = json.loads(Path("package.json").read_text("utf-8"))
    root_dependencies = {**root.get("dependencies", {}), **root.get("devDependencies", {})}
    assert "@logicflow/core" not in root_dependencies
    assert "src/addons/*" in root["workspaces"]


def test_the_canvas_module_uses_the_real_canvas_library() -> None:
    source = CANVAS.read_text(encoding="utf-8")
    assert "from '@logicflow/core'" in source
    assert "@logicflow/core/dist/index.css" in source


def test_the_editor_bundle_never_owns_an_alpine_runtime() -> None:
    """The addon hooks into the app's Alpine instance; it does not ship its own."""
    code = _code_without_comments(EDITOR)
    assert "from 'alpinejs'" not in code
    assert 'from "alpinejs"' not in code
    assert "Alpine.start()" not in code
    assert "window.Alpine" in code

