"""Manifiestos Markdown para recursos no Markdown.

El repositorio canónico guarda solo Markdown. Una imagen o un documento se
representa con un manifiesto ``.md`` que declara título, metadata OKF y el
URI estable del recurso original. El binario no entra en el repositorio y
el manifiesto no infiere contenido del recurso.
"""

from pathlib import Path

from src.modules.documents.git.services import GitService
from src.modules.documents.proposal.validation import ValidationService
from src.modules.documents.search.services import DocumentService, read_frontmatter

MANIFEST = """---
type: artifact
title: Diagrama de despliegue
description: Referencia al diagrama original de despliegue.
resource: "https://assets.example.test/diagrams/deploy.png"
---

# Diagrama de despliegue

El recurso original está enlazado en el frontmatter.
"""


def test_asset_manifest_is_valid_okf_and_preserves_its_resource(tmp_path: Path):
    git = GitService(tmp_path / "corpus", repo_id="knowledge")
    git.ensure_repository()
    git.write_atomic("artifacts/sistemas/deploy.md", MANIFEST)

    reasons = ValidationService(git).validate_okf(MANIFEST)
    fields = read_frontmatter(MANIFEST)
    summary = DocumentService(git).read_document("artifacts/sistemas/deploy.md")

    assert reasons == []
    assert fields["type"] == "artifact"
    assert fields["resource"] == "https://assets.example.test/diagrams/deploy.png"
    assert summary.title == "Diagrama de despliegue"
    assert summary.path == "artifacts/sistemas/deploy.md"


def test_asset_manifest_is_listed_as_markdown_and_no_binary_is_stored(tmp_path: Path):
    git = GitService(tmp_path / "corpus", repo_id="knowledge")
    git.ensure_repository()
    git.write_atomic("artifacts/sistemas/deploy.md", MANIFEST)

    listed = git.list_documents()

    assert listed == ["artifacts/sistemas/deploy.md"]
    assert not (git.root / "artifacts/sistemas/deploy.png").exists()
    assert [path.name for path in (git.root / "artifacts").rglob("*") if path.is_file()] == [
        "deploy.md"
    ]
