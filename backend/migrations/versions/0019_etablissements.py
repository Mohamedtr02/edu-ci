"""établissements : demande et validation, membres (enseignants, administrateurs), rattachement des classes, corbeille

Ajouts uniquement : les classes existantes restent indépendantes (sans établissement).

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "schools",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("region", sa.String(80), nullable=False),
        sa.Column("contact_phone", sa.String(40), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("teacher_code", sa.String(12), nullable=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_schools_status", "schools", ["status"])
    op.create_index("ix_schools_teacher_code", "schools", ["teacher_code"], unique=True)

    op.create_table(
        "school_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("school_id", sa.Integer(), sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("school_id", "user_id"),
    )
    op.create_index("ix_school_members_school_id", "school_members", ["school_id"])
    op.create_index("ix_school_members_user_id", "school_members", ["user_id"])

    with op.batch_alter_table("teacher_classes") as batch:
        batch.add_column(sa.Column("school_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("school_status", sa.String(10), nullable=True))
        batch.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key("fk_teacher_classes_school_id", "schools", ["school_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_teacher_classes_school_id", "teacher_classes", ["school_id"])


def downgrade() -> None:
    op.drop_index("ix_teacher_classes_school_id", table_name="teacher_classes")
    with op.batch_alter_table("teacher_classes") as batch:
        batch.drop_constraint("fk_teacher_classes_school_id", type_="foreignkey")
        for col in ("deleted_at", "school_status", "school_id"):
            batch.drop_column(col)
    op.drop_index("ix_school_members_user_id", table_name="school_members")
    op.drop_index("ix_school_members_school_id", table_name="school_members")
    op.drop_table("school_members")
    op.drop_index("ix_schools_teacher_code", table_name="schools")
    op.drop_index("ix_schools_status", table_name="schools")
    op.drop_table("schools")
