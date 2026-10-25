"""leçons LaTeX : séries, versions figées, fichiers, compilations, publications aux classes

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("serie", sa.String(length=4), nullable=True))
    with op.batch_alter_table("teacher_classes") as b:
        b.add_column(sa.Column("serie", sa.String(length=4), nullable=True))
    with op.batch_alter_table("courses") as b:
        b.add_column(sa.Column("series", sa.JSON(), nullable=True))
        b.add_column(sa.Column("position", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("exercises") as b:
        b.add_column(sa.Column("latex_key", sa.String(length=20), nullable=True))
        b.add_column(sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))

    op.create_table(
        "lesson_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("source_latex", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("blocks", sa.JSON(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("assets", sa.JSON(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lesson_id", "number"),
    )
    op.create_index(op.f("ix_lesson_versions_lesson_id"), "lesson_versions", ["lesson_id"], unique=False)
    op.create_index(op.f("ix_lesson_versions_source_hash"), "lesson_versions", ["source_hash"], unique=False)

    with op.batch_alter_table("lessons") as b:
        b.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("origin_lesson_id", sa.Integer(), nullable=True))
        # Les leçons existantes restent visibles : elles sont « validées » (contenu de démonstration signalé « à valider » par le cours).
        b.add_column(sa.Column("status", sa.String(length=12), nullable=False, server_default="validated"))
        b.add_column(sa.Column("draft_latex", sa.Text(), nullable=True))
        b.add_column(sa.Column("current_version_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("alt_titles", sa.JSON(), nullable=False, server_default="[]"))
        b.add_column(sa.Column("keywords", sa.JSON(), nullable=False, server_default="[]"))
        b.add_column(sa.Column("source", sa.Text(), nullable=False, server_default=""))
        b.add_column(sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
        b.create_index(op.f("ix_lessons_owner_id"), ["owner_id"], unique=False)
        b.create_foreign_key("fk_lessons_owner_id_users", "users", ["owner_id"], ["id"], ondelete="CASCADE")
        b.create_foreign_key("fk_lessons_origin_lesson_id_lessons", "lessons", ["origin_lesson_id"], ["id"], ondelete="SET NULL")
        b.create_foreign_key("fk_lessons_current_version_id_lesson_versions", "lesson_versions", ["current_version_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "lesson_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column("mime", sa.String(length=80), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_lesson_assets_lesson_id"), "lesson_assets", ["lesson_id"], unique=False)
    op.create_table(
        "latex_builds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column("log", sa.Text(), nullable=False),
        sa.Column("pdf", sa.LargeBinary(), nullable=True),
        sa.Column("figures", sa.JSON(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lesson_id", "source_hash"),
    )
    op.create_index(op.f("ix_latex_builds_lesson_id"), "latex_builds", ["lesson_id"], unique=False)
    op.create_table(
        "publications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["class_id"], ["teacher_classes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["lesson_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_publications_class_id"), "publications", ["class_id"], unique=False)
    op.create_index(op.f("ix_publications_lesson_id"), "publications", ["lesson_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_publications_lesson_id"), table_name="publications")
    op.drop_index(op.f("ix_publications_class_id"), table_name="publications")
    op.drop_table("publications")
    op.drop_index(op.f("ix_latex_builds_lesson_id"), table_name="latex_builds")
    op.drop_table("latex_builds")
    op.drop_index(op.f("ix_lesson_assets_lesson_id"), table_name="lesson_assets")
    op.drop_table("lesson_assets")
    with op.batch_alter_table("lessons") as b:
        b.drop_constraint("fk_lessons_current_version_id_lesson_versions", type_="foreignkey")
        b.drop_constraint("fk_lessons_origin_lesson_id_lessons", type_="foreignkey")
        b.drop_constraint("fk_lessons_owner_id_users", type_="foreignkey")
        b.drop_index(op.f("ix_lessons_owner_id"))
        for col in ("updated_at", "source", "keywords", "alt_titles", "current_version_id", "draft_latex", "status", "origin_lesson_id", "owner_id"):
            b.drop_column(col)
    op.drop_index(op.f("ix_lesson_versions_source_hash"), table_name="lesson_versions")
    op.drop_index(op.f("ix_lesson_versions_lesson_id"), table_name="lesson_versions")
    op.drop_table("lesson_versions")
    with op.batch_alter_table("exercises") as b:
        b.drop_column("archived")
        b.drop_column("latex_key")
    with op.batch_alter_table("courses") as b:
        b.drop_column("position")
        b.drop_column("series")
    with op.batch_alter_table("teacher_classes") as b:
        b.drop_column("serie")
    with op.batch_alter_table("users") as b:
        b.drop_column("serie")
