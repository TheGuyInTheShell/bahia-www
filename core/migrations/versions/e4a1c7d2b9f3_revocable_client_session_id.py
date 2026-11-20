"""revocable client session id

Revision ID: e4a1c7d2b9f3
Revises: b7d4e2a91c33

Every issued web/OAuth token pair is bound to a server-side session id. Rows
created before this revision cannot be bound to a token, so they are dropped:
those clients re-authenticate once after the upgrade.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4a1c7d2b9f3"
down_revision: Union[str, None] = "b7d4e2a91c33"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM auth_client_sessions")
    with op.batch_alter_table("auth_client_sessions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("sid", sa.String(length=64), nullable=False))
        batch_op.create_unique_constraint(
            "uq_auth_client_sessions_sid", ["sid"]
        )


def downgrade() -> None:
    with op.batch_alter_table("auth_client_sessions", schema=None) as batch_op:
        batch_op.drop_constraint("uq_auth_client_sessions_sid", type_="unique")
        batch_op.drop_column("sid")
