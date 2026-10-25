"""corrections détaillées hors question : relecture des versions existantes

Avant, une \\correction{…} placée après les questions (hors de leur environnement) était lue comme du texte et
envoyée aux élèves avec la leçon. Cette migration relit les versions concernées avec le lecteur actuel : la
correction devient un bloc gardé sur le serveur, rattaché aux questions de l'exercice. Le source LaTeX des versions
ne change pas ; seuls les blocs (dérivés du source) et l'explication des exercices sont mis à jour. Les
compilations dont la numérotation des figures change sont supprimées : elles se refont à la prochaine visite.

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _figures(blocks: list) -> int:
    n = 0
    for b in blocks or []:
        n += b.get("type") == "tikz"
        n += _figures(b.get("items") or [])
    return n


def upgrade() -> None:
    from app.services.latex_lesson import parse_lesson  # lecteur actuel (même règle que pour les nouvelles versions)

    bind = op.get_bind()
    meta = sa.MetaData()
    versions = sa.Table("lesson_versions", meta, autoload_with=bind)
    lessons = sa.Table("lessons", meta, autoload_with=bind)
    assets = sa.Table("lesson_assets", meta, autoload_with=bind)
    exercises = sa.Table("exercises", meta, autoload_with=bind)
    builds = sa.Table("latex_builds", meta, autoload_with=bind)

    rows = bind.execute(sa.select(versions).where(versions.c.source_latex.like("%correction%"))).mappings().all()
    current = {r.current_version_id for r in bind.execute(sa.select(lessons.c.current_version_id).where(lessons.c.current_version_id.is_not(None)))}
    for v in rows:
        asset_ids = list((v["assets"] or {}).values())
        includes = {}
        if asset_ids:
            for a in bind.execute(sa.select(assets.c.path, assets.c.data).where(assets.c.id.in_(asset_ids))):
                if a.path.lower().endswith(".tex") and a.data is not None:  # fichiers inclus (\input) stockés en base
                    includes[a.path] = bytes(a.data).decode("utf-8", "replace")
        parsed = parse_lesson(v["source_latex"], set((v["assets"] or {}).keys()), includes)
        if not any(b["type"] == "correction" for b in parsed.blocks) and parsed.blocks == v["blocks"]:
            continue
        bind.execute(versions.update().where(versions.c.id == v["id"]).values(blocks=parsed.blocks))
        if _figures(v["blocks"]) != len(parsed.figure_sources):
            bind.execute(builds.delete().where(builds.c.lesson_id == v["lesson_id"], builds.c.source_hash == v["source_hash"]))
        if v["id"] in current:  # explication des exercices de la version courante
            for q in parsed.questions:
                if q.get("shared_correction"):
                    bind.execute(exercises.update().where(exercises.c.lesson_id == v["lesson_id"], exercises.c.latex_key == q["key"])
                                 .values(explanation=q["correction"]))


def downgrade() -> None:
    pass  # rien à défaire : les blocs restent dérivés du même source
