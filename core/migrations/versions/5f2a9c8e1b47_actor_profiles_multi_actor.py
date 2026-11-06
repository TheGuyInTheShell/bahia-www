"""Multi-Actor: el Actor ya no es exclusivo del User dentro del Workspace.

Revision ID: 5f2a9c8e1b47
Revises: 9f3c2b7a1d4e
Create Date: 2026-11-03 12:20:44.118204

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5f2a9c8e1b47'
down_revision: Union[str, None] = '9f3c2b7a1d4e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Un User puede tener varios Actors en el mismo Workspace: se retira la
    # restriccion unica por (workspace_id, user_id) y los perfiles existentes
    # conservan su id estable.
    with op.batch_alter_table('actor_profiles') as batch_op:
        batch_op.drop_constraint('uq_actor_profile_workspace_user', type_='unique')


def downgrade() -> None:
    with op.batch_alter_table('actor_profiles') as batch_op:
        batch_op.create_unique_constraint('uq_actor_profile_workspace_user', ['workspace_id', 'user_id'])
