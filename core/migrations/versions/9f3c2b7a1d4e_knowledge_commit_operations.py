"""knowledge commit operations

Revision ID: 9f3c2b7a1d4e
Revises: c3f1a9d4e572
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "9f3c2b7a1d4e"
down_revision: Union[str, None] = "c3f1a9d4e572"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_commit_operations",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("operation_id", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("needs", sa.String(length=8), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("prepared_content", sa.Text(), nullable=False),
        sa.Column("document_type", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("area", sa.String(length=80), nullable=False),
        sa.Column("type_confidence", sa.Float(), nullable=False),
        sa.Column("area_confidence", sa.Float(), nullable=False),
        sa.Column("normalized", sa.Boolean(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("failure_code", sa.String(length=64), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "operation_id",
            name="uq_knowledge_commit_user_operation",
        ),
    )
    op.create_index(
        "ix_knowledge_commit_operations_id",
        "knowledge_commit_operations",
        ["id"],
        unique=True,
    )
    op.create_index(
        "ix_knowledge_commit_operations_uid",
        "knowledge_commit_operations",
        ["uid"],
        unique=True,
    )
    op.create_index(
        "ix_knowledge_commit_operations_user_id",
        "knowledge_commit_operations",
        ["user_id"],
    )
    op.create_index(
        "ix_knowledge_commit_operations_status",
        "knowledge_commit_operations",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_knowledge_commit_operations_status",
        table_name="knowledge_commit_operations",
    )
    op.drop_index(
        "ix_knowledge_commit_operations_user_id",
        table_name="knowledge_commit_operations",
    )
    op.drop_index(
        "ix_knowledge_commit_operations_uid",
        table_name="knowledge_commit_operations",
    )
    op.drop_index(
        "ix_knowledge_commit_operations_id",
        table_name="knowledge_commit_operations",
    )
    op.drop_table("knowledge_commit_operations")
