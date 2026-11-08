"""Snapshot multi-documento de la operación de commit.

Revision ID: b7d4e2a91c33
Revises: 5f2a9c8e1b47
Create Date: 2026-11-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d4e2a91c33'
down_revision: Union[str, None] = '5f2a9c8e1b47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # El snapshot multi-documento vive en la misma fila única por
    # (user_id, operation_id). Las columnas planas anteriores se conservan
    # para el flujo de un solo documento.
    with op.batch_alter_table('knowledge_commit_operations') as batch_op:
        batch_op.add_column(
            sa.Column(
                'snapshot',
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table('knowledge_commit_operations') as batch_op:
        batch_op.drop_column('snapshot')
