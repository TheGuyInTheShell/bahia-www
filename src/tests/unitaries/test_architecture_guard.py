"""
Architectural guard: layering rules enforcement.

The flow is always Controller/Template/API -> Service -> Repository.
Database access lives ONLY in repositories (src/modules/<m>/repository.py
and src/domain/repository/<domain>.py). Services must never run queries.

ALLOWLIST shrinks as modules migrate to the repository pattern. It NEVER
grows: new violations fail, and files in the allowlist that no longer
violate fail too (forcing removal). Do not add entries to make code pass.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

SERVICE_GLOBS = (
    "src/modules/**/services.py",
    "src/domain/services/**/*.py",
    "src/addons/**/services.py",
)

DB_TOKENS = re.compile(
    r"db\.execute\(|db\.add\(|db\.flush\(|db\.commit\(|db\.rollback\(|"
    r"db\.scalar\(|db\.scalars\(|db\.get\(|db\.delete\(|db\.refresh\(|"
    r"find_one\(|find_by_colunm\(|"
    r"\.save\(db|\.update\(db|\.delete\(db|"
    # `\b` evita que un sufijo de nombre (`context(`, `chunk_text(`) cuente
    # como la llamada SQLAlchemy `text(`.
    r"\bselect\(|\btext\("
)

# Shrinking allowlist of files that still violate the layering rules
# during the repository migration. ONLY remove entries, never add.
ALLOWLIST = {
    "src/modules/permissions/services.py",
    "src/modules/permissions/meta/services.py",
    "src/modules/roles/services.py",
    "src/modules/role_permissions/services.py",
    "src/domain/services/menu.py",
}


def _service_files() -> list[Path]:
    files: list[Path] = []
    for glob in SERVICE_GLOBS:
        files.extend(ROOT.glob(glob))
    return sorted(files)


def _posix_rel(path: Path) -> str:
    return str(path.relative_to(ROOT)).replace("\\", "/")


def _violations(path: Path) -> list[str]:
    matches = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if DB_TOKENS.search(line):
            matches.append(f"{path.name}:{i}: {line.strip()}")
    return matches


def test_services_never_touch_the_database():
    allowed = {_posix_rel(p) for p in _service_files() if _posix_rel(p) in ALLOWLIST}
    violations = {}
    stale_allowlist = []

    for path in _service_files():
        rel = _posix_rel(path)
        found = _violations(path)
        if found and rel not in allowed:
            violations[rel] = found
        elif not found and rel in allowed:
            stale_allowlist.append(rel)

    assert not violations, (
        "Services must never touch the database. Move queries to the module repository "
        "(src/modules/<m>/repository.py) or domain repository (src/domain/repository/<d>.py).\n"
        + "\n".join(f"{rel}:\n  " + "\n  ".join(v[:3]) for rel, v in violations.items())
    )

    assert not stale_allowlist, (
        "These files no longer violate the layering rules — remove them from ALLOWLIST. "
        "The allowlist only shrinks, never grows:\n" + "\n".join(stale_allowlist)
    )
