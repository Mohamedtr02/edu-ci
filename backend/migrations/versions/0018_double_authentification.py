"""double authentification (TOTP) : secret chiffré, activation, anti-rejeu, codes de secours

Ajouts uniquement.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("totp_secret", sa.String(255), nullable=True))
        batch.add_column(sa.Column("totp_enabled_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("totp_last_step", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("totp_recovery", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        for col in ("totp_recovery", "totp_last_step", "totp_enabled_at", "totp_secret"):
            batch.drop_column(col)
