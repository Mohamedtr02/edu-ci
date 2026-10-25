"""export PDF des évaluations : une compilation peut appartenir à une évaluation

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-27
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("latex_builds") as b:
        b.alter_column("lesson_id", existing_type=sa.Integer(), nullable=True)
        b.add_column(sa.Column("exam_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_latex_builds_exam_id", "mock_exams", ["exam_id"], ["id"], ondelete="CASCADE")
        b.create_index("ix_latex_builds_exam_id", ["exam_id"])


def downgrade() -> None:
    op.execute("DELETE FROM latex_builds WHERE lesson_id IS NULL")  # PDF d'évaluations : régénérables
    with op.batch_alter_table("latex_builds") as b:
        b.drop_index("ix_latex_builds_exam_id")
        b.drop_constraint("fk_latex_builds_exam_id", type_="foreignkey")
        b.drop_column("exam_id")
        b.alter_column("lesson_id", existing_type=sa.Integer(), nullable=False)
