"""Repositorios Git del corpus canónico.

Un repositorio por workspace y otro para Knowledge. Las invariantes que
se comprueban aquí son las del spec: un commit por operación, escritura
atómica, fusión de tres vías y HEAD verificado.
"""

import subprocess
from pathlib import Path

import pytest

from src.modules.documents.errors import (
    DocumentNotFoundError,
    MergeConflictError,
    PathNotAllowedError,
    RevisionConflictError,
)
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService, _merge3


@pytest.fixture
def git(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "workspace", repo_id="workspace-1")
    service.ensure_repository()
    return service


def context(operation_id: str = "op-1") -> CommitContext:
    return CommitContext(
        user_id=1,
        user_label="Ana",
        actor_profile_id=10,
        actor_title="Analista",
        session_id=100,
        operation_id=operation_id,
    )


def commits(git: GitService) -> int:
    result = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=str(git.root),
        capture_output=True,
        text=True,
    )
    return int(result.stdout.strip() or 0)


class TestRepository:
    def test_the_repository_is_created(self, tmp_path: Path):
        service = GitService(tmp_path / "nuevo")
        assert service.is_repository() is False

        service.ensure_repository()

        assert service.is_repository() is True
        assert (service.root / ".git").exists()

    def test_only_markdown_is_listed(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.write_atomic("reports/data.csv", "a,b\n")

        assert git.list_documents() == ["reports/daily.md"]

    def test_a_path_outside_the_repository_is_rejected(self, git: GitService):
        with pytest.raises(PathNotAllowedError):
            git.resolve_path("../fuera.md")
        with pytest.raises(PathNotAllowedError):
            git.resolve_path("/etc/passwd")

    def test_a_missing_document_raises(self, git: GitService):
        with pytest.raises(DocumentNotFoundError):
            git.read("reports/no-existe.md")


class TestCommit:
    def test_one_mutation_produces_exactly_one_commit(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")
        before = commits(git)

        git.commit(["reports/daily.md"], "Añade el informe", context())

        assert commits(git) == before + 1

    def test_the_commit_carries_the_provenance(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")
        result = git.commit(["reports/daily.md"], "Añade el informe", context())

        message = git._run("log", "-1", "--format=%B").stdout
        assert "Bah-ia-User: Ana" in message
        assert "Bah-ia-Actor: Analista" in message
        assert "Bah-ia-Session: 100" in message
        assert "Bah-ia-Operation: op-1" in message
        assert result.commit

    def test_a_stale_revision_is_rejected(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.commit(["reports/daily.md"], "Informe", context())
        head = git.head_commit()

        git.write_atomic("reports/daily.md", "# Informe\ncontenido\n")
        git.commit(["reports/daily.md"], "Otro cambio", context())

        with pytest.raises(RevisionConflictError):
            git.commit(
                ["reports/daily.md"], "Cambio obsoleto", context(), expected_head=head
            )

    def test_a_nothing_to_commit_is_refused(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")
        git.commit(["reports/daily.md"], "Informe", context())

        with pytest.raises(RuntimeError):
            git.commit(["reports/daily.md"], "Nada que cambiar", context())


class TestCommitBundle:
    def test_commit_bundle_exposes_memo_diff_paths_and_trailers(self, git: GitService):
        git.write_atomic("decisions/local.md", "---\ntype: decision\n---\n\nCuerpo\n")
        result = git.commit(
            ["decisions/local.md"],
            "Decisión local",
            CommitContext(user_id=1, user_label="Ana", operation_id="op-1"),
        )

        bundle = git.commit_bundle(result.commit)

        assert bundle.memo == "Decisión local"
        assert "Bah-ia-Operation" not in bundle.memo
        assert bundle.paths == ("decisions/local.md",)
        assert bundle.trailers["Bah-ia-Operation"] == "op-1"
        assert "diff --git" in bundle.diff

    def test_commit_bundle_returns_root_commit_diff(self, git: GitService):
        git.write_atomic("reports/first.md", "# Primero\n")
        result = git.commit(["reports/first.md"], "Primer informe", context())

        bundle = git.commit_bundle(result.commit)

        assert bundle.memo == "Primer informe"
        assert bundle.paths == ("reports/first.md",)
        assert "reports/first.md" in bundle.diff
        assert "+# Primero" in bundle.diff

    def test_merge_commit_bundle_uses_first_parent_diff(self, git: GitService):
        git.write_atomic("reports/base.md", "uno\ndos\ntres\n")
        git.commit(["reports/base.md"], "Base", context())
        git._run("checkout", "-b", "feature")
        git.write_atomic("reports/feature.md", "# Aportado\n")
        git.commit(["reports/feature.md"], "Aporta feature", context())
        git._run("checkout", "main")
        git.write_atomic("reports/main.md", "# Principal\n")
        git.commit(["reports/main.md"], "Trabajo en main", context())
        git._run("merge", "--no-ff", "-m", "Merge feature", "feature")

        merge_sha = git.head_commit()
        bundle = git.commit_bundle(merge_sha)

        assert bundle.memo == "Merge feature"
        assert "reports/feature.md" in bundle.paths
        assert "reports/main.md" not in bundle.paths
        assert "diff --git" in bundle.diff
        assert "# Aportado" in bundle.diff


class TestAtomicWrite:
    def test_the_content_is_complete_after_the_write(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\ncontenido\n")

        assert git.read("reports/daily.md") == "# Informe\ncontenido\n"

    def test_no_temporary_file_survives_the_write(self, git: GitService):
        git.write_atomic("reports/daily.md", "# Informe\n")

        leftovers = [
            path.name
            for path in (git.root / "reports").iterdir()
            if path.name.startswith(".")
        ]
        assert leftovers == []


class TestThreeWayMerge:
    def test_non_overlapping_changes_are_merged(self):
        base = "uno\ndos\ntres\ncuatro\n"
        current = "uno\ndos\ntres\ncuatro\ncinco\n"
        proposed = "UNO\ndos\ntres\ncuatro\n"

        merged, conflict = _merge3(base, current, proposed)

        assert conflict is False
        assert "UNO" in merged
        assert "cinco" in merged

    def test_overlapping_changes_conflict(self):
        base = "uno\ndos\ntres\n"
        current = "uno\nDOS\ntres\n"
        proposed = "uno\nOTRO\ntres\n"

        merged, conflict = _merge3(base, current, proposed)

        assert conflict is True
        assert merged == current

    def test_changes_on_different_lines_do_not_conflict(self):
        base = "uno\ndos\ntres\n"
        current = "uno\nDOS\ntres\n"
        proposed = "UNO\ndos\ntres\n"

        merged, conflict = _merge3(base, current, proposed)

        assert conflict is False
        assert "UNO" in merged
        assert "DOS" in merged

    def test_the_same_change_on_both_sides_is_not_a_conflict(self):
        base = "uno\ndos\ntres\n"
        current = "uno\nDOS\ntres\n"
        proposed = "uno\nDOS\ntres\n"

        merged, conflict = _merge3(base, current, proposed)

        assert conflict is False
        assert "DOS" in merged

    def test_two_insertions_at_the_same_point_conflict(self):
        base = "uno\ntres\n"
        current = "uno\ndos\ntres\n"
        proposed = "uno\nOTRO\ntres\n"

        _merged, conflict = _merge3(base, current, proposed)

        assert conflict is True

    def test_the_service_reports_the_conflict(self, git: GitService):
        git.write_atomic("reports/daily.md", "uno\ndos\ntres\n")
        git.commit(["reports/daily.md"], "Informe", context())

        result = git.merge_three_way(
            "reports/daily.md",
            base="uno\ndos\ntres\n",
            current="uno\nDOS\ntres\n",
            proposed="uno\nOTRO\ntres\n",
        )

        assert result.conflict is True
        assert result.merged == "uno\nDOS\ntres\n"
        assert result.conflict_diff

    def test_the_service_merges_when_there_is_no_overlap(self, git: GitService):
        git.write_atomic("reports/daily.md", "uno\ndos\ntres\n")
        git.commit(["reports/daily.md"], "Informe", context())

        result = git.merge_three_way(
            "reports/daily.md",
            base="uno\ndos\ntres\n",
            current="uno\ndos\ntres\ncuatro\n",
            proposed="UNO\ndos\ntres\n",
        )

        assert result.conflict is False
        assert "UNO" in result.merged
        assert "cuatro" in result.merged


class TestDiff:
    def test_the_diff_shows_the_change(self, git: GitService):
        before = "# Informe\n"
        after = "# Informe\ncontenido\n"

        diff = git.diff_text("reports/daily.md", before, after)

        assert "+contenido" in diff
        assert "reports/daily.md" in diff
