"""commit index records

Revision ID: c3f1a9d4e572
Revises: 687efd91237d
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3f1a9d4e572"
down_revision: Union[str, None] = "687efd91237d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "commit_index_records",
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("repo_ref", sa.String(length=255), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=True),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("areas", sa.JSON(), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("paths", sa.JSON(), nullable=False),
        sa.Column("author_user_id", sa.Integer(), nullable=False),
        sa.Column("actor_profile_id", sa.Integer(), nullable=True),
        sa.Column("index_status", sa.String(length=20), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "repo_ref",
            "commit_sha",
            "kind",
            name="uq_commit_index_repo_sha_kind",
        ),
    )
    op.create_index(
        "ix_commit_index_records_id",
        "commit_index_records",
        ["id"],
        unique=True,
    )
    op.create_index(
        "ix_commit_index_records_uid",
        "commit_index_records",
        ["uid"],
        unique=True,
    )
    op.create_index(
        "ix_commit_index_records_commit_sha",
        "commit_index_records",
        ["commit_sha"],
    )
    op.create_index(
        "ix_commit_index_records_scope",
        "commit_index_records",
        ["scope"],
    )
    op.create_index(
        "ix_commit_index_records_repo_ref",
        "commit_index_records",
        ["repo_ref"],
    )
    op.create_index(
        "ix_commit_index_records_workspace_id",
        "commit_index_records",
        ["workspace_id"],
    )
    op.create_index(
        "ix_commit_index_records_content_hash",
        "commit_index_records",
        ["content_hash"],
    )

    op.create_table(
        "commit_index_embeddings",
        sa.Column("record_id", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("chunk_id", sa.String(length=64), nullable=False),
        sa.Column("chunk_text_hash", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("uid", sa.String(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "record_id",
            "chunk_id",
            "model_id",
            "model_version",
            name="uq_commit_index_embedding_chunk_model",
        ),
    )
    op.create_index(
        "ix_commit_index_embeddings_id",
        "commit_index_embeddings",
        ["id"],
        unique=True,
    )
    op.create_index(
        "ix_commit_index_embeddings_uid",
        "commit_index_embeddings",
        ["uid"],
        unique=True,
    )
    op.create_index(
        "ix_commit_index_embeddings_record_id",
        "commit_index_embeddings",
        ["record_id"],
    )
    op.create_index(
        "ix_commit_index_embeddings_content_hash",
        "commit_index_embeddings",
        ["content_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_commit_index_embeddings_content_hash",
        table_name="commit_index_embeddings",
    )
    op.drop_index(
        "ix_commit_index_embeddings_record_id",
        table_name="commit_index_embeddings",
    )
    op.drop_index(
        "ix_commit_index_embeddings_uid",
        table_name="commit_index_embeddings",
    )
    op.drop_index(
        "ix_commit_index_embeddings_id",
        table_name="commit_index_embeddings",
    )
    op.drop_table("commit_index_embeddings")

    op.drop_index(
        "ix_commit_index_records_content_hash",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_workspace_id",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_repo_ref",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_scope",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_commit_sha",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_uid",
        table_name="commit_index_records",
    )
    op.drop_index(
        "ix_commit_index_records_id",
        table_name="commit_index_records",
    )
    op.drop_table("commit_index_records")
