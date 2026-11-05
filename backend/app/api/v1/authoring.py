"""Aide à la rédaction par l'IA dans l'éditeur : génération d'exercices, conversion d'un PDF en leçon."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.constants import LEVELS, level_label
from app.core.deps import require_roles
from app.db.session import get_db
from app.models import Course, Document, Lesson, Subject, User
from app.services.ai_authoring import MAX_EXERCISES, TYPES, Draft, document_to_lesson, generate_exercises
from app.services.ai_providers import ProviderError
from app.services.documents import ALLOWED, ExtractionError, extract_pages, file_bytes, real_document_type
from app.services.lessons import draft_source, require_edit

router = APIRouter(tags=["rédaction assistée"])
staff = require_roles("teacher", "admin")
MAX_IMPORT_BYTES = 20 * 1024 * 1024


def _out(d: Draft) -> dict:
    return {"latex": d.latex, "warnings": d.warnings, "questions": d.questions, "cached": d.cached, "truncated": d.truncated}


def _level(db: Session, lesson: Lesson) -> tuple[Course, str]:
    course = db.get(Course, lesson.course_id)
    return course, level_label(course.level, ", ".join(course.series or []) or None)


class ExercisesIn(BaseModel):
    count: int = Field(default=5, ge=1, le=MAX_EXERCISES)
    types: list[str] = Field(default_factory=lambda: ["qcm"], max_length=len(TYPES))
    difficulty: int | None = Field(default=None, ge=1, le=3)
    instructions: str = Field(default="", max_length=500)
    source: str | None = Field(default=None, max_length=500_000)  # contenu de l'éditeur, même non enregistré


@router.post("/lessons/{lesson_id}/ai/exercises")
def ai_exercises(lesson_id: int, data: ExercisesIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Propose des questions en LaTeX educi, relues par la plateforme. Rien n'est enregistré : l'auteur les insère."""
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    _, label = _level(db, lesson)
    try:
        draft = generate_exercises(db, user, source=data.source or draft_source(db, lesson), level_label=label, count=data.count,
                                   types=data.types, difficulty=data.difficulty, instructions=data.instructions)
    except ProviderError as e:
        db.commit()  # la consommation d'un appel réussi mais inexploitable reste comptée
        raise HTTPException(status_code=422, detail=str(e))
    db.commit()
    return _out(draft)


@router.post("/lessons/{lesson_id}/ai/import-document")
async def ai_import_document(
    lesson_id: int,
    file: UploadFile | None = File(default=None),
    document_id: int | None = Form(default=None),
    user: User = Depends(staff),
    db: Session = Depends(get_db),
):
    """Convertit un PDF, un Word ou un texte (envoyé, ou déjà déposé dans les documents) en leçon LaTeX à relire."""
    lesson = require_edit(user, db.get(Lesson, lesson_id))
    if file is not None:
        ext = Path(file.filename or "").suffix.lower()
        if ext not in ALLOWED:
            raise HTTPException(status_code=422, detail="Formats acceptés : PDF, Word (.docx), texte (.txt, .md).")
        data = await file.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise HTTPException(status_code=413, detail="Fichier trop volumineux (20 Mo au plus).")
        if problem := real_document_type(ext, data):
            raise HTTPException(status_code=422, detail=f"Fichier refusé : {problem}.")
        title = Path(file.filename or "document").stem
    elif document_id is not None:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Seul l'administrateur utilise les documents déposés.")
        doc = db.get(Document, document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document introuvable.")
        try:
            data = file_bytes(doc)
        except OSError:
            raise HTTPException(status_code=404, detail="Fichier du document introuvable.")
        ext, title = Path(doc.filename).suffix.lower(), doc.title
    else:
        raise HTTPException(status_code=422, detail="Envoie un fichier ou choisis un document.")
    try:
        pages = extract_pages(data, ext)
    except ExtractionError as e:
        raise HTTPException(status_code=422, detail=str(e))
    text = "\n\n".join(f"[page {p}]\n{t}" if p else t for p, t in pages)

    course, label = _level(db, lesson)
    subject = db.get(Subject, course.subject_id)
    meta = {"matiere": subject.name if subject else "", "niveau": LEVELS.get(course.level, course.level),
            "serie": ", ".join(course.series or []), "chapitre": course.title, "lecon": lesson.title}
    try:
        draft = document_to_lesson(db, user, text=text, title=title, meta=meta)
    except ProviderError as e:
        db.commit()
        raise HTTPException(status_code=422, detail=str(e))
    db.commit()
    return _out(draft)
