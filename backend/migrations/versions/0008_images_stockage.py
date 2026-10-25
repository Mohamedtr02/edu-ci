"""images : dimensions, description, stockage S3 facultatif ; illustrations des réponses du tuteur

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-26
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("lesson_assets") as b:
        b.add_column(sa.Column("width", sa.Integer(), nullable=True))
        b.add_column(sa.Column("height", sa.Integer(), nullable=True))
        b.add_column(sa.Column("description", sa.Text(), nullable=False, server_default=""))
        b.add_column(sa.Column("storage_key", sa.String(length=300), nullable=True))
        b.alter_column("data", existing_type=sa.LargeBinary(), nullable=True)
    with op.batch_alter_table("documents") as b:
        b.add_column(sa.Column("storage_key", sa.String(length=300), nullable=True))
    with op.batch_alter_table("ai_messages") as b:
        b.add_column(sa.Column("illustrations", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ai_messages") as b:
        b.drop_column("illustrations")
    with op.batch_alter_table("documents") as b:
        b.drop_column("storage_key")
    with op.batch_alter_table("lesson_assets") as b:
        for col in ("storage_key", "description", "height", "width"):
            b.drop_column(col)
