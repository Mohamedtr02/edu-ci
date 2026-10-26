from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS
from app.core.deps import get_current_user, require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import Attempt, Course, Exercise, LatexBuild, Lesson, LessonVersion, SelfAssessment, Subject, User
from app.services.access import exercise_in_open_exam
from app.services.grading import grade, presented_choices, solution
from app.services.hints import served_hints
from app.services.latex_build import compiler_enabled, request_build, run_build
from app.services.latex_lesson import iter_blocks
from app.services.lessons import count_lessons, library_lesson_filter, shared_correction, unlocked_corrections, visible_version

router = APIRouter(tags=["catalogue"])


def _course_out(db: Session, c: Course) -> dict:
    subject = db.get(Subject, c.subject_id)
    return {
        "id": c.id,
        "title": c.title,
        "description": c.description,
        "level": c.level,
        "series": c.series or [],
        "level_label": LEVELS.get(c.level, c.level) + (f" ({', '.join(c.series)})" if c.series else ""),
        "subject_id": c.subject_id,
        "subject_name": subject.name if subject else "",
        "version": c.version,
        "validated": c.validated,
        "author_id": c.author_id,
        "lesson_count": count_lessons(db, c.id),
        "exercise_count": db.scalar(select(func.count(Exercise.id)).where(Exercise.course_id == c.id, Exercise.archived.is_(False))),
    }


@router.get("/subjects")
def subjects(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [{"id": s.id, "code": s.code, "name": s.name} for s in db.scalars(select(Subject).order_by(Subject.name))]


@router.get("/courses")
def list_courses(
    level: str | None = None,
    subject_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = select(Course).where(Course.published.is_(True)).order_by(Course.subject_id, Course.position, Course.title)
    if level:
        q = q.where(Course.level == level)
    if subject_id:
        q = q.where(Course.subject_id == subject_id)
    courses = list(db.scalars(q))
    if user.role == "student" and user.serie:  # chapitres de sa série (ou communs à toutes les séries)
        courses = [c for c in courses if not c.series or user.serie in c.series]
    return [_course_out(db, c) for c in courses]


@router.get("/courses/{course_id}")
def get_course(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = db.get(Course, course_id)
    if course is None or (not course.published and user.role not in ("teacher", "admin")):
        raise HTTPException(status_code=404, detail="Cours introuvable.")
    lessons = db.scalars(
        select(Lesson).where(Lesson.course_id == course_id, library_lesson_filter()).order_by(Lesson.position, Lesson.id)
    ).all()
    return {
        **_course_out(db, course),
        "lessons": [
            {
                "id": l.id,
                "title": l.title,
                "position": l.position,
                "exercise_count": db.scalar(select(func.count(Exercise.id)).where(Exercise.lesson_id == l.id, Exercise.archived.is_(False))),
            }
            for l in lessons
        ],
    }


@router.get("/lessons/{lesson_id}")
def get_lesson(lesson_id: int, background: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.api.v1.library import lesson_view  # import local : évite une dépendance circulaire

    lesson = db.get(Lesson, lesson_id)
    course = db.get(Course, lesson.course_id) if lesson else None
    if lesson is None or course is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    version = visible_version(db, user, lesson)  # 404 si l'utilisateur n'y a pas accès
    if version is None and lesson.owner_id is None and not course.published and user.role not in ("teacher", "admin"):
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    # Navigation entre les leçons publiques du chapitre (une copie personnelle n'a pas de voisines).
    siblings = db.scalars(select(Lesson).where(Lesson.course_id == course.id, library_lesson_filter()).order_by(Lesson.position, Lesson.id)).all()
    ids = [s.id for s in siblings]
    i = ids.index(lesson.id) if lesson.id in ids else -1
    exq = select(Exercise).where(Exercise.lesson_id == lesson.id, Exercise.archived.is_(False)).order_by(Exercise.id)
    if version is not None:  # les QCM d'une leçon LaTeX sont affichés dans son contenu
        exq = exq.where(Exercise.latex_key.is_(None))
    exercises = db.scalars(exq).all()
    staff = user.role in ("teacher", "admin")
    out_ex = []
    for e in exercises:
        item = {
            "id": e.id,
            "question": e.question,
            "choices": presented_choices(e),
            "difficulty": e.difficulty,
            "kind": e.kind,
            "hint_count": len(served_hints(e)),
        }
        if staff:
            item.update(correct_index=e.correct_index, explanation=e.explanation, hints=e.hints)
        elif user.role == "student":
            last = db.scalar(
                select(Attempt).where(Attempt.student_id == user.id, Attempt.exercise_id == e.id).order_by(Attempt.id.desc()).limit(1)
            )
            item["last_attempt"] = (
                {"chosen_index": last.chosen_index, "is_correct": last.is_correct} if last else None
            )
        out_ex.append(item)
    out = {
        "id": lesson.id,
        "title": lesson.title,
        "content": lesson.content,
        "format": "text",
        "course": {"id": course.id, "title": course.title, "validated": course.validated or lesson.owner_id is not None, "level": course.level},
        "prev_lesson_id": ids[i - 1] if i > 0 else None,
        "next_lesson_id": ids[i + 1] if 0 <= i < len(ids) - 1 else None,
        "exercises": out_ex,
    }
    if version is not None:
        if compiler_enabled() and db.scalar(select(LatexBuild.id).where(LatexBuild.lesson_id == lesson.id, LatexBuild.source_hash == version.source_hash)) is None:
            # Compilation absente (version ancienne, ou supprimée après une mise à jour du lecteur) : on la refait.
            build = request_build(db, lesson.id, version.source_latex, version.assets or {})
            db.commit()
            if build.status == "pending":
                background.add_task(run_build, build.id, version.source_latex, version.assets or {})
        out.update(lesson_view(db, user, lesson, version))
    return out


class AttemptIn(BaseModel):
    chosen_index: int | None = Field(default=None, ge=0, le=10)  # QCM (compatibilité)
    # Tous types : index (qcm, vrai_faux), liste d'index (qcm_multi), nombre ou texte (numerique, courte)
    response: list[int] | int | float | str | None = None


@router.post("/exercises/{exercise_id}/attempt")
def attempt_exercise(
    exercise_id: int,
    data: AttemptIn,
    student: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
):
    exercise = db.get(Exercise, exercise_id)
    course = db.get(Course, exercise.course_id) if exercise else None
    if exercise is None or course is None or exercise.archived or not (course.published or db.get(Lesson, exercise.lesson_id).owner_id):
        raise HTTPException(status_code=404, detail="Exercice introuvable.")
    if exercise_in_open_exam(db, student.id, exercise.id):
        # sinon la correction renvoyée ici donnerait les réponses de l'examen blanc en cours
        raise HTTPException(status_code=409, detail="Cette question fait partie de ton examen blanc en cours : réponds-y dans l'examen.")
    response = data.response if data.response is not None else data.chosen_index
    if isinstance(response, float) and response.is_integer() and exercise.kind in ("qcm", "vrai_faux"):
        response = int(response)
    result = grade(exercise, response)
    if not result.valid:
        raise HTTPException(status_code=422, detail="Choix invalide." if exercise.kind in ("qcm", "vrai_faux", "qcm_multi") else "Réponse invalide.")
    db.add(Attempt(
        student_id=student.id, exercise_id=exercise.id, response=response, score=result.score, is_correct=result.is_correct,
        chosen_index=response if exercise.kind in ("qcm", "vrai_faux") else None,
    ))
    db.commit()
    shared = shared_correction(db, exercise)
    unlocked = False
    if shared is not None:
        version = db.get(LessonVersion, db.get(Lesson, exercise.lesson_id).current_version_id)
        unlocked = shared in unlocked_corrections(db, student.id, exercise.lesson_id, version.blocks)
    return {
        "is_correct": result.is_correct, "score": result.score, "kind": exercise.kind, **solution(exercise),
        # Correction détaillée commune à plusieurs questions : affichée sous l'exercice, une fois toutes traitées.
        "explanation": exercise.explanation if shared is None else "",
        "correction_unlocked": shared if unlocked else None,
    }


# --- Création de contenu (enseignant / administrateur) ---------------------------------------


class CourseIn(BaseModel):
    subject_id: int
    level: str
    title: str = Field(min_length=3, max_length=160)
    description: str = ""


class LessonIn(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    content: str = Field(min_length=1)
    position: int = 0


class ExerciseIn(BaseModel):
    question: str = Field(min_length=3)
    choices: list[str] = Field(min_length=2, max_length=6)
    correct_index: int = Field(ge=0)
    explanation: str = ""
    hints: list[str] = Field(default_factory=list, max_length=5)
    difficulty: int = Field(default=1, ge=1, le=3)


def _own_course(db: Session, user: User, course_id: int) -> Course:
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="Cours introuvable.")
    if user.role != "admin" and course.author_id != user.id:
        raise HTTPException(status_code=403, detail="Tu ne peux modifier que tes propres cours.")
    return course


@router.post("/courses", status_code=201)
def create_course(data: CourseIn, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    if data.level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    if db.get(Subject, data.subject_id) is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    if user.role == "teacher" and data.subject_id != user.subject_id:
        raise HTTPException(status_code=403, detail="Un enseignant ne crée des cours que dans sa matière.")
    course = Course(**data.model_dump(), author_id=user.id, validated=user.role == "admin")
    db.add(course)
    db.commit()
    return _course_out(db, course)


@router.post("/courses/{course_id}/lessons", status_code=201)
def create_lesson(course_id: int, data: LessonIn, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    course = _own_course(db, user, course_id)
    lesson = Lesson(course_id=course.id, **data.model_dump())
    db.add(lesson)
    course.version += 1
    db.commit()
    return {"id": lesson.id}


@router.post("/lessons/{lesson_id}/exercises", status_code=201)
def create_exercise(lesson_id: int, data: ExerciseIn, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    lesson = db.get(Lesson, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    course = _own_course(db, user, lesson.course_id)
    if data.correct_index >= len(data.choices):
        raise HTTPException(status_code=422, detail="L'index de la bonne réponse est hors des choix.")
    exercise = Exercise(lesson_id=lesson.id, course_id=course.id, hints_status="validated" if data.hints else "none", **data.model_dump())
    db.add(exercise)
    db.commit()
    return {"id": exercise.id}


class CoursePatch(BaseModel):
    published: bool | None = None
    validated: bool | None = None


@router.patch("/courses/{course_id}")
def patch_course(course_id: int, data: CoursePatch, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    course = _own_course(db, user, course_id)
    if data.validated is not None:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Seul un administrateur valide un cours.")
        course.validated = data.validated
    if data.published is not None:
        course.published = data.published
    db.commit()
    return _course_out(db, course)


# --- Auto-évaluation guidée des démonstrations ---------------------------------------------------------


def _self_check_target(db: Session, student: User, lesson_id: int, uid: str) -> tuple[Lesson, dict]:
    lesson = db.get(Lesson, lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    version = visible_version(db, student, lesson)  # 404 si l'élève n'y a pas accès
    for _, b in iter_blocks(version.blocks if version else []):
        if b["type"] == "sousquestion" and b["uid"] == uid and b["format"] == "autoeval":
            return lesson, b
    raise HTTPException(status_code=404, detail="Question à auto-évaluer introuvable.")


def self_check_out(row: SelfAssessment | None, block: dict) -> dict:
    """Ce que l'élève voit de son auto-évaluation : réponse attendue et critères seulement une fois révélés."""
    if row is None:
        return {"revealed": False, "total": len(block.get("criteria") or [])}
    return {"revealed": True, "answer": block.get("answer"), "criteria": block.get("criteria") or [], "total": row.total,
            "checked": row.checked, "submitted": row.submitted_at is not None}


@router.post("/lessons/{lesson_id}/self-check/{uid}/reveal")
def reveal_self_check(lesson_id: int, uid: str, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    """L'élève a rédigé sa réponse sur son cahier : il voit la réponse attendue et les critères pour s'évaluer."""
    lesson, block = _self_check_target(db, student, lesson_id, uid)
    row = db.scalar(select(SelfAssessment).where(SelfAssessment.student_id == student.id, SelfAssessment.lesson_id == lesson.id, SelfAssessment.uid == uid))
    if row is None:
        row = SelfAssessment(student_id=student.id, lesson_id=lesson.id, uid=uid, total=len(block.get("criteria") or []))
        db.add(row)
        db.commit()
    return self_check_out(row, block)


class SelfCheckIn(BaseModel):
    checked: list[int] = Field(default_factory=list, max_length=50)


@router.put("/lessons/{lesson_id}/self-check/{uid}")
def save_self_check(lesson_id: int, uid: str, data: SelfCheckIn, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    lesson, block = _self_check_target(db, student, lesson_id, uid)
    row = db.scalar(select(SelfAssessment).where(SelfAssessment.student_id == student.id, SelfAssessment.lesson_id == lesson.id, SelfAssessment.uid == uid))
    if row is None:
        raise HTTPException(status_code=409, detail="Affiche d'abord la réponse attendue pour t'évaluer.")
    total = len(block.get("criteria") or [])
    if any(i < 0 or i >= total for i in data.checked):
        raise HTTPException(status_code=422, detail="Critère inconnu.")
    row.checked, row.total, row.submitted_at = sorted(set(data.checked)), total, utcnow()
    db.commit()
    return self_check_out(row, block)
