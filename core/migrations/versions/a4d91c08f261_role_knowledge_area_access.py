"""role knowledge area access

Revision ID: a4d91c08f261
Revises: e4a1c7d2b9f3
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4d91c08f261"
down_revision: Union[str, None] = "e4a1c7d2b9f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "role_knowledge_areas",
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["area_id"], ["knowledge_areas.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("role_id", "area_id"),
    )


def downgrade() -> None:
    op.drop_table("role_knowledge_areas")
