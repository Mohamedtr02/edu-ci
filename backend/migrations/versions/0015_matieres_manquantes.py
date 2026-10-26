"""matières manquantes : physique-chimie, philosophie, espagnol, allemand, EDHC

Ajoutées seulement si elles n'existent pas déjà (aucune matière existante n'est modifiée).

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

SUBJECTS = [
    ("physchim", "Physique-Chimie"),
    ("philo", "Philosophie"),
    ("espagnol", "Espagnol"),
    ("allemand", "Allemand"),
    ("edhc", "EDHC"),
]


def upgrade() -> None:
    bind = op.get_bind()
    subjects = sa.Table("subjects", sa.MetaData(), autoload_with=bind)
    existing = {r.code for r in bind.execute(sa.select(subjects.c.code))}
    names = {r.name for r in bind.execute(sa.select(subjects.c.name))}
    rows = [{"code": c, "name": n} for c, n in SUBJECTS if c not in existing and n not in names]
    if rows:
        bind.execute(subjects.insert(), rows)


def downgrade() -> None:
    # On ne retire une matière que si rien ne s'y rattache (chapitres, enseignants, documents, conversations…).
    bind = op.get_bind()
    meta = sa.MetaData()
    meta.reflect(bind=bind)
    linked = [t for t in meta.tables.values() if "subject_id" in t.c]
    subjects = meta.tables["subjects"]
    for code, _ in SUBJECTS:
        sid = bind.execute(sa.select(subjects.c.id).where(subjects.c.code == code)).scalar()
        if sid is None:
            continue
        if not any(bind.execute(sa.select(t.c.subject_id).where(t.c.subject_id == sid).limit(1)).first() for t in linked):
            bind.execute(subjects.delete().where(subjects.c.id == sid))
