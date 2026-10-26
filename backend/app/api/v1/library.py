"""Bibliothèque pédagogique et éditeur LaTeX intégré (administrateur et enseignants)."""
import unicodedata
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS, SERIES, level_label
from app.core.deps import get_current_user, require_roles
from app.db.session import get_db
from app.models import (
    ClassMembership,
    Course,
    FigureRender,
    LatexBuild,
    Lesson,
    LessonAsset,
    LessonVersion,
    MockExam,
    Publication,
    SchoolClass,
    SelfAssessment,
    Subject,
    User,
)
from app.services.access import teacher_class_ids, teacher_subject_in_class
from app.services import blob_storage
from app.services.figure_preview import request_figures, run_figures
from app.services.latex_build import build_out, compiler_enabled, figure_preamble, request_build, run_build
from app.services.lesson_deletion import blocked_message, chapter_usage, delete_chapter, delete_lesson, lesson_usage
from app.services.lesson_files import copy_asset, is_text, read_project, store_asset, text_includes
from app.services.latex_lesson import correction_figures, iter_blocks, parse_lesson, public_blocks, source_hash, stamp_ids, template
from app.services.lessons import (
    active_assets,
    can_edit,
    create_version,
    draft_source,
    exercise_ids_by_key,
    is_library,
    make_current,
    require_edit,
    reveal_corrections,
    unlocked_corrections,
    visible_version,
)
from app.services.notifications import notify

router = APIRouter(tags=["bibliothèque"])
staff = require_roles("teacher", "admin")

MAX_ASSET_BYTES = 5 * 1024 * 1024


def _check_level(level: str, series: list[str] | None) -> list[str] | None:
    if level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    if not series:
        return None
    allowed = SERIES.get(level, ())
    bad = [s for s in series if s not in allowed]
    if bad:
        raise HTTPException(status_code=422, detail=f"Série(s) invalide(s) pour ce niveau : {', '.join(bad)}.")
    return sorted(set(series), key=list(allowed).index)


def _version_out(v: LessonVersion, current_id: int | None) -> dict:
    return {"id": v.id, "number": v.number, "note": v.note, "created_at": v.created_at.isoformat(), "current": v.id == current_id}


def _lesson_summary(db: Session, user: User, lesson: Lesson, publications: dict[int, list[dict]]) -> dict:
    return {
        "id": lesson.id,
        "title": lesson.title,
        "status": lesson.status,
        "library": is_library(lesson),
        "mine": lesson.owner_id == user.id,
        "editable": can_edit(user, lesson),
        "origin_lesson_id": lesson.origin_lesson_id,
        "has_version": lesson.current_version_id is not None or db.scalar(select(LessonVersion.id).where(LessonVersion.lesson_id == lesson.id).limit(1)) is not None,
        "latex": lesson.current_version_id is not None or bool(lesson.draft_latex),
        "publications": publications.get(lesson.id, []),
    }


# --- Bibliothèque ---------------------------------------------------------------------------------


@router.get("/library")
def library(
    subject_id: int | None = None, level: str | None = None, serie: str | None = None,
    user: User = Depends(staff), db: Session = Depends(get_db),
):
    """Chapitres et leçons : bibliothèque Edu-CI + leçons personnelles de l'enseignant."""
    if user.role == "teacher" and subject_id is None:
        subject_id = user.subject_id
    q = select(Course).order_by(Course.level, Course.position, Course.title)
    if subject_id:
        q = q.where(Course.subject_id == subject_id)
    if level:
        q = q.where(Course.level == level)
    chapters = [c for c in db.scalars(q) if not serie or not c.series or serie in c.series]
    if user.role == "teacher":  # chapitres de la bibliothèque + les siens
        chapters = [c for c in chapters if c.published or c.author_id == user.id]
    class_ids = teacher_class_ids(db, user.id) if user.role == "teacher" else []
    pubs: dict[int, list[dict]] = {}
    if class_ids:
        for p, k in db.execute(select(Publication, SchoolClass).join(SchoolClass, SchoolClass.id == Publication.class_id).where(Publication.class_id.in_(class_ids))):
            pubs.setdefault(p.lesson_id, []).append({"id": p.id, "class_id": k.id, "class_name": k.name, "version_id": p.version_id})
    subjects = {s.id: s.name for s in db.scalars(select(Subject))}
    out = []
    for c in chapters:
        lq = select(Lesson).where(Lesson.course_id == c.id).order_by(Lesson.position, Lesson.id)
        lessons = [l for l in db.scalars(lq) if l.owner_id is None or l.owner_id == user.id or user.role == "admin"]
        if user.role == "teacher":  # brouillons de la bibliothèque invisibles pour les enseignants
            lessons = [l for l in lessons if l.owner_id == user.id or l.status == "validated"]
        # Leçons archivées : montrées seulement à qui peut les modifier (pour les restaurer ou les supprimer).
        lessons = [l for l in lessons if l.status != "archived" or can_edit(user, l)]
        out.append({
            "id": c.id, "title": c.title, "description": c.description, "subject_id": c.subject_id,
            "subject_name": subjects.get(c.subject_id, ""), "level": c.level, "series": c.series or [],
            "level_label": LEVELS.get(c.level, c.level), "library": c.published, "mine": c.author_id == user.id,
            "lessons": [_lesson_summary(db, user, l, pubs) for l in lessons],
        })
    return {"chapters": out, "series": {k: list(v) for k, v in SERIES.items()}, "compiler": compiler_enabled()}


class ChapterIn(BaseModel):
    subject_id: int
    level: str
    series: list[str] | None = None
    title: str = Field(min_length=2, max_length=160)
    description: str = ""


@router.post("/chapters", status_code=201)
def create_chapter(data: ChapterIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    if db.get(Subject, data.subject_id) is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    if user.role == "teacher" and data.subject_id != user.subject_id:
        raise HTTPException(status_code=403, detail="Un enseignant crée des chapitres dans sa seule matière.")
    series = _check_level(data.level, data.series)
    admin = user.role == "admin"
    # Chapitre d'un administrateur = bibliothèque ; d'un enseignant = personnel (visible de ses classes via les publications).
    c = Course(subject_id=data.subject_id, level=data.level, series=series, title=data.title.strip(), description=data.description.strip(),
               author_id=user.id, published=admin, validated=admin)
    db.add(c)
    db.commit()
    return {"id": c.id, "title": c.title}


class LessonIn(BaseModel):
    title: str = Field(min_length=2, max_length=160)


@router.post("/chapters/{chapter_id}/lessons", status_code=201)
def create_lesson(chapter_id: int, data: LessonIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    c = db.get(Course, chapter_id)
    if c is None or (user.role == "teacher" and not c.published and c.author_id != user.id):
        raise HTTPException(status_code=404, detail="Chapitre introuvable.")
    if user.role == "teacher" and c.subject_id != user.subject_id:
        raise HTTPException(status_code=403, detail="Un enseignant crée des leçons dans sa seule matière.")
    subject = db.get(Subject, c.subject_id)
    src = template(matiere=subject.name, niveau=LEVELS.get(c.level, c.level), serie=", ".join(c.series or []), chapitre=c.title, lecon=data.title.strip())
    position = len(db.scalars(select(Lesson.id).where(Lesson.course_id == c.id)).all()) + 1
    lesson = Lesson(
        course_id=c.id, title=data.title.strip(), content="", position=position, draft_latex=src, status="draft",
        owner_id=None if user.role == "admin" else user.id,
    )
    db.add(lesson)
    db.commit()
    return {"id": lesson.id}


# --- Éditeur -----------------------------------------------------------------------------------------


def _latex_for(path: str) -> str:
    if path.endswith(".tex"):
        return f"\\input{{{path[:-4]}}}"
    if path.endswith((".sty", ".bib")):
        return f"\\usepackage{{{path.rsplit('/', 1)[-1][:-4]}}}" if path.endswith(".sty") else ""
    return f"\\includegraphics[width=0.6\\linewidth]{{{path}}}"


def _asset_out(a: LessonAsset) -> dict:
    return {
        "id": a.id, "path": a.path, "mime": a.mime, "size": a.size, "width": a.width, "height": a.height,
        "description": a.description, "kind": "texte" if is_text(a.path) else "image", "latex": _latex_for(a.path),
    }


def _assets_out(db: Session, lesson_id: int) -> list[dict]:
    rows = db.scalars(select(LessonAsset).where(LessonAsset.lesson_id == lesson_id, LessonAsset.active.is_(True)).order_by(LessonAsset.path))
    return [_asset_out(a) for a in rows]


@router.get("/lessons/{lesson_id}/edit")
def edit_lesson(lesson_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    course = db.get(Course, lesson.course_id)
    src = draft_source(db, lesson)
    assets = active_assets(db, lesson.id)
    build = db.scalar(select(LatexBuild).where(LatexBuild.lesson_id == lesson.id, LatexBuild.source_hash == source_hash(src, assets)))
    versions = db.scalars(select(LessonVersion).where(LessonVersion.lesson_id == lesson.id).order_by(LessonVersion.number.desc()))
    return {
        "id": lesson.id,
        "title": lesson.title,
        "status": lesson.status,
        "library": is_library(lesson),
        "chapter": {"id": course.id, "title": course.title, "level": course.level, "series": course.series or [], "subject_id": course.subject_id},
        "source": src,
        "assets": _assets_out(db, lesson.id),
        "versions": [_version_out(v, lesson.current_version_id) for v in versions],
        "build": build_out(build),
        "compiler": compiler_enabled(),
    }


class DraftIn(BaseModel):
    source: str = Field(max_length=500_000)


@router.put("/lessons/{lesson_id}/draft")
def save_draft(lesson_id: int, data: DraftIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    lesson.draft_latex = data.source
    db.commit()
    return {"saved": True, "updated_at": lesson.updated_at.isoformat()}


class PreviewIn(BaseModel):
    source: str = Field(max_length=500_000)
    lesson_id: int | None = None


@router.post("/latex/preview")
def preview(data: PreviewIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Aperçu instantané (sans compilation) : blocs, métadonnées et avertissements avec numéro de ligne."""
    assets: dict[str, int] = {}
    includes: dict[str, str] = {}
    if data.lesson_id:
        lesson = db.get(Lesson, data.lesson_id)
        if lesson and can_edit(user, lesson):
            assets = active_assets(db, lesson.id)
            includes = text_includes(db, lesson.id)
    parsed = parse_lesson(data.source, set(assets), includes)
    for _, b in iter_blocks(parsed.blocks, include_corrections=True):  # aperçu : équipe pédagogique seulement
        if b["type"] == "image":
            b["asset_id"] = assets.get(b["path"])
    return {"meta": parsed.meta, "blocks": parsed.blocks, "warnings": parsed.warnings, "exercises": parsed.exercises}


class StampIn(BaseModel):
    source: str = Field(max_length=500_000)


@router.post("/latex/stamp-ids")
def stamp_ids_route(data: StampIn, user: User = Depends(staff)):
    """Ajoute dans le source les identifiants manquants des exercices et sous-questions (bouton « Numéroter »)."""
    source, added = stamp_ids(data.source)
    return {"source": source, "added": added}


@router.post("/latex/figures")
def preview_figures(data: PreviewIn, background: BackgroundTasks, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Figures TikZ de l'aperçu : servies depuis le cache, ou compilées seules en tâche de fond (quelques secondes).
    L'éditeur rappelle cette route tant qu'une figure est « pending »."""
    assets: dict[str, int] = {}
    includes: dict[str, str] = {}
    if data.lesson_id:
        lesson = db.get(Lesson, data.lesson_id)
        if lesson and can_edit(user, lesson):
            assets = active_assets(db, lesson.id)
            includes = text_includes(db, lesson.id)
    sources = parse_lesson(data.source, set(assets), includes).figure_sources
    figures, todo = request_figures(db, data.source, sources)
    if todo:
        background.add_task(run_figures, todo, figure_preamble(data.source), list(assets.values()))
    return {"figures": figures}


@router.get("/latex/figures/{key}")
def preview_figure(key: str, user: User = Depends(staff), db: Session = Depends(get_db)):
    row = db.get(FigureRender, key)
    if row is None or row.status != "ready" or not row.svg:
        raise HTTPException(status_code=404, detail="Figure indisponible.")
    # Affichée via <img> : le SVG ne peut pas exécuter de script ; la politique de sécurité l'interdit en plus.
    return Response(row.svg, media_type="image/svg+xml", headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Cache-Control": "private, max-age=86400"})


@router.post("/lessons/{lesson_id}/compile")
def compile_draft(lesson_id: int, background: BackgroundTasks, user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    src, assets = draft_source(db, lesson), active_assets(db, lesson.id)
    build = request_build(db, lesson.id, src, assets)
    db.commit()
    if build.status == "pending":
        background.add_task(run_build, build.id, src, assets)
    return build_out(build)


def _build_for_view(db: Session, user: User, build_id: int) -> LatexBuild:
    build = db.get(LatexBuild, build_id)
    if build is None:
        raise HTTPException(status_code=404, detail="Compilation introuvable.")
    if build.exam_id is not None:  # évaluation imprimable : son auteur ou un administrateur
        exam = db.get(MockExam, build.exam_id)
        if user.role != "admin" and not (user.role == "teacher" and exam.creator_id == user.id):
            raise HTTPException(status_code=404, detail="Compilation introuvable.")
        return build
    lesson = db.get(Lesson, build.lesson_id)
    if not can_edit(user, lesson):
        version = visible_version(db, user, lesson)  # 404 si aucun accès
        if version is None or version.source_hash != build.source_hash:
            raise HTTPException(status_code=404, detail="Compilation introuvable.")
    return build


@router.get("/builds/{build_id}")
def get_build(build_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return build_out(_build_for_view(db, user, build_id))


@router.get("/builds/{build_id}/pdf")
def build_pdf(build_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    build = _build_for_view(db, user, build_id)
    if build.status != "ready" or not build.pdf:
        raise HTTPException(status_code=404, detail="PDF pas encore disponible.")
    title = db.get(MockExam, build.exam_id).title if build.exam_id else db.get(Lesson, build.lesson_id).title
    ascii_name = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    ascii_name = "".join(ch if ch.isalnum() else "-" for ch in ascii_name)[:60].strip("-") or "document"
    disposition = f"inline; filename=\"{ascii_name}.pdf\"; filename*=UTF-8''{quote(title[:60])}.pdf"
    return Response(build.pdf, media_type="application/pdf", headers={"Content-Disposition": disposition})


@router.get("/builds/{build_id}/figures/{n}")
def build_figure(build_id: int, n: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    build = _build_for_view(db, user, build_id)
    if n < 0 or n >= len(build.figures or []) or not build.figures[n]:
        raise HTTPException(status_code=404, detail="Figure indisponible.")
    if build.lesson_id and user.role not in ("teacher", "admin"):
        # Figure d'une correction détaillée : pas avant que l'élève ait répondu aux questions liées.
        lesson = db.get(Lesson, build.lesson_id)
        version = visible_version(db, user, lesson)
        in_correction = correction_figures(version.blocks).get(n) if version else None
        if in_correction is not None and (user.role != "student" or in_correction not in unlocked_corrections(db, user.id, lesson.id, version.blocks)):
            raise HTTPException(status_code=404, detail="Figure indisponible.")
    # Affichée via <img> : le SVG ne peut pas exécuter de script ; la politique de sécurité l'interdit en plus.
    return Response(build.figures[n], media_type="image/svg+xml", headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Cache-Control": "private, max-age=86400"})


# --- Fichiers (images) ------------------------------------------------------------------------------


@router.post("/lessons/{lesson_id}/assets", status_code=201)
async def upload_asset(lesson_id: int, file: UploadFile = File(...), path: str = Form(""), user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    name = path or f"images/{file.filename or ''}"
    asset = store_asset(db, lesson, name, await file.read(MAX_ASSET_BYTES + 1), user)
    db.commit()
    return _asset_out(asset)


class AssetPatch(BaseModel):
    description: str = Field(max_length=500)


@router.patch("/lesson-assets/{asset_id}")
def describe_asset(asset_id: int, data: AssetPatch, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Texte alternatif de l'image : lu par les lecteurs d'écran et par le tuteur (qui ne « voit » pas l'image)."""
    asset = db.get(LessonAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Fichier introuvable.")
    require_edit(user, db.get(Lesson, asset.lesson_id))
    asset.description = data.description.strip()
    db.commit()
    return _asset_out(asset)


@router.post("/lessons/{lesson_id}/import")
async def import_project(lesson_id: int, file: UploadFile = File(...), user: User = Depends(staff), db: Session = Depends(get_db)):
    """Importe un .tex ou un projet .zip (fichier principal + images et fichiers inclus, sous-dossiers compris)."""
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Archive trop volumineuse (50 Mo au plus).")
    report = read_project(file.filename or "", data)
    imported, ignored = [], list(report.ignored)
    for path, content in sorted(report.files.items()):
        try:
            store_asset(db, lesson, path, content, user)
            imported.append(path)
        except HTTPException as e:
            ignored.append(f"{path} ({e.detail})")
    lesson.draft_latex = report.source
    db.commit()
    assets = active_assets(db, lesson.id)
    parsed = parse_lesson(report.source, set(assets), text_includes(db, lesson.id))
    return {
        "main": report.main, "imported": imported, "ignored": ignored, "warnings": parsed.warnings,
        "source": report.source, "assets": _assets_out(db, lesson.id),
    }


@router.delete("/lesson-assets/{asset_id}", status_code=204)
def delete_asset(asset_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    asset = db.get(LessonAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Fichier introuvable.")
    require_edit(user, db.get(Lesson, asset.lesson_id))
    asset.active = False  # les versions publiées qui l'utilisent l'affichent toujours
    db.commit()


@router.get("/lesson-assets/{asset_id}")
def get_asset(asset_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    asset = db.get(LessonAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Fichier introuvable.")
    lesson = db.get(Lesson, asset.lesson_id)
    if not can_edit(user, lesson):
        version = visible_version(db, user, lesson)
        if version is None or asset_id not in (version.assets or {}).values():
            raise HTTPException(status_code=404, detail="Fichier introuvable.")
    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    if asset.mime == "image/svg+xml":
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    media = "text/plain; charset=utf-8" if is_text(asset.path) else asset.mime
    return Response(blob_storage.load(asset), media_type=media, headers=headers)


# --- Versions, validation, copie ---------------------------------------------------------------------


class VersionIn(BaseModel):
    note: str = Field(default="", max_length=300)


@router.post("/lessons/{lesson_id}/versions", status_code=201)
def new_version(lesson_id: int, data: VersionIn, background: BackgroundTasks, user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    version = create_version(db, lesson, user, data.note)
    build = request_build(db, lesson.id, version.source_latex, version.assets)
    db.commit()
    if build.status == "pending":
        background.add_task(run_build, build.id, version.source_latex, version.assets)
    return {**_version_out(version, lesson.current_version_id), "build": build_out(build)}


class ValidateIn(BaseModel):
    version_id: int | None = None


@router.post("/lessons/{lesson_id}/validate")
def validate(lesson_id: int, data: ValidateIn, background: BackgroundTasks, user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    """Administrateur : une version de la bibliothèque devient la version de référence visible des élèves."""
    lesson = db.get(Lesson, lesson_id)
    if lesson is None or not is_library(lesson):
        raise HTTPException(status_code=404, detail="Leçon de la bibliothèque introuvable.")
    version = db.get(LessonVersion, data.version_id) if data.version_id else create_version(db, lesson, user, "Validation")
    if version is None or version.lesson_id != lesson.id:
        raise HTTPException(status_code=404, detail="Version introuvable.")
    lesson.status = "validated"
    make_current(db, lesson, version)
    build = request_build(db, lesson.id, version.source_latex, version.assets)  # PDF et figures pour les élèves
    db.commit()
    if build.status == "pending":
        background.add_task(run_build, build.id, version.source_latex, version.assets)
    return {"id": lesson.id, "status": lesson.status, "current_version_id": version.id}


@router.post("/lessons/{lesson_id}/archive")
def archive(lesson_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    lesson.status = "archived"
    db.commit()
    return {"id": lesson.id, "status": lesson.status}


@router.post("/lessons/{lesson_id}/restore")
def restore(lesson_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Sort une leçon des archives : validée si elle a une version courante, sinon brouillon."""
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    if lesson.status == "archived":
        lesson.status = "validated" if lesson.current_version_id else "draft"
        db.commit()
    return {"id": lesson.id, "status": lesson.status}


@router.get("/lessons/{lesson_id}/usage")
def usage(lesson_id: int, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    """Ce que la suppression effacerait, et ce qui l'empêche (réponses d'élèves, évaluations, publications)."""
    lesson = db.get(Lesson, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    return lesson_usage(db, lesson)


@router.delete("/lessons/{lesson_id}", status_code=204)
def delete_lesson_route(lesson_id: int, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    lesson = db.get(Lesson, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    u = lesson_usage(db, lesson)
    if not u["deletable"]:
        raise HTTPException(status_code=409, detail=blocked_message(lesson.title, u["blocking"]))
    delete_lesson(db, lesson)
    db.commit()


@router.get("/chapters/{chapter_id}/usage")
def chapter_usage_route(chapter_id: int, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    chapter = db.get(Course, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapitre introuvable.")
    return chapter_usage(db, chapter)


@router.delete("/chapters/{chapter_id}", status_code=204)
def delete_chapter_route(chapter_id: int, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    chapter = db.get(Course, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapitre introuvable.")
    u = chapter_usage(db, chapter)
    if not u["deletable"]:
        names = " ; ".join(f"« {b['title']} » ({', '.join(b['blocking'])})" for b in u["blocked"])
        raise HTTPException(status_code=409, detail=f"Chapitre non supprimable : {names}. Les résultats des élèves et le travail des enseignants sont conservés ; tu peux archiver les leçons concernées pour les retirer des élèves.")
    delete_chapter(db, chapter)
    db.commit()


@router.post("/lessons/{lesson_id}/copy", status_code=201)
def copy_lesson(lesson_id: int, user: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    """Copie personnelle d'une leçon de la bibliothèque : l'original n'est jamais modifié."""
    original = db.get(Lesson, lesson_id)
    if original is None or not is_library(original) or original.status != "validated":
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    course = db.get(Course, original.course_id)
    if course.subject_id != user.subject_id:
        raise HTTPException(status_code=403, detail="Tu ne peux copier que des leçons de ta matière.")
    if original.current_version_id:
        src = db.get(LessonVersion, original.current_version_id).source_latex
    else:
        src = draft_source(db, original)
    copy = Lesson(
        course_id=original.course_id, title=original.title, content="", position=original.position, draft_latex=src,
        status="draft", owner_id=user.id, origin_lesson_id=original.id, alt_titles=original.alt_titles, keywords=original.keywords, source=original.source,
    )
    db.add(copy)
    db.flush()
    if original.current_version_id:  # les images suivent la copie
        version = db.get(LessonVersion, original.current_version_id)
        for path, asset_id in (version.assets or {}).items():
            copy_asset(db, db.get(LessonAsset, asset_id), copy, user)
    db.commit()
    return {"id": copy.id}


# --- Publication aux classes --------------------------------------------------------------------------


class PublishIn(BaseModel):
    lesson_id: int
    version_id: int | None = None


@router.post("/classes/{class_id}/publications", status_code=201)
def publish(class_id: int, data: PublishIn, background: BackgroundTasks, user: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    klass = db.get(SchoolClass, class_id)
    subject_id = teacher_subject_in_class(db, user.id, class_id) if klass else None
    if klass is None or subject_id is None:
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    lesson = db.get(Lesson, data.lesson_id)
    if lesson is None or lesson.status == "archived" or not (lesson.owner_id == user.id or (is_library(lesson) and lesson.status == "validated")):
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    course = db.get(Course, lesson.course_id)
    if course.subject_id != subject_id:
        raise HTTPException(status_code=422, detail="Cette leçon n'est pas dans la matière que tu enseignes dans cette classe.")
    if is_library(lesson):
        version = db.get(LessonVersion, lesson.current_version_id) if lesson.current_version_id else None
        if version is None:  # ancienne leçon (texte) : on la fige en LaTeX au moment de la publier
            raise HTTPException(status_code=422, detail="Cette leçon n'existe pas encore en LaTeX : copie-la pour la publier.")
    elif data.version_id:
        version = db.get(LessonVersion, data.version_id)
        if version is None or version.lesson_id != lesson.id:
            raise HTTPException(status_code=404, detail="Version introuvable.")
    else:
        version = create_version(db, lesson, user, "Publication")
    if not is_library(lesson):
        lesson.status = "validated"
        make_current(db, lesson, version)
    existing = db.scalar(select(Publication).where(Publication.class_id == class_id, Publication.lesson_id == lesson.id))
    if existing:
        existing.version_id, existing.teacher_id = version.id, user.id
        pub = existing
    else:
        pub = Publication(class_id=class_id, lesson_id=lesson.id, version_id=version.id, teacher_id=user.id)
        db.add(pub)
    students = list(db.scalars(select(ClassMembership.student_id).where(ClassMembership.class_id == class_id)))
    notify(db, students, f"Nouvelle leçon : {lesson.title}", f"Publiée par {user.full_name}.", link=f"/lessons/{lesson.id}")
    build = request_build(db, lesson.id, version.source_latex, version.assets)
    db.commit()
    if build.status == "pending":
        background.add_task(run_build, build.id, version.source_latex, version.assets)
    return {"id": pub.id, "class_id": class_id, "lesson_id": lesson.id, "version_id": version.id, "version_number": version.number}


@router.delete("/publications/{publication_id}", status_code=204)
def unpublish(publication_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    pub = db.get(Publication, publication_id)
    if pub is None or (user.role == "teacher" and teacher_subject_in_class(db, user.id, pub.class_id) is None):
        raise HTTPException(status_code=404, detail="Publication introuvable.")
    db.delete(pub)
    db.commit()


@router.get("/my-lessons")
def my_lessons(user: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    """Leçons publiées par les enseignants des classes de l'élève."""
    class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == user.id)))
    rows = db.execute(
        select(Publication, Lesson, Course, User)
        .join(Lesson, Lesson.id == Publication.lesson_id)
        .join(Course, Course.id == Lesson.course_id)
        .join(User, User.id == Publication.teacher_id)
        .where(Publication.class_id.in_(class_ids or [0]), Lesson.status != "archived")
        .order_by(Publication.published_at.desc())
    ).all()
    subjects = {s.id: s.name for s in db.scalars(select(Subject))}
    seen, out = set(), []
    for p, lesson, course, teacher in rows:
        if lesson.id in seen:
            continue
        seen.add(lesson.id)
        out.append({
            "lesson_id": lesson.id, "title": lesson.title, "chapter": course.title, "subject_name": subjects.get(course.subject_id, ""),
            "teacher_name": teacher.full_name, "published_at": p.published_at.isoformat(),
        })
    return out


def lesson_view(db: Session, user: User, lesson: Lesson, version: LessonVersion) -> dict:
    """Contenu d'une version LaTeX pour la page de leçon (réponses masquées pour les élèves)."""
    staff_view = user.role in ("teacher", "admin")
    blocks = public_blocks(version.blocks, reveal_answers=staff_view)
    if user.role == "student":  # corrections détaillées : seulement après les réponses aux questions liées
        blocks = reveal_corrections(blocks, version.blocks, unlocked_corrections(db, user.id, lesson.id, version.blocks))
        # Auto-évaluations : réponse attendue et critères seulement si l'élève les a déjà révélés.
        from app.api.v1.catalog import self_check_out  # import local : évite une dépendance circulaire

        full = {b["uid"]: b for _, b in iter_blocks(version.blocks) if b["type"] == "sousquestion"}
        rows = {r.uid: r for r in db.scalars(select(SelfAssessment).where(SelfAssessment.student_id == user.id, SelfAssessment.lesson_id == lesson.id))}
        for _, b in iter_blocks(blocks):
            if b["type"] == "sousquestion" and b["format"] == "autoeval" and b["uid"] in full:
                b["self_check"] = self_check_out(rows.get(b["uid"]), full[b["uid"]])
    ids = exercise_ids_by_key(db, lesson.id) if version.id == lesson.current_version_id else {}
    for _, b in iter_blocks(blocks, include_corrections=True):  # ici, seulement les corrections déjà autorisées
        if b["type"] in ("qcm", "vraifaux", "numerique", "courte", "etapes"):
            b["exercise_id"] = ids.get(b["key"])
        elif b["type"] == "image":
            b["asset_id"] = (version.assets or {}).get(b["path"])
            if b["asset_id"]:
                a = db.get(LessonAsset, b["asset_id"])
                b["alt"] = a.description if a else ""
    build = db.scalar(select(LatexBuild).where(LatexBuild.lesson_id == lesson.id, LatexBuild.source_hash == version.source_hash))
    return {
        "format": "latex",
        "version": {"id": version.id, "number": version.number},
        "meta": version.meta,
        "level_label": level_label(version.meta.get("niveau"), None),
        "blocks": blocks,
        "build": {"id": build.id, "status": build.status, "figures": [f is not None for f in (build.figures or [])]} if build else None,
    }
