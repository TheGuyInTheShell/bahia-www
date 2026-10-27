"""Siembra el corpus RAG local con la arquitectura pactada del MVP.

Los documentos versionados en ``data/fixtures/rag`` se copian a los
repositorios Git que el backend lee en desarrollo. El sembrado es
idempotente: solo escribe los documentos cuyo contenido cambió y crea un
commit por repositorio cuando hay cambios.

Uso:
    python scripts/dev/seed_rag_corpus.py
    python scripts/dev/seed_rag_corpus.py --root data/repos
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core.config.settings import settings  # noqa: E402
from src.modules.documents.git.schemas import CommitContext  # noqa: E402
from src.modules.documents.git.services import GitService  # noqa: E402

FIXTURES_ROOT = BACKEND_ROOT / "data" / "fixtures" / "rag"

#: Repositorio de destino -> carpeta de fixtures que lo alimenta.
REPOSITORIES = {
    "knowledge": "knowledge",
    "quickstart-workspace": "workspace",
}

#: Rutas de la estructura anterior que el sembrado retira al migrar.
LEGACY_PATHS = {
    "knowledge": (
        "reports/shared/reports/daily.md",
        "jobs/shared/nightly-sync.md",
    ),
    "quickstart-workspace": (
        "reports/daily.md",
        "reports/index.md",
        "jobs/monthly-close.md",
        "jobs/index.md",
        "artifacts/release-checklist.md",
        "artifacts/index.md",
        "decisions/rag-index.md",
        "decisions/index.md",
    ),
}


def seed_corpus(
    root: Path,
    fixtures: Path = FIXTURES_ROOT,
    user_label: str = "rag-fixtures",
    prune_legacy: bool = False,
) -> dict[str, list[str]]:
    """Copia los fixtures y confirma los cambios de cada repositorio.

    Devuelve las rutas modificadas por repositorio. Una segunda ejecución
    sin cambios devuelve listas vacías y no crea commits. ``prune_legacy``
    retira las rutas planas de la estructura anterior; está desactivado
    por defecto para no borrar contenido ajeno al corpus de prueba.
    """
    written: dict[str, list[str]] = {}
    for repo_ref, fixture_name in REPOSITORIES.items():
        source = Path(fixtures) / fixture_name
        git = GitService(Path(root) / repo_ref, repo_id=repo_ref)
        git.ensure_repository()

        changed: list[str] = []
        for path in sorted(source.rglob("*.md")):
            relative = path.relative_to(source).as_posix()
            content = path.read_text(encoding="utf-8")
            if git.exists(relative) and git.read(relative) == content:
                continue
            git.write_atomic(relative, content)
            changed.append(relative)

        if prune_legacy:
            for legacy in LEGACY_PATHS.get(repo_ref, ()):
                if not git.exists(legacy):
                    continue
                git.resolve_path(legacy).unlink()
                changed.append(legacy)

        if changed:
            git.commit(
                changed,
                f"Seed RAG corpus for {repo_ref}",
                CommitContext(
                    user_id=0,
                    user_label=user_label,
                    source="rag-fixtures",
                ),
            )
        written[repo_ref] = changed
    return written


def _default_root() -> Path:
    root = Path(settings.WORKSPACE_REPOS_ROOT)
    return root if root.is_absolute() else BACKEND_ROOT / root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=_default_root(),
        help="Raíz de los repositorios del corpus.",
    )
    parser.add_argument(
        "--prune-legacy",
        action="store_true",
        help="Retira las rutas planas de la estructura anterior.",
    )
    args = parser.parse_args()

    written = seed_corpus(args.root, prune_legacy=args.prune_legacy)
    for repo_ref, paths in written.items():
        print(f"{repo_ref}: {len(paths)} documento(s) actualizados")
        for path in paths:
            print(f"  - {path}")


if __name__ == "__main__":
    main()
