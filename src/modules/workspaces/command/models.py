"""Modelo: CommandLog.

Registro de los comandos que entran al sistema. Guarda la acción, su
origen, el usuario, el workspace, la sesión, el estado y los motivos del
resultado.

No guarda el cuerpo del mensaje ni el razonamiento del modelo: el log
describe **qué** se pidió y **cómo** terminó, no el contenido de la
conversación.
"""

from sqlalchemy import Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import COMMAND_PENDING, SOURCE_PENDING


class CommandLog(WorkspacesBasicBaseAsync):
    """Entrada del log de comandos."""

    __tablename__ = "command_log"

    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    session_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    command: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    argument: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default=SOURCE_PENDING, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=COMMAND_PENDING, index=True
    )
    confidence: Mapped[float | None] = mapped_column(nullable=True)
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    __table_args__ = (
        Index("idx_command_log_workspace_created", "workspace_id", "created_at"),
        Index("idx_command_log_user_created", "user_id", "created_at"),
    )
