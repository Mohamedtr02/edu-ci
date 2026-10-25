"""évaluations : types, fenêtre d'ouverture, tentatives, barème, visibilité des notes et corrections, questions figées

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-25
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("mock_exams") as b:
        b.add_column(sa.Column("kind", sa.String(length=20), nullable=False, server_default="examen_blanc"))
        b.add_column(sa.Column("opens_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("closes_at", sa.DateTime(), nullable=True))
        # examens existants : tentatives illimitées, comme avant
        b.add_column(sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("results_visibility", sa.String(length=12), nullable=False, server_default="immediate"))
        b.add_column(sa.Column("corrections_visibility", sa.String(length=12), nullable=False, server_default="immediate"))
        b.add_column(sa.Column("results_released", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("hints_allowed", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("course_ids", sa.JSON(), nullable=True))
    with op.batch_alter_table("mock_exam_questions") as b:
        b.alter_column("points", existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=False)
        b.add_column(sa.Column("snapshot", sa.JSON(), nullable=True))
    with op.batch_alter_table("mock_exam_attempts") as b:
        b.alter_column("max_score", existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=True)
        b.add_column(sa.Column("duration_seconds", sa.Integer(), nullable=True))

    # Fige les questions des évaluations existantes dans leur état actuel.
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT q.id, e.kind, e.question, e.choices, e.correct_index, e.answer, e.explanation, e.lesson_id, l.title "
        "FROM mock_exam_questions q JOIN exercises e ON e.id = q.exercise_id JOIN lessons l ON l.id = e.lesson_id"
    )).all()
    load = lambda v: json.loads(v) if isinstance(v, str) else v
    for qid, kind, question, choices, correct_index, answer, explanation, lesson_id, lesson_title in rows:
        snap = {"kind": kind, "question": question, "choices": load(choices) or [], "correct_index": correct_index,
                "answer": load(answer), "explanation": explanation or "", "lesson_id": lesson_id, "lesson_title": lesson_title}
        conn.execute(sa.text("UPDATE mock_exam_questions SET snapshot = :s WHERE id = :i"), {"s": json.dumps(snap), "i": qid})


def downgrade() -> None:
    with op.batch_alter_table("mock_exam_attempts") as b:
        b.drop_column("duration_seconds")
        b.alter_column("max_score", existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=True)
    with op.batch_alter_table("mock_exam_questions") as b:
        b.drop_column("snapshot")
        b.alter_column("points", existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=False)
    with op.batch_alter_table("mock_exams") as b:
        for col in ("course_ids", "hints_allowed", "results_released", "corrections_visibility", "results_visibility",
                    "max_attempts", "closes_at", "opens_at", "kind"):
            b.drop_column(col)
