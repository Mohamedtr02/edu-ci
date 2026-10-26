"""exercices et sous-questions : identifiants stables des questions

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("exercises") as b:
        b.alter_column("latex_key", existing_type=sa.String(length=20), type_=sa.String(length=64), existing_nullable=True)
        b.add_column(sa.Column("group_uid", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("exercises") as b:
        b.drop_column("group_uid")
        b.alter_column("latex_key", existing_type=sa.String(length=64), type_=sa.String(length=20), existing_nullable=True)
