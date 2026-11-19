"""Guard: every domain error owns its HTTP status.

The HTTP layer renders whatever the error class declares, so a class that
forgets ``status_code`` would silently inherit a status from its base
instead of choosing one. The API no longer keeps a code-to-status table.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SEARCH_ROOTS = (ROOT / "src", ROOT / "core" / "lib")


def _python_files():
    for root in SEARCH_ROOTS:
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts or "tests" in path.parts:
                continue
            yield path


def _error_bases(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def _declared_fields(node: ast.ClassDef) -> set[str]:
    fields: set[str] = set()
    for statement in node.body:
        targets = []
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets = [statement.target]
        for target in targets:
            if isinstance(target, ast.Name):
                fields.add(target.id)
    return fields


def test_every_domain_error_class_declares_its_status_code():
    """A class that declares a stable ``code`` also owns its HTTP status.

    Internal helper exceptions (``ValueError``, ``RuntimeError`` subclasses)
    are not HTTP-facing errors and do not participate in the contract.
    """
    missing = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if not any(name.endswith("Error") for name in _error_bases(node)):
                continue
            fields = _declared_fields(node)
            if "code" not in fields:
                continue
            if "status_code" not in fields:
                missing.append(f"{path.relative_to(ROOT)}:{node.lineno}:{node.name}")

    assert missing == []


def test_the_api_does_not_keep_a_shared_utils_package():
    offenders = []
    for path in (ROOT / "src").rglob("*.py"):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "src.api.utils" in text or "from .utils import" in text:
            offenders.append(str(path.relative_to(ROOT)))

    assert offenders == []
    assert not (ROOT / "src" / "api" / "utils").exists()
