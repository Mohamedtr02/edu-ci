"""un enseignant par matière, documents pédagogiques (RAG), réglages IA

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-22
"""
import secrets

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("subject_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_users_subject_id_subjects", "subjects", ["subject_id"], ["id"])

    with op.batch_alter_table("teacher_classes") as b:
        b.add_column(sa.Column("teacher_code", sa.String(length=12), nullable=True))
        b.create_index(op.f("ix_teacher_classes_teacher_code"), ["teacher_code"], unique=True)

    op.create_table(
        "class_teachers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("joined_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["class_id"], ["teacher_classes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"]),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("class_id", "subject_id"),
        sa.UniqueConstraint("class_id", "teacher_id"),
    )
    op.create_index(op.f("ix_class_teachers_class_id"), "class_teachers", ["class_id"], unique=False)
    op.create_index(op.f("ix_class_teachers_teacher_id"), "class_teachers", ["teacher_id"], unique=False)

    with op.batch_alter_table("ai_conversations") as b:
        b.add_column(sa.Column("subject_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_ai_conversations_subject_id_subjects", "subjects", ["subject_id"], ["id"], ondelete="SET NULL")
    with op.batch_alter_table("ai_messages") as b:
        b.add_column(sa.Column("sources", sa.JSON(), nullable=True))
        b.add_column(sa.Column("provider", sa.String(length=30), nullable=True))

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=True),
        sa.Column("level", sa.String(length=10), nullable=True),
        sa.Column("exam", sa.String(length=20), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("related_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_name", sa.String(length=80), nullable=False),
        sa.Column("mime", sa.String(length=120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("embedding_model", sa.String(length=120), nullable=True),
        sa.Column("uploaded_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["related_id"], ["documents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"]),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_name"),
    )
    op.create_index(op.f("ix_documents_kind"), "documents", ["kind"], unique=False)
    op.create_index(op.f("ix_documents_level"), "documents", ["level"], unique=False)
    op.create_index(op.f("ix_documents_subject_id"), "documents", ["subject_id"], unique=False)
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_document_chunks_document_id"), "document_chunks", ["document_id"], unique=False)
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("key"),
    )

    # --- Reprise des données existantes ---
    conn = op.get_bind()
    # Matière d'un enseignant existant : celle de ses devoirs, sinon de ses cours (sinon à renseigner).
    for (teacher_id,) in conn.execute(sa.text("SELECT id FROM users WHERE role = 'teacher' AND subject_id IS NULL")).all():
        subject = conn.execute(
            sa.text("SELECT subject_id FROM assignments WHERE teacher_id = :t GROUP BY subject_id ORDER BY COUNT(*) DESC LIMIT 1"), {"t": teacher_id}
        ).scalar() or conn.execute(
            sa.text("SELECT subject_id FROM courses WHERE author_id = :t GROUP BY subject_id ORDER BY COUNT(*) DESC LIMIT 1"), {"t": teacher_id}
        ).scalar()
        if subject:
            conn.execute(sa.text("UPDATE users SET subject_id = :s WHERE id = :t"), {"s": subject, "t": teacher_id})
    used = {c for (c,) in conn.execute(sa.text("SELECT join_code FROM teacher_classes")).all()}
    for class_id, owner_id in conn.execute(sa.text("SELECT id, teacher_id FROM teacher_classes")).all():
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        while code in used:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        used.add(code)
        conn.execute(sa.text("UPDATE teacher_classes SET teacher_code = :c WHERE id = :i"), {"c": code, "i": class_id})
        subject = conn.execute(sa.text("SELECT subject_id FROM users WHERE id = :t"), {"t": owner_id}).scalar()
        if subject:
            conn.execute(
                sa.text("INSERT INTO class_teachers (class_id, teacher_id, subject_id, joined_at) VALUES (:c, :t, :s, CURRENT_TIMESTAMP)"),
                {"c": class_id, "t": owner_id, "s": subject},
            )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_index(op.f("ix_document_chunks_document_id"), table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_index(op.f("ix_documents_subject_id"), table_name="documents")
    op.drop_index(op.f("ix_documents_level"), table_name="documents")
    op.drop_index(op.f("ix_documents_kind"), table_name="documents")
    op.drop_table("documents")
    with op.batch_alter_table("ai_messages") as b:
        b.drop_column("provider")
        b.drop_column("sources")
    with op.batch_alter_table("ai_conversations") as b:
        b.drop_constraint("fk_ai_conversations_subject_id_subjects", type_="foreignkey")
        b.drop_column("subject_id")
    op.drop_index(op.f("ix_class_teachers_teacher_id"), table_name="class_teachers")
    op.drop_index(op.f("ix_class_teachers_class_id"), table_name="class_teachers")
    op.drop_table("class_teachers")
    with op.batch_alter_table("teacher_classes") as b:
        b.drop_index(op.f("ix_teacher_classes_teacher_code"))
        b.drop_column("teacher_code")
    with op.batch_alter_table("users") as b:
        b.drop_constraint("fk_users_subject_id_subjects", type_="foreignkey")
        b.drop_column("subject_id")
