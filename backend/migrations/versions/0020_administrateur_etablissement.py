"""administrateur d'établissement : comptes élèves créés par l'établissement, codes parents

Ajouts uniquement. Le rôle « school_admin » est une simple valeur de la colonne users.role (texte).

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("managed_by_school_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_users_managed_by_school_id", "schools", ["managed_by_school_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "parent_invites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("school_id", sa.Integer(), sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("used_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_parent_invites_school_id", "parent_invites", ["school_id"])
    op.create_index("ix_parent_invites_student_id", "parent_invites", ["student_id"])
    op.create_index("ix_parent_invites_code_hash", "parent_invites", ["code_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_parent_invites_code_hash", table_name="parent_invites")
    op.drop_index("ix_parent_invites_student_id", table_name="parent_invites")
    op.drop_index("ix_parent_invites_school_id", table_name="parent_invites")
    op.drop_table("parent_invites")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_managed_by_school_id", type_="foreignkey")
        batch.drop_column("managed_by_school_id")
