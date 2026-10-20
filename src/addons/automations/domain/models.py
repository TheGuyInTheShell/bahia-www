"""Modelos de persistencia del addon automations (spec 020, T010+T015).

`BasicBaseAsync` aporta `id` (int PK), `uid` (uuid opaco), timestamps y
soft-delete. Los IDs públicos son `uid`; el spec pide UUID/ULID estables y
nunca índices visuales del editor de canvas.
"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync


class Automation(BasicBaseAsync):
    __tablename__ = "automations"

    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    # Sin FK a DB: referencia circular automations ↔ versions; el service
    # aplica la invariante (live exige published_version_id válido).
    draft_version_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    published_version_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_live_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)

    __table_args__ = (
        Index("ix_automations_owner_status", "owner_id", "status"),
    )


class AutomationVersion(BasicBaseAsync):
    __tablename__ = "automation_versions"

    automation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automations.id"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(nullable=False, default=1)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    definition_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    editor_state_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "automation_id", "revision", name="uq_automation_versions_automation_revision"
        ),
        Index("ix_automation_versions_automation_state", "automation_id", "state"),
    )


class AutomationExecution(BasicBaseAsync):
    __tablename__ = "automation_executions"

    automation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automations.id"), nullable=False, index=True
    )
    automation_version_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automation_versions.id"), nullable=False, index=True
    )
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    trigger_id: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False)
    event_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued")
    error_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lock_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    __table_args__ = (
        Index("ix_automation_executions_automation_created", "automation_id", "created_at"),
        Index("ix_automation_executions_dedupe", "dedupe_key"),
    )


class NodeExecution(BasicBaseAsync):
    __tablename__ = "automation_node_executions"

    execution_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automation_executions.id"), nullable=False, index=True
    )
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    node_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    attempt: Mapped[int] = mapped_column(nullable=False, default=0)
    input_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Which ports this node actually selected. The envelope does not say: the
    # payload is the user's data, and a `decision` that picked one of three
    # rules leaves the same records as the two it did not. Without this the
    # editor had to guess the winner out of `output_json` and was wrong exactly
    # when it mattered, on a node that returned an error and no records.
    selected_ports: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    error_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_node_executions_execution_node", "execution_id", "node_id"),
    )


class AutomationEventClaim(BasicBaseAsync):
    __tablename__ = "automation_event_claims"

    automation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automations.id"), nullable=False, index=True
    )
    automation_version_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automation_versions.id"), nullable=False
    )
    trigger_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_key: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="claimed")
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    execution_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("automation_executions.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "automation_id",
            "automation_version_id",
            "trigger_id",
            "event_key",
            name="uq_automation_event_claims_key",
        ),
    )


class AutomationMember(BasicBaseAsync):
    __tablename__ = "automation_members"

    automation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("automations.id"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=False, index=True
    )
    access_level: Mapped[str] = mapped_column(String(20), nullable=False)
    invited_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "automation_id", "user_id", name="uq_automation_members_automation_user"
        ),
        Index("ix_automation_members_user_level", "user_id", "access_level"),
    )


class AutomationTemplate(BasicBaseAsync):
    __tablename__ = "automation_templates"

    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    node_type: Mapped[str] = mapped_column(String(30), nullable=False)
    configuration_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    schema_version: Mapped[int] = mapped_column(nullable=False, default=1)

    __table_args__ = (
        UniqueConstraint(
            "owner_id", "name", name="uq_automation_templates_owner_name"
        ),
    )
