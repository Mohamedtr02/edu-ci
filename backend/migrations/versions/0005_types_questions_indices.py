"""types de questions, réponses et notation partielle, indices validés et suivi de leur utilisation

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-25
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("exercises") as b:
        b.add_column(sa.Column("kind", sa.String(length=12), nullable=False, server_default="qcm"))
        b.add_column(sa.Column("answer", sa.JSON(), nullable=True))
        b.add_column(sa.Column("hints_status", sa.String(length=10), nullable=False, server_default="none"))
        b.add_column(sa.Column("hint_drafts", sa.JSON(), nullable=True))
        b.add_column(sa.Column("hints_model", sa.String(length=120), nullable=True))
        b.alter_column("correct_index", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("attempts") as b:
        b.add_column(sa.Column("response", sa.JSON(), nullable=True))
        b.add_column(sa.Column("score", sa.Float(), nullable=True))
        b.alter_column("chosen_index", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("mock_exam_attempts") as b:
        b.alter_column("score", existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=True)
    op.create_table(
        "hint_uses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id", "exercise_id", "level"),
    )
    op.create_index(op.f("ix_hint_uses_exercise_id"), "hint_uses", ["exercise_id"], unique=False)
    op.create_index(op.f("ix_hint_uses_student_id"), "hint_uses", ["student_id"], unique=False)

    # Reprise : les indices déjà écrits (contenu existant, leçons LaTeX) sont considérés comme validés ;
    # les anciennes tentatives reçoivent leur score (1 ou 0).
    conn = op.get_bind()
    for ex_id, hints in conn.execute(sa.text("SELECT id, hints FROM exercises")).all():
        value = json.loads(hints) if isinstance(hints, str) else hints
        if value:
            conn.execute(sa.text("UPDATE exercises SET hints_status = 'validated' WHERE id = :i"), {"i": ex_id})
    conn.execute(sa.text("UPDATE attempts SET score = CASE WHEN is_correct THEN 1.0 ELSE 0.0 END"))


def downgrade() -> None:
    op.drop_index(op.f("ix_hint_uses_student_id"), table_name="hint_uses")
    op.drop_index(op.f("ix_hint_uses_exercise_id"), table_name="hint_uses")
    op.drop_table("hint_uses")
    with op.batch_alter_table("mock_exam_attempts") as b:
        b.alter_column("score", existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=True)
    with op.batch_alter_table("attempts") as b:
        b.drop_column("score")
        b.drop_column("response")
    with op.batch_alter_table("exercises") as b:
        for col in ("hints_model", "hint_drafts", "hints_status", "answer", "kind"):
            b.drop_column(col)
