"""Cola de escritor único por repositorio.

Cada repositorio del corpus tiene como máximo un escritor activo. Las
escrituras admitidas se ejecutan en orden FIFO y una edición del backend
congela nuevas admisiones, espera a que drene la escritura activa, ejecuta su
mutación y reabre la cola.
"""

import threading
from contextlib import contextmanager

import pytest

from src.modules.documents.edit.services import EditService
from src.modules.documents.git.queue import RepositoryWriteQueue
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.proposal.schemas import EditProposal


def test_admitted_writers_run_in_fifo_order():
    queue = RepositoryWriteQueue()
    order: list[str] = []
    first_started = threading.Event()
    release_first = threading.Event()

    def first() -> None:
        with queue.write():
            order.append("first-start")
            first_started.set()
            release_first.wait(3)
            order.append("first-end")

    def second() -> None:
        first_started.wait(3)
        order.append("second-wait")
        with queue.write():
            order.append("second")

    def third() -> None:
        first_started.wait(3)
        # Asegura que el segundo ya pidió su turno antes que el tercero.
        while "second-wait" not in order:
            pass
        order.append("third-wait")
        with queue.write():
            order.append("third")

    threads = [
        threading.Thread(target=first),
        threading.Thread(target=second),
        threading.Thread(target=third),
    ]
    for thread in threads:
        thread.start()
    release_first.set()
    for thread in threads:
        thread.join(3)

    assert order == [
        "first-start",
        "second-wait",
        "third-wait",
        "first-end",
        "second",
        "third",
    ]


def test_exclusive_freezes_new_admissions_and_drains_the_active_writer():
    queue = RepositoryWriteQueue()
    order: list[str] = []
    active_started = threading.Event()
    release_active = threading.Event()
    exclusive_started = threading.Event()
    release_exclusive = threading.Event()

    def active() -> None:
        with queue.write():
            order.append("active")
            active_started.set()
            release_active.wait(3)

    def exclusive() -> None:
        active_started.wait(3)
        with queue.exclusive():
            order.append("exclusive")
            exclusive_started.set()
            release_exclusive.wait(3)

    def newcomer() -> None:
        exclusive_started.wait(3)
        with queue.write():
            order.append("newcomer")

    threads = [
        threading.Thread(target=active),
        threading.Thread(target=exclusive),
        threading.Thread(target=newcomer),
    ]
    for thread in threads:
        thread.start()
    release_active.set()
    exclusive_started.wait(3)
    release_exclusive.set()
    for thread in threads:
        thread.join(3)

    assert order == ["active", "exclusive", "newcomer"]


def test_a_writer_cannot_start_while_the_exclusive_editor_is_running():
    queue = RepositoryWriteQueue()
    editor_entered = threading.Event()
    release_editor = threading.Event()
    writer_entered = threading.Event()

    def editor() -> None:
        with queue.exclusive():
            editor_entered.set()
            release_editor.wait(3)

    def writer() -> None:
        editor_entered.wait(3)
        with queue.write():
            writer_entered.set()

    editor_thread = threading.Thread(target=editor)
    writer_thread = threading.Thread(target=writer)
    editor_thread.start()
    writer_thread.start()
    assert editor_entered.wait(3)
    assert not writer_entered.wait(0.2)
    release_editor.set()
    assert writer_entered.wait(3)
    editor_thread.join(3)
    writer_thread.join(3)


def test_exclusive_is_reentrant_for_the_same_thread():
    queue = RepositoryWriteQueue()
    order: list[str] = []

    with queue.exclusive():
        order.append("outer")
        with queue.exclusive():
            order.append("inner")
        with queue.write():
            order.append("nested-write")
    with queue.write():
        order.append("after")

    assert order == ["outer", "inner", "nested-write", "after"]


class RecordingQueue(RepositoryWriteQueue):
    def __init__(self) -> None:
        super().__init__()
        self.exclusive_calls = 0

    @contextmanager
    def exclusive(self):
        self.exclusive_calls += 1
        with super().exclusive():
            yield


@pytest.fixture
def git(tmp_path):
    service = GitService(tmp_path / "knowledge", repo_id="knowledge")
    service.ensure_repository()
    service.write_atomic(
        "definitions/shared/index.md",
        "---\ntype: definition\ntitle: Shared\ndescription: Shared scope\n---\n",
    )
    service.commit(
        ["definitions/shared/index.md"],
        "Seed",
        CommitContext(user_id=1, user_label="Test"),
    )
    return service


def test_edit_service_applies_inside_the_repository_exclusive_queue(git):
    queue = RecordingQueue()
    git._writer = queue
    base = "---\ntype: definition\ntitle: Doc\ndescription: Scope\n---\n\nOld.\n"
    proposed = "---\ntype: definition\ntitle: Doc\ndescription: Scope\n---\n\nNew.\n"
    git.write_atomic("definitions/shared/doc.md", base)
    git.commit(
        ["definitions/shared/doc.md"],
        "Seed doc",
        CommitContext(user_id=1, user_label="Test"),
    )
    proposal = EditProposal(
        path="definitions/shared/doc.md",
        base_content=base,
        proposed_content=proposed,
        diff="",
        base_commit=git.head_commit_for("definitions/shared/doc.md"),
    )

    EditService(git).apply(proposal, CommitContext(user_id=1, user_label="Test"))

    assert queue.exclusive_calls == 1
    assert git.read("definitions/shared/doc.md") == proposed
