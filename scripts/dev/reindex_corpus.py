"""Reindexa el Markdown canónico de un scope con la configuración vigente.

Uso:
    python scripts/dev/reindex_corpus.py --scope knowledge --repo-ref knowledge
    python scripts/dev/reindex_corpus.py --scope workspace \
        --repo-ref workspace/equipo --workspace-id 7

Un fallo del provider deja el documento ``stale``: la reindexación no
revierte ni oculta el contenido canónico.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core.config.settings import settings  # noqa: E402
from core.database import SessionAsync  # noqa: E402
from src.modules.documents.git.locator import RepositoryLocator  # noqa: E402
from src.modules.documents.git.services import GitService  # noqa: E402
from src.modules.documents.index.services import IndexService  # noqa: E402
from src.modules.documents.search.services import DocumentService  # noqa: E402
from src.modules.knowledge.document.repository import (  # noqa: E402
    KnowledgeDocumentRepository,
)
from src.modules.knowledge.embedding.repository import (  # noqa: E402
    KnowledgeEmbeddingRepository,
)
from src.modules.workspaces.document.repository import (  # noqa: E402
    DocumentRepository,
)
from src.modules.workspaces.embedding.repository import (  # noqa: E402
    EmbeddingRepository,
)


async def reindex_corpus(
    scope: str,
    repo_ref: str,
    workspace_id: int | None = None,
    root: Path | None = None,
) -> dict[str, int]:
    locator = RepositoryLocator(root)
    git = GitService(locator.resolve(repo_ref), repo_id=repo_ref)
    index = IndexService(git)
    documents = DocumentService(git)

    counts = {"ready": 0, "stale": 0}
    async with SessionAsync() as db:
        for path in git.list_documents():
            summary = documents.read_document(path)
            content = documents.read_content(path)
            prepared = await index.prepare_markdown(summary, content)

            if scope == "knowledge":
                document = await KnowledgeDocumentRepository().upsert_document_ref(
                    path=prepared.path,
                    git_repo_id=repo_ref,
                    head_commit=summary.head_commit,
                    content_hash=prepared.content_hash,
                    index_status=prepared.status,
                    db=db,
                )
                if prepared.ready:
                    await KnowledgeEmbeddingRepository().replace_for_document(
                        document.id,
                        prepared.content_hash,
                        [dict(chunk) for chunk in prepared.chunks],
                        prepared.model_id,
                        prepared.model_version,
                        prepared.dimensions,
                        db=db,
                    )
            else:
                if workspace_id is None:
                    raise SystemExit("--workspace-id is required for workspace scope")
                document = await DocumentRepository().upsert_document_ref(
                    workspace_id=workspace_id,
                    path=prepared.path,
                    git_repo_id=repo_ref,
                    head_commit=summary.head_commit,
                    content_hash=prepared.content_hash,
                    index_status=prepared.status,
                    db=db,
                )
                if prepared.ready:
                    await EmbeddingRepository().replace_for_document(
                        document.id,
                        prepared.content_hash,
                        [dict(chunk) for chunk in prepared.chunks],
                        prepared.model_id,
                        prepared.model_version,
                        prepared.dimensions,
                        db=db,
                    )
            counts[prepared.status] = counts.get(prepared.status, 0) + 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("knowledge", "workspace"), required=True)
    parser.add_argument("--repo-ref", required=True)
    parser.add_argument("--workspace-id", type=int, default=None)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(settings.WORKSPACE_REPOS_ROOT),
    )
    args = parser.parse_args()

    counts = asyncio.run(
        reindex_corpus(
            scope=args.scope,
            repo_ref=args.repo_ref,
            workspace_id=args.workspace_id,
            root=args.root,
        )
    )
    print(f"{args.repo_ref}: {counts.get('ready', 0)} ready, {counts.get('stale', 0)} stale")


if __name__ == "__main__":
    main()
