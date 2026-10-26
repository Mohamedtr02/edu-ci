"""auto-évaluation guidée des démonstrations

Revision ID: 0013
Revises: 0012
Create Date: 2026-10-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "self_assessments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("uid", sa.String(length=64), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("checked", sa.JSON(), nullable=True),
        sa.Column("revealed_at", sa.DateTime(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id", "lesson_id", "uid"),
    )
    op.create_index(op.f("ix_self_assessments_lesson_id"), "self_assessments", ["lesson_id"], unique=False)
    op.create_index(op.f("ix_self_assessments_student_id"), "self_assessments", ["student_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_self_assessments_student_id"), table_name="self_assessments")
    op.drop_index(op.f("ix_self_assessments_lesson_id"), table_name="self_assessments")
    op.drop_table("self_assessments")
