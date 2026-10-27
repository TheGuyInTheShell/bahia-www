"""global declarative platform manifests

Revision ID: 74a0d8c13f62
Revises: 5614ec58c071
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "74a0d8c13f62"
down_revision: Union[str, None] = "5614ec58c071"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "platform_manifests",
        sa.Column("manifest_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=50), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("manifest_id", "version", name="uq_platform_manifest_version"),
    )
    op.create_index("ix_platform_manifests_id", "platform_manifests", ["id"], unique=True)
    op.create_index("ix_platform_manifests_uid", "platform_manifests", ["uid"], unique=True)
    op.create_index("ix_platform_manifests_manifest_id", "platform_manifests", ["manifest_id"])


def downgrade() -> None:
    op.drop_index("ix_platform_manifests_manifest_id", table_name="platform_manifests")
    op.drop_index("ix_platform_manifests_uid", table_name="platform_manifests")
    op.drop_index("ix_platform_manifests_id", table_name="platform_manifests")
    op.drop_table("platform_manifests")
