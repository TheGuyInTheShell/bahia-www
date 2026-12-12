"""confidential OAuth clients managed from Options

Revision ID: c8f2a6d4e901
Revises: a4d91c08f261
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8f2a6d4e901"
down_revision: Union[str, None] = "a4d91c08f261"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "auth_confidential_oauth_clients",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("client_id", sa.String(length=100), nullable=False),
        sa.Column("encrypted_secret", sa.Text(), nullable=False),
        sa.Column("redirect_uris", sa.JSON(), nullable=False),
        sa.Column("token_endpoint_auth_method", sa.String(length=32), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "client_id", name="uq_auth_confidential_oauth_clients_client_id"
        ),
    )
    with op.batch_alter_table("auth_confidential_oauth_clients", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_auth_confidential_oauth_clients_id"), ["id"], unique=True
        )
        batch_op.create_index(
            batch_op.f("ix_auth_confidential_oauth_clients_uid"), ["uid"], unique=True
        )
        batch_op.create_index(
            "ix_auth_confidential_oauth_clients_provider", ["provider"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("auth_confidential_oauth_clients", schema=None) as batch_op:
        batch_op.drop_index("ix_auth_confidential_oauth_clients_provider")
        batch_op.drop_index(batch_op.f("ix_auth_confidential_oauth_clients_uid"))
        batch_op.drop_index(batch_op.f("ix_auth_confidential_oauth_clients_id"))
    op.drop_table("auth_confidential_oauth_clients")
