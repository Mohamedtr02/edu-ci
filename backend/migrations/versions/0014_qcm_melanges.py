"""QCM : choix mélangés (la bonne réponse n'est plus toujours en A)

Les versions enregistrées avant ce changement présentent les choix dans l'ordre du source, où le \\bonne est souvent
écrit en premier. Cette migration leur applique le même mélange que le lecteur actuel (déterministe par question,
sauf option « fixe ») et met à jour les exercices de la version courante (ordre des choix, indice des bonnes
réponses). Le source LaTeX, les évaluations déjà créées (questions figées) et les notes ne changent pas.

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.services.latex_lesson import QUESTION_TYPES, iter_blocks, shuffle_stored_blocks
    from app.services.lessons import question_fields

    bind = op.get_bind()
    meta = sa.MetaData()
    versions = sa.Table("lesson_versions", meta, autoload_with=bind)
    lessons = sa.Table("lessons", meta, autoload_with=bind)
    exercises = sa.Table("exercises", meta, autoload_with=bind)
    current = {r.current_version_id for r in bind.execute(sa.select(lessons.c.current_version_id).where(lessons.c.current_version_id.is_not(None)))}
    for v in bind.execute(sa.select(versions.c.id, versions.c.lesson_id, versions.c.blocks)).mappings().all():
        blocks = v["blocks"] or []
        if not shuffle_stored_blocks(blocks):
            continue
        bind.execute(versions.update().where(versions.c.id == v["id"]).values(blocks=blocks))
        if v["id"] not in current:
            continue
        for _, b in iter_blocks(blocks):
            if b["type"] == "qcm" and b.get("order") and b["type"] in QUESTION_TYPES:
                fields = question_fields(b)
                if fields:
                    bind.execute(exercises.update().where(exercises.c.lesson_id == v["lesson_id"], exercises.c.latex_key == b["key"])
                                 .values(choices=fields["choices"], correct_index=fields["correct_index"], answer=fields["answer"]))


def downgrade() -> None:
    pass  # l'ordre mélangé reste valable : rien à défaire
