"""Cola de escritor único por repositorio del corpus.

Cada repositorio admite un solo escritor activo. Las escrituras se atienden
por turno FIFO y una edición del backend congela las admisiones posteriores:
espera a que drenen las escrituras ya admitidas, ejecuta su mutación y
reabre la cola. El mismo hilo puede anidar admisiones sin bloquearse, porque
el commit interno vuelve a pedir la cola que ya posee.
"""

import threading
from contextlib import contextmanager
from typing import Iterator


class RepositoryWriteQueue:
    """Turnos de escritura exclusiva sobre un mismo repositorio."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._next_ticket = 0
        self._serving = 0
        self._owner: int | None = None
        self._depth = 0

    @contextmanager
    def write(self) -> Iterator[None]:
        """Admisión normal: espera su turno y escribe en exclusiva."""
        with self._admit():
            yield

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Admisión de edición: congela las posteriores hasta terminar.

        Comparte la misma línea FIFO que las escrituras, de modo que primero
        drenan las ya admitidas y ninguna nueva empieza hasta que la edición
        libera el turno.
        """
        with self._admit():
            yield

    @contextmanager
    def _admit(self) -> Iterator[None]:
        with self._condition:
            ident = threading.get_ident()
            if self._owner == ident:
                self._depth += 1
            else:
                ticket = self._next_ticket
                self._next_ticket += 1
                while self._serving != ticket or self._owner is not None:
                    self._condition.wait()
                self._owner = ident
                self._depth = 1
        try:
            yield
        finally:
            with self._condition:
                self._depth -= 1
                if self._depth == 0:
                    self._owner = None
                    self._serving += 1
                    self._condition.notify_all()
