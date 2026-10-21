"""Herramientas allowlisted y su alcance.

La lista de herramientas no se amplía en runtime. Los argumentos se
validan en código, y las rutas fuera del alcance se rechazan antes de
tocar el filesystem.
"""

import os
from pathlib import Path

import pytest

from src.modules.ai.errors import PathNotAllowedError, ToolArgumentError, ToolNotAllowedError
from src.modules.ai.tools.schemas import (
    ToolCall,
    ToolRegistry,
    ToolSpec,
    default_tool_specs,
    normalize_path,
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    (workspace / "reports").mkdir(parents=True)
    (workspace / "reports" / "daily.md").write_text("contenido", encoding="utf-8")
    return workspace


def registry(root: Path, handler=None) -> ToolRegistry:
    specs = [
        ToolSpec(
            name="read_document",
            description="Lee un documento.",
            parameters={"path": "string", "limit": "integer"},
            required=("path",),
            handler=handler,
        ),
        ToolSpec(
            name="search",
            description="Busca en el alcance.",
            parameters={"query": "string", "mode": "enum:semantic|lexical"},
            required=("query",),
        ),
    ]
    return ToolRegistry(specs, roots={"read_document": root, "search": root})


class TestAllowlist:
    @pytest.mark.asyncio
    async def test_a_tool_outside_the_list_is_rejected(self):
        reg = registry(Path("."))

        result = await reg.execute(ToolCall(name="run_shell", arguments={}))

        assert result.ok is False
        assert result.error_code == "TOOL_NOT_ALLOWED"

    @pytest.mark.asyncio
    async def test_a_tool_in_the_list_runs(self):
        calls = []

        def handler(**kwargs):
            calls.append(kwargs)
            return "contenido"

        reg = registry(Path("."), handler=handler)

        result = await reg.execute(
            ToolCall(name="read_document", arguments={"path": "reports/daily.md"})
        )

        assert result.ok is True
        assert result.payload == "contenido"
        assert calls == [{"path": "reports/daily.md"}]

    def test_the_contract_tools_are_declared(self):
        names = {spec.name for spec in default_tool_specs()}
        assert names == {
            "read_document",
            "list_documents",
            "search",
            "propose_edit",
            "promote",
        }


class TestArgumentValidation:
    @pytest.mark.asyncio
    async def test_arguments_outside_the_tool_are_discarded(self):
        seen = []

        def handler(**kwargs):
            seen.append(kwargs)
            return "ok"

        reg = registry(Path("."), handler=handler)

        await reg.execute(
            ToolCall(
                name="read_document",
                arguments={"path": "a.md", "sql": "DROP TABLE users"},
            )
        )

        assert seen == [{"path": "a.md"}]

    @pytest.mark.asyncio
    async def test_arguments_the_model_cannot_decide_are_discarded(self):
        seen = []

        def handler(**kwargs):
            seen.append(kwargs)
            return "ok"

        reg = registry(Path("."), handler=handler)

        await reg.execute(
            ToolCall(
                name="read_document",
                arguments={
                    "path": "a.md",
                    "user_id": 99,
                    "workspace_id": 7,
                    "recipient_actor_id": 3,
                },
            )
        )

        assert seen == [{"path": "a.md"}]

    @pytest.mark.asyncio
    async def test_an_argument_outside_its_enum_is_rejected(self):
        reg = registry(Path("."))

        result = await reg.execute(
            ToolCall(name="search", arguments={"query": "x", "mode": "inventado"})
        )

        assert result.ok is False
        assert result.error_code == ToolArgumentError.code

    @pytest.mark.asyncio
    async def test_a_missing_required_argument_is_rejected(self):
        reg = registry(Path("."))

        result = await reg.execute(ToolCall(name="read_document", arguments={}))

        assert result.ok is False
        assert result.error_code == ToolArgumentError.code

    @pytest.mark.asyncio
    async def test_a_wrong_type_is_rejected(self):
        reg = registry(Path("."))

        result = await reg.execute(
            ToolCall(name="read_document", arguments={"path": 42})
        )

        assert result.ok is False
        assert result.error_code == ToolArgumentError.code


class TestPathScope:
    def test_an_absolute_path_is_rejected(self, root: Path):
        with pytest.raises(PathNotAllowedError):
            normalize_path("/etc/passwd", root)

    def test_a_traversal_is_rejected(self, root: Path):
        with pytest.raises(PathNotAllowedError):
            normalize_path("../../etc/passwd", root)

    def test_a_path_inside_the_root_is_normalized(self, root: Path):
        assert normalize_path("reports/daily.md", root) == "reports/daily.md"

    def test_an_empty_path_is_rejected(self, root: Path):
        with pytest.raises(PathNotAllowedError):
            normalize_path("   ", root)

    @pytest.mark.skipif(
        os.name == "nt", reason="symlinks requieren privilegios en Windows"
    )
    def test_a_symlink_out_of_the_root_is_rejected(self, root: Path, tmp_path: Path):
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text("secreto", encoding="utf-8")
        (root / "reports" / "link.md").symlink_to(outside / "secret.md")

        with pytest.raises(PathNotAllowedError):
            normalize_path("reports/link.md", root)

    def test_the_tool_resolves_paths_against_its_own_root(self, root: Path):
        reg = registry(root)

        assert reg.resolve_path("read_document", "reports/daily.md") == (
            "reports/daily.md"
        )

    def test_a_tool_without_path_scope_rejects_paths(self, root: Path):
        reg = ToolRegistry(default_tool_specs(), roots={})

        with pytest.raises(PathNotAllowedError):
            reg.resolve_path("read_document", "reports/daily.md")
