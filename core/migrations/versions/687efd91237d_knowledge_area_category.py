"""knowledge area category

Revision ID: 687efd91237d
Revises: 74a0d8c13f62
Create Date: 2026-10-26 21:14:00.301394
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "687efd91237d"
down_revision: Union[str, None] = "74a0d8c13f62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_areas_new",
        sa.Column("category", sa.String(length=30), nullable=False, server_default=""),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("index_path", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "category", "slug", name="uq_knowledge_area_category_slug"
        ),
    )
    op.execute(
        """
        INSERT INTO knowledge_areas_new (
            category, slug, title, description, index_path, status, uid, id,
            created_at, updated_at, deleted_at, is_deleted
        )
        SELECT
            CASE
                WHEN index_path LIKE 'definitions/%' THEN 'definitions'
                WHEN index_path LIKE 'workflows/%' THEN 'workflows'
                WHEN index_path LIKE 'jobs/%' THEN 'jobs'
                WHEN index_path LIKE 'reports/%' THEN 'reports'
                WHEN index_path LIKE 'decisions/%' THEN 'decisions'
                WHEN index_path LIKE 'artifacts/%' THEN 'artifacts'
                ELSE ''
            END,
            slug, title, description, index_path, status, uid, id,
            created_at, updated_at, deleted_at, is_deleted
        FROM knowledge_areas
        """
    )
    op.drop_table("knowledge_areas")
    op.rename_table("knowledge_areas_new", "knowledge_areas")
    op.create_index("idx_knowledge_areas_status", "knowledge_areas", ["status"])
    op.create_index("idx_knowledge_areas_category", "knowledge_areas", ["category"])
    op.create_index("ix_knowledge_areas_id", "knowledge_areas", ["id"], unique=True)
    op.create_index("ix_knowledge_areas_uid", "knowledge_areas", ["uid"], unique=True)


def downgrade() -> None:
    op.create_table(
        "knowledge_areas_old",
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("index_path", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.execute(
        """
        INSERT INTO knowledge_areas_old (
            slug, title, description, index_path, status, uid, id,
            created_at, updated_at, deleted_at, is_deleted
        )
        SELECT
            slug, title, description, index_path, status, uid, id,
            created_at, updated_at, deleted_at, is_deleted
        FROM knowledge_areas
        """
    )
    op.drop_table("knowledge_areas")
    op.rename_table("knowledge_areas_old", "knowledge_areas")
    op.create_index("idx_knowledge_areas_status", "knowledge_areas", ["status"])
    op.create_index("ix_knowledge_areas_id", "knowledge_areas", ["id"], unique=True)
    op.create_index("ix_knowledge_areas_uid", "knowledge_areas", ["uid"], unique=True)
