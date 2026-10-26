"""Banque d'exercices (enseignants, administrateur) et indices progressifs (élèves)."""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS
from app.core.deps import require_roles
from app.db.session import get_db
from app.models import Course, Exercise, HintUse, Lesson, Subject, User
from app.services.access import exercise_in_open_exam
from app.services.ai_providers import ProviderError
from app.services.grading import KIND_LABELS, KINDS, solution
from app.services.hints import SERVED, generate, generate_batch, served_hints
from app.services.lessons import can_edit, visible_version

router = APIRouter(tags=["banque d'exercices"])
staff = require_roles("teacher", "admin")


def _exercise_out(e: Exercise, lesson: Lesson, course: Course, subject_name: str, user: User) -> dict:
    return {
        "id": e.id,
        "uid": e.latex_key,
        "group_uid": e.group_uid,  # exercice qui la contient : pour choisir l'exercice entier
        "kind": e.kind,
        "kind_label": KIND_LABELS.get(e.kind, e.kind),
        "question": e.question,
        "choices": e.choices,
        "unit": (e.answer or {}).get("unit", "") if e.kind == "numerique" else "",
        "difficulty": e.difficulty,
        "explanation": e.explanation,
        "solution": solution(e),
        "hints": e.hints or [],
        "hints_status": e.hints_status,
        "hint_drafts": e.hint_drafts,
        "hints_model": e.hints_model,
        "lesson": {"id": lesson.id, "title": lesson.title, "library": lesson.owner_id is None},
        "chapter": {"id": course.id, "title": course.title},
        "subject_name": subject_name,
        "level": course.level,
        "level_label": LEVELS.get(course.level, course.level),
        "series": course.series or [],
        "editable": can_edit(user, lesson),
    }


@router.get("/bank/exercises")
def bank(
    subject_id: int | None = None, level: str | None = None, serie: str | None = None, course_id: int | None = None,
    lesson_id: int | None = None, kind: str | None = None, difficulty: int | None = None, hints_status: str | None = None,
    q: str | None = None, limit: int = 200,
    user: User = Depends(staff), db: Session = Depends(get_db),
):
    """Exercices de la bibliothèque (leçons validées) et des leçons personnelles de l'enseignant."""
    if user.role == "teacher":
        subject_id = user.subject_id  # un enseignant travaille dans sa seule matière
    query = (
        select(Exercise, Lesson, Course)
        .join(Lesson, Lesson.id == Exercise.lesson_id)
        .join(Course, Course.id == Exercise.course_id)
        .where(Exercise.archived.is_(False), Lesson.status != "archived")
        .order_by(Course.level, Course.position, Course.title, Lesson.position, Exercise.id)
    )
    if user.role == "teacher":
        query = query.where(((Lesson.owner_id.is_(None)) & (Lesson.status == "validated")) | (Lesson.owner_id == user.id))
    if subject_id:
        query = query.where(Course.subject_id == subject_id)
    if level:
        query = query.where(Course.level == level)
    if course_id:
        query = query.where(Course.id == course_id)
    if lesson_id:
        query = query.where(Lesson.id == lesson_id)
    if kind in KINDS:
        query = query.where(Exercise.kind == kind)
    if difficulty:
        query = query.where(Exercise.difficulty == difficulty)
    if hints_status == "missing":
        query = query.where(Exercise.hints_status.in_(("none", "to_review")))
    elif hints_status:
        query = query.where(Exercise.hints_status == hints_status)
    if q:
        query = query.where(func.lower(Exercise.question).like(f"%{q.lower()}%"))
    subjects = {s.id: s.name for s in db.scalars(select(Subject))}
    rows = [(e, l, c) for e, l, c in db.execute(query.limit(min(limit, 500))) if not serie or not c.series or serie in c.series]
    return [_exercise_out(e, l, c, subjects.get(c.subject_id, ""), user) for e, l, c in rows]


def _editable_exercise(db: Session, user: User, exercise_id: int) -> Exercise:
    ex = db.get(Exercise, exercise_id)
    if ex is None or ex.archived:
        raise HTTPException(status_code=404, detail="Exercice introuvable.")
    if not can_edit(user, db.get(Lesson, ex.lesson_id)):
        raise HTTPException(status_code=403, detail="Seul l'auteur de la leçon (ou un administrateur) gère ses indices.")
    return ex


@router.post("/exercises/{exercise_id}/hints/generate")
def generate_hints(exercise_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    ex = _editable_exercise(db, user, exercise_id)
    try:
        drafts = generate(db, ex)
    except ProviderError as e:
        raise HTTPException(status_code=502, detail=str(e))
    db.commit()
    return {"id": ex.id, "hints_status": ex.hints_status, "hint_drafts": drafts, "hints_model": ex.hints_model}


class BatchIn(BaseModel):
    exercise_ids: list[int] = Field(min_length=1, max_length=100)
    force: bool = False  # régénérer même si des indices validés existent


@router.post("/bank/hints/generate", status_code=202)
def generate_hints_batch(data: BatchIn, background: BackgroundTasks, user: User = Depends(staff), db: Session = Depends(get_db)):
    ids = []
    for ex in db.scalars(select(Exercise).where(Exercise.id.in_(data.exercise_ids), Exercise.archived.is_(False))):
        if can_edit(user, db.get(Lesson, ex.lesson_id)) and (data.force or ex.hints_status not in SERVED):
            ids.append(ex.id)
    if ids:
        background.add_task(generate_batch, ids)
    return {"queued": len(ids), "skipped": len(data.exercise_ids) - len(ids)}


class HintsIn(BaseModel):
    hints: list[str] = Field(min_length=1, max_length=3)


@router.put("/exercises/{exercise_id}/hints")
def validate_hints(exercise_id: int, data: HintsIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Valide (après relecture et éventuelle correction) : les indices sont alors servis aux élèves, sans IA."""
    ex = _editable_exercise(db, user, exercise_id)
    hints = [h.strip()[:500] for h in data.hints if h.strip()]
    if not hints:
        raise HTTPException(status_code=422, detail="Au moins un indice non vide.")
    ex.hints, ex.hints_status, ex.hint_drafts = hints, "validated", None
    db.commit()
    return {"id": ex.id, "hints": ex.hints, "hints_status": ex.hints_status}


@router.post("/exercises/{exercise_id}/hints/reject")
def reject_hints(exercise_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    ex = _editable_exercise(db, user, exercise_id)
    ex.hint_drafts = None
    if ex.hints_status == "draft":
        ex.hints_status = "none"
    db.commit()
    return {"id": ex.id, "hints_status": ex.hints_status}


@router.get("/exercises/{exercise_id}/hints")
def get_hints(exercise_id: int, level: int = 1, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    """Indices validés jusqu'au niveau demandé. Aucun appel à l'IA : ils sont lus en base."""
    ex = db.get(Exercise, exercise_id)
    if ex is None or ex.archived:
        raise HTTPException(status_code=404, detail="Exercice introuvable.")
    visible_version(db, student, db.get(Lesson, ex.lesson_id))  # 404 si la leçon n'est pas accessible
    if exercise_in_open_exam(db, student.id, ex.id, for_hints=True):
        raise HTTPException(status_code=409, detail="Pas d'indice pendant cette évaluation.")
    hints = served_hints(ex)
    level = max(1, min(level, len(hints) or 1))
    used = set(db.scalars(select(HintUse.level).where(HintUse.student_id == student.id, HintUse.exercise_id == ex.id)))
    for n in range(1, min(level, len(hints)) + 1):
        if n not in used:
            db.add(HintUse(student_id=student.id, exercise_id=ex.id, level=n))
    db.commit()
    return {"hints": hints[:level], "available": len(hints)}
