"""Alcance negativo del MVP.

El spec es explícito sobre lo que **no** existe en este corte: borrado
físico, ejecución de shell o herramientas libres, checkpoint durable,
colas y fallback de síntesis.

Estas pruebas no comprueban el comportamiento: comprueban que el código
no contiene esas capacidades.
"""

import io
import re
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

#: Módulos que pasan por la revisión de alcance.
SCOPE_ROOTS = (
    "src/modules/workspaces",
    "src/modules/knowledge",
    "src/modules/ai",
    "src/modules/documents",
)

#: Superficies HTTP de la feature.
FEATURE_PREFIXES = (
    "/api/v1/workspaces",
    "/api/v1/knowledge",
    "/api/v1/operations",
    "/api/v1/invitations",
)


def python_files(*roots: str) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        base = ROOT / root
        if not base.exists():
            continue
        found.extend(path for path in base.rglob("*.py"))
    return found


def code_without_prose(path: Path) -> str:
    """Código del fichero sin comentarios ni cadenas.

    Permite comprobar que una capacidad no existe en el código aunque la
    prosa la describa.
    """
    source = path.read_text(encoding="utf-8")
    kept: list[str] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            kept.append(token.string)
    except tokenize.TokenError:  # pragma: no cover — fichero no tokenizable
        return source
    return " ".join(kept)


def module_path(obj) -> Path:
    """Ruta del fichero donde vive un objeto."""
    return ROOT / Path(obj.__module__.replace(".", "/")).with_suffix(".py")


class TestNoPhysicalDeletion:
    def test_no_physical_delete_route_exists(self):
        """No hay ninguna ruta que borre un workspace o un documento."""
        from main import app

        forbidden = re.compile(
            r"/(delete|destroy|remove|purge|hard[-_]?delete)", re.IGNORECASE
        )
        paths = [
            path
            for path in app.openapi().get("paths", {})
            if path.startswith(FEATURE_PREFIXES)
        ]

        assert paths, "the OpenAPI schema has no feature routes"
        offenders = [path for path in paths if forbidden.search(path)]
        assert offenders == []

    def test_the_only_delete_route_is_a_revocation(self):
        """La única ruta DELETE de la superficie revoca, no borra.

        Revocar una invitación es un borrado lógico: la fila se marca y
        el workspace conserva su historial.
        """
        from main import app

        schema = app.openapi()
        delete_routes = [
            path
            for path, operations in schema.get("paths", {}).items()
            if "delete" in operations and path.startswith(FEATURE_PREFIXES)
        ]

        assert all("invitations" in path for path in delete_routes), delete_routes

    def test_the_repository_soft_deletes_instead_of_dropping(self):
        """El borrado lógico marca `is_deleted`; no borra la fila."""
        for path in python_files(*SCOPE_ROOTS):
            text = path.read_text(encoding="utf-8")
            assert "delete()" not in text or "is_deleted" in text, (
                f"{path} removes rows instead of marking them as deleted"
            )


class TestNoFreeExecution:
    def test_no_shell_tool_is_declared(self):
        """Las herramientas permitidas no incluyen shell ni SQL."""
        from src.modules.ai.tools.schemas import default_tool_specs

        names = {spec.name for spec in default_tool_specs()}
        forbidden = {"shell", "bash", "run_command", "exec", "sql", "query", "python"}

        assert names & forbidden == set()

    def test_no_subprocess_is_used_outside_the_git_service(self):
        """Solo el servicio de Git habla con el sistema."""
        for path in python_files(*SCOPE_ROOTS):
            parts = path.parts
            if "git" in parts and "documents" in parts:
                continue
            text = path.read_text(encoding="utf-8")
            assert "subprocess" not in text, f"{path} spawns a process"

    def test_no_dynamic_execution_is_used(self):
        for path in python_files(*SCOPE_ROOTS):
            code = code_without_prose(path)
            assert "eval(" not in code
            assert "exec(" not in code
            assert "os.system" not in code


class TestNoCheckpointOrQueue:
    def test_the_graph_does_not_use_a_checkpointer(self):
        """El grafo responde por petición: no hay checkpoint durable."""
        from src.modules.ai.graph.services import OperationRuntime

        code = code_without_prose(module_path(OperationRuntime)).lower()

        assert "checkpointer" not in code
        assert "memorysaver" not in code
        assert "sqlitesaver" not in code

    def test_no_queue_or_worker_is_configured(self):
        for path in python_files(*SCOPE_ROOTS):
            code = code_without_prose(path).lower()
            assert "celery" not in code
            assert "rq.dqueue" not in code
            assert "backgroundtasks" not in code


class TestNoSynthesisFallback:
    def test_the_synthesis_provider_does_not_fall_back(self):
        """Sin proveedor no hay respuesta: no se inventa ni se degrada."""
        from src.modules.ai.synthesis.services import GeminiSynthesisProvider

        code = code_without_prose(module_path(GeminiSynthesisProvider)).lower()

        assert "fallback" not in code
        assert "except providerunavailable" not in code

    def test_the_classifier_does_not_fall_back_to_regex(self):
        """El regex solo actúa si el clasificador no existe, no si falla."""
        from src.modules.ai.commands.services import IntentResolver

        code = code_without_prose(module_path(IntentResolver)).lower()

        assert "fallback" not in code
        assert "regex" not in code
