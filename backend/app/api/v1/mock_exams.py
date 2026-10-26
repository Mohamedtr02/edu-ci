"""Évaluations (examens blancs, interrogations, devoirs, évaluations de chapitre, entraînements).

Les questions sont figées à la création ; la correction est automatique et déterministe (services/grading.py).
Notes et corrections ne sont montrées à l'élève qu'au moment choisi par l'enseignant.
"""
import random

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles
from app.core.time import NaiveDT, utcnow
from app.db.session import get_db
from app.models import (
    Attempt,
    ClassMembership,
    Course,
    Exercise,
    LatexBuild,
    Lesson,
    LessonVersion,
    MockExam,
    MockExamAttempt,
    MockExamQuestion,
    SchoolClass,
    Subject,
    User,
)
from app.services.access import EXAM_GRACE_SECONDS, accepted_parent_ids, can_view_student, class_student_ids, teacher_subject_in_class
from app.services.evaluations import (
    CORRECTIONS_VISIBILITY,
    KINDS,
    RESULTS_VISIBILITY,
    corrections_visible,
    deadline,
    frozen,
    results_visible,
    exercise_context,
    snapshot_of,
    state,
)
from app.services.exam_pdf import VARIANTS, exam_latex
from app.services.grading import grade, presented_choices, solution
from app.services.latex_lesson import iter_blocks
from app.services.latex_build import build_out, request_build, run_build
from app.services.notifications import notify

router = APIRouter(tags=["évaluations"])


class Settings(BaseModel):
    """Paramètres modifiables d'une évaluation."""

    title: str | None = Field(default=None, max_length=160)
    opens_at: NaiveDT | None = None
    closes_at: NaiveDT | None = None
    max_attempts: int | None = Field(default=None, ge=0, le=20)  # 0 = illimité
    results_visibility: str | None = Field(default=None, pattern="^(" + "|".join(RESULTS_VISIBILITY) + ")$")
    corrections_visibility: str | None = Field(default=None, pattern="^(" + "|".join(CORRECTIONS_VISIBILITY) + ")$")
    hints_allowed: bool | None = None

    @model_validator(mode="after")
    def check_window(self):
        if self.opens_at and self.closes_at and self.closes_at <= self.opens_at:
            raise ValueError("La date de fermeture doit être après la date d'ouverture.")
        return self


class MockExamIn(Settings):
    subject_id: int
    kind: str = Field(default="examen_blanc", pattern="^(" + "|".join(KINDS) + ")$")
    duration_minutes: int = Field(default=30, ge=5, le=240)
    n_questions: int = Field(default=10, ge=1, le=40)
    course_ids: list[int] | None = None
    difficulty: int | None = Field(default=None, ge=1, le=3)
    exercise_ids: list[int] | None = None  # enseignant : sélection manuelle (banque d'exercices)
    class_id: int | None = None  # enseignant : attribution à une classe
    points: float = Field(default=1, gt=0, le=100)  # barème par défaut de chaque question


class SubmitIn(BaseModel):
    # exercise_id -> réponse : index, liste d'index, nombre ou texte selon le type de question
    answers: dict[str, list[int] | int | float | str]


def _is_staff(user: User, exam: MockExam) -> bool:
    return user.role == "admin" or (exam.creator_id == user.id and user.role == "teacher")


def _can_access_exam(db: Session, user: User, exam: MockExam) -> bool:
    if exam.creator_id == user.id or user.role == "admin":
        return True
    if user.role == "student" and exam.class_id:
        return bool(db.scalar(select(ClassMembership.id).where(ClassMembership.class_id == exam.class_id, ClassMembership.student_id == user.id)))
    return False


def _rows(db: Session, exam: MockExam):
    return db.execute(
        select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id)
        .where(MockExamQuestion.exam_id == exam.id).order_by(MockExamQuestion.position)
    ).all()


def _attempts_used(db: Session, exam: MockExam, student_id: int) -> int:
    return db.scalar(select(func.count(MockExamAttempt.id)).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.student_id == student_id))


def _settings_out(exam: MockExam) -> dict:
    return {
        "kind": exam.kind, "kind_label": KINDS.get(exam.kind, exam.kind),
        "opens_at": exam.opens_at.isoformat() if exam.opens_at else None,
        "closes_at": exam.closes_at.isoformat() if exam.closes_at else None,
        "state": state(exam), "max_attempts": exam.max_attempts, "results_visibility": exam.results_visibility,
        "corrections_visibility": exam.corrections_visibility, "results_released": exam.results_released, "hints_allowed": exam.hints_allowed,
    }


def in_lesson_order(db: Session, exercises: list[Exercise]) -> list[Exercise]:
    """Questions d'un même exercice regroupées, dans l'ordre de la leçon (a, b, c…)."""
    positions: dict[int, dict[str, int]] = {}
    for lesson_id in {e.lesson_id for e in exercises}:
        lesson = db.get(Lesson, lesson_id)
        version = db.get(LessonVersion, lesson.current_version_id) if lesson and lesson.current_version_id else None
        positions[lesson_id] = {b["key"]: k for k, (_, b) in enumerate(iter_blocks(version.blocks if version else [])) if b.get("key")}
    first = {}
    for e in exercises:  # rang du premier choix de chaque leçon : l'ordre des leçons choisi est conservé
        first.setdefault(e.lesson_id, len(first))
    return sorted(exercises, key=lambda e: (first[e.lesson_id], positions[e.lesson_id].get(e.latex_key or "", 10**6), e.id))


def context_out(db: Session, q, cache: dict) -> dict | None:
    """Contexte d'exercice d'une question figée, avec la compilation qui fournit ses figures (si elle existe encore)."""
    ctx = getattr(q, "context", None)
    if not ctx:
        return None
    key = (ctx["lesson_id"], ctx["source_hash"])
    if key not in cache:
        build = db.scalar(select(LatexBuild).where(LatexBuild.lesson_id == key[0], LatexBuild.source_hash == key[1], LatexBuild.status == "ready"))
        cache[key] = {"id": build.id, "figures": [f is not None for f in (build.figures or [])]} if build else None
    return {"exercise": ctx["exercise"], "statement": ctx["statement"], "subquestion": ctx["subquestion"], "build": cache[key]}


def _exam_out(db: Session, exam: MockExam, *, user: User, with_answers: bool = False) -> dict:
    subject = db.get(Subject, exam.subject_id)
    questions = []
    builds: dict = {}
    for mq, ex in _rows(db, exam):
        q = frozen(mq, ex)
        item = {
            "exercise_id": mq.exercise_id, "position": mq.position, "kind": q.kind, "question": q.question, "choices": presented_choices(q),
            "context": context_out(db, q, builds),
            "unit": (q.answer or {}).get("unit", "") if q.kind == "numerique" else "", "points": mq.points,
        }
        if with_answers:
            item.update(explanation=q.explanation, lesson_title=q.lesson_title, **solution(q))
        questions.append(item)
    out = {
        "id": exam.id, "title": exam.title, "subject_id": exam.subject_id, "subject_name": subject.name if subject else "",
        "level": exam.level, "duration_minutes": exam.duration_minutes, "class_id": exam.class_id, "by_teacher": exam.class_id is not None,
        "question_count": len(questions), "max_score": sum(q["points"] for q in questions), "questions": questions, **_settings_out(exam),
    }
    if user.role == "student":
        used = _attempts_used(db, exam, user.id)
        out["attempts_used"] = used
        out["attempts_left"] = None if exam.max_attempts == 0 else max(0, exam.max_attempts - used)
    return out


def _pool(db: Session, user: User, subject_id: int, level: str, data: MockExamIn) -> list[Exercise]:
    q = (
        select(Exercise).join(Course, Course.id == Exercise.course_id).join(Lesson, Lesson.id == Exercise.lesson_id)
        .where(Course.subject_id == subject_id, Course.level == level, Exercise.archived.is_(False), Lesson.status != "archived")
    )
    library = (Lesson.owner_id.is_(None)) & (Lesson.status == "validated") & (Course.published.is_(True))
    # L'enseignant peut aussi évaluer avec les questions de ses propres leçons.
    q = q.where(library | (Lesson.owner_id == user.id)) if user.role == "teacher" else q.where(library)
    if data.course_ids:
        q = q.where(Course.id.in_(data.course_ids))
    if data.difficulty:
        q = q.where(Exercise.difficulty == data.difficulty)
    if data.exercise_ids:
        q = q.where(Exercise.id.in_(data.exercise_ids))
    return list(db.scalars(q))


@router.post("/mock-exams", status_code=201)
def create_mock_exam(data: MockExamIn, user: User = Depends(require_roles("student", "teacher")), db: Session = Depends(get_db)):
    subject = db.get(Subject, data.subject_id)
    if subject is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    klass = None
    if user.role == "teacher":
        if not data.class_id:
            raise HTTPException(status_code=422, detail="Choisis la classe qui passera l'évaluation.")
        klass = db.get(SchoolClass, data.class_id)
        my_subject = teacher_subject_in_class(db, user.id, data.class_id) if klass else None
        if klass is None or my_subject is None:
            raise HTTPException(status_code=404, detail="Classe introuvable.")
        if my_subject != subject.id:
            raise HTTPException(status_code=422, detail="Tu ne peux créer une évaluation que dans ta matière.")
        level = klass.level
        if data.closes_at and data.closes_at <= utcnow():
            raise HTTPException(status_code=422, detail="La date de fermeture doit être dans le futur.")
    else:
        if data.class_id or data.exercise_ids:
            raise HTTPException(status_code=403, detail="Seul un enseignant peut attribuer une évaluation à une classe.")
        if not user.level:
            raise HTTPException(status_code=422, detail="Renseigne ton niveau dans ton profil.")
        level = user.level

    pool = _pool(db, user, subject.id, level, data)
    if not pool:
        raise HTTPException(status_code=422, detail="Aucun exercice ne correspond à ces critères. Élargis les chapitres ou la difficulté.")
    chosen = pool if data.exercise_ids else random.sample(pool, min(data.n_questions, len(pool)))
    training = data.kind == "entrainement" or user.role == "student"
    exam = MockExam(
        creator_id=user.id, subject_id=subject.id, class_id=klass.id if klass else None, level=level, kind=data.kind,
        title=(data.title or f"{KINDS[data.kind]} — {subject.name}").strip(), duration_minutes=data.duration_minutes,
        opens_at=data.opens_at if klass else None, closes_at=data.closes_at if klass else None,
        max_attempts=data.max_attempts if data.max_attempts is not None and klass else (0 if training else 1),
        results_visibility=(data.results_visibility or "immediate") if klass else "immediate",
        corrections_visibility=(data.corrections_visibility or "immediate") if klass else "immediate",
        hints_allowed=data.hints_allowed if data.hints_allowed is not None else data.kind == "entrainement",
        course_ids=data.course_ids,
    )
    db.add(exam)
    db.flush()
    titles = dict(db.execute(select(Lesson.id, Lesson.title).where(Lesson.id.in_({e.lesson_id for e in chosen}))).all())
    for i, ex in enumerate(in_lesson_order(db, chosen), start=1):
        db.add(MockExamQuestion(exam_id=exam.id, exercise_id=ex.id, position=i, points=data.points,
                                snapshot=snapshot_of(ex, titles.get(ex.lesson_id, ""), exercise_context(db, ex))))
    if klass:
        when = f" Ouverture le {exam.opens_at:%d/%m à %H:%M}." if exam.opens_at and exam.opens_at > utcnow() else ""
        until = f" À rendre avant le {exam.closes_at:%d/%m à %H:%M}." if exam.closes_at else ""
        notify(db, class_student_ids(db, klass.id), f"{KINDS[exam.kind]} : {exam.title}",
               f"{len(chosen)} questions, {exam.duration_minutes} min.{when}{until}", link=f"/mock-exams/{exam.id}")
    db.commit()
    return _exam_out(db, exam, user=user, with_answers=user.role == "teacher")


@router.get("/mock-exams")
def list_mock_exams(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "student":
        class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == user.id)))
        q = select(MockExam).where((MockExam.creator_id == user.id) | (MockExam.class_id.in_(class_ids or [0])))
    elif user.role == "teacher":
        q = select(MockExam).where(MockExam.creator_id == user.id)
    elif user.role == "admin":
        q = select(MockExam)
    else:
        return []
    out = []
    for e in db.scalars(q.order_by(MockExam.id.desc())):
        item = _exam_out(db, e, user=user)
        item.pop("questions")
        if user.role == "student":
            last = db.scalars(
                select(MockExamAttempt).where(MockExamAttempt.exam_id == e.id, MockExamAttempt.student_id == user.id, MockExamAttempt.submitted_at.is_not(None))
                .order_by(MockExamAttempt.id.desc())
            ).first()
            visible = last is not None and results_visible(e)
            item["last_result"] = {"attempt_id": last.id, "score": last.score if visible else None, "max_score": last.max_score, "visible": visible} if last else None
        out.append(item)
    return out


@router.get("/mock-exams/{exam_id}")
def get_mock_exam(exam_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or not _can_access_exam(db, user, exam):
        raise HTTPException(status_code=404, detail="Évaluation introuvable.")
    staff = _is_staff(user, exam)
    out = _exam_out(db, exam, user=user, with_answers=staff)
    if user.role == "student" and state(exam) == "a_venir":
        out["questions"] = []  # le sujet n'est pas dévoilé avant l'ouverture
    return out


def _creator_exam(db: Session, user: User, exam_id: int) -> MockExam:
    exam = db.get(MockExam, exam_id)
    if exam is None or not _is_staff(user, exam) or exam.class_id is None:
        raise HTTPException(status_code=404, detail="Évaluation introuvable.")
    return exam


@router.patch("/mock-exams/{exam_id}")
def update_settings(exam_id: int, data: Settings, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Dates, tentatives, visibilité, indices. Les questions, elles, restent figées."""
    exam = _creator_exam(db, user, exam_id)
    fields = data.model_dump(exclude_unset=True)
    opens = fields.get("opens_at", exam.opens_at)
    closes = fields.get("closes_at", exam.closes_at)
    if opens and closes and closes <= opens:
        raise HTTPException(status_code=422, detail="La date de fermeture doit être après la date d'ouverture.")
    for k, v in fields.items():
        if k == "title" and not (v or "").strip():
            continue
        setattr(exam, k, v.strip() if isinstance(v, str) and k == "title" else v)
    db.commit()
    return _exam_out(db, exam, user=user, with_answers=True)


class PointsIn(BaseModel):
    points: dict[str, float]  # exercise_id -> points


@router.put("/mock-exams/{exam_id}/points")
def set_points(exam_id: int, data: PointsIn, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Barème par question, modifiable tant qu'aucune copie n'a été rendue (les notes restent cohérentes)."""
    exam = _creator_exam(db, user, exam_id)
    if db.scalar(select(MockExamAttempt.id).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.submitted_at.is_not(None)).limit(1)):
        raise HTTPException(status_code=409, detail="Des copies ont déjà été rendues : le barème ne peut plus changer.")
    for mq in db.scalars(select(MockExamQuestion).where(MockExamQuestion.exam_id == exam.id)):
        value = data.points.get(str(mq.exercise_id))
        if value is not None:
            if not 0 < value <= 100:
                raise HTTPException(status_code=422, detail="Chaque question vaut entre 0 et 100 points.")
            mq.points = round(float(value), 2)
    db.commit()
    return _exam_out(db, exam, user=user, with_answers=True)


@router.post("/mock-exams/{exam_id}/pdf")
def exam_pdf(exam_id: int, background: BackgroundTasks, variant: str = "sujet", user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Sujet à imprimer ou corrigé, compilé en PDF (même service isolé que les leçons). Suivre l'état via /builds/{id}."""
    if variant not in VARIANTS:
        raise HTTPException(status_code=422, detail="Choisis « sujet » ou « corrige ».")
    exam = _creator_exam(db, user, exam_id)
    src, assets = exam_latex(db, exam, variant)
    build = request_build(db, None, src, assets, exam_id=exam.id)
    db.commit()
    if build.status == "pending":
        background.add_task(run_build, build.id, src, assets)
    return build_out(build)


@router.post("/mock-exams/{exam_id}/release")
def release_results(exam_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Publie les notes (visibilité « manuelle ») : élèves et parents sont prévenus."""
    exam = _creator_exam(db, user, exam_id)
    exam.results_released = True
    submitted = db.scalars(select(MockExamAttempt).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.submitted_at.is_not(None))).all()
    students = sorted({a.student_id for a in submitted})
    notify(db, students, f"Résultats disponibles : {exam.title}", "Ta note est disponible.", link="/mock-exams")
    for sid in students:
        best = max((a for a in submitted if a.student_id == sid), key=lambda a: a.score or 0)
        name = db.get(User, sid).full_name
        notify(db, accepted_parent_ids(db, sid), f"Résultat : {exam.title}", f"{name} a obtenu {best.score:g}/{best.max_score:g}.", link="/dashboard")
    db.commit()
    return {"id": exam.id, "results_released": True, "notified": len(students)}


@router.post("/mock-exams/{exam_id}/attempts", status_code=201)
def start_attempt(exam_id: int, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or not _can_access_exam(db, student, exam):
        raise HTTPException(status_code=404, detail="Évaluation introuvable.")
    attempt = db.scalar(
        select(MockExamAttempt).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.student_id == student.id, MockExamAttempt.submitted_at.is_(None))
    )
    if attempt is None:
        st = state(exam)
        if st == "a_venir":
            raise HTTPException(status_code=403, detail=f"Cette évaluation ouvre le {exam.opens_at:%d/%m/%Y à %H:%M}.")
        if st == "ferme":
            raise HTTPException(status_code=403, detail="Cette évaluation est fermée.")
        if exam.max_attempts and _attempts_used(db, exam, student.id) >= exam.max_attempts:
            raise HTTPException(status_code=403, detail="Tu as utilisé toutes tes tentatives pour cette évaluation.")
        attempt = MockExamAttempt(exam_id=exam.id, student_id=student.id)
        db.add(attempt)
        db.commit()
    return {
        "attempt_id": attempt.id,
        "started_at": attempt.started_at.isoformat(),
        "deadline": deadline(exam, attempt.started_at).isoformat(),
        "duration_minutes": exam.duration_minutes,
    }


def _review(db: Session, attempt: MockExamAttempt, viewer: User) -> dict:
    """Copie corrigée. Notes et corrections masquées tant que l'enseignant ne les a pas rendues visibles."""
    exam = db.get(MockExam, attempt.exam_id)
    staff = viewer.role in ("teacher", "admin")
    show_score = staff or results_visible(exam)
    show_corrections = staff or corrections_visible(exam)
    answers = attempt.answers or {}
    items = []
    builds: dict = {}
    wrong_lessons: dict[int, tuple[str, int]] = {}
    for mq, ex in _rows(db, exam):
        q = frozen(mq, ex)
        chosen = answers.get(str(mq.exercise_id))
        result = grade(q, chosen) if chosen is not None else None
        ok = bool(result and result.is_correct)
        item = {
            "exercise_id": mq.exercise_id, "kind": q.kind, "question": q.question, "choices": presented_choices(q), "points": mq.points,
            "context": context_out(db, q, builds),
            "unit": (q.answer or {}).get("unit", "") if q.kind == "numerique" else "",
            "chosen_index": chosen if q.kind in ("qcm", "vrai_faux") else None, "response": chosen,
        }
        if show_corrections:
            item.update(is_correct=ok, score=result.score if result else 0, explanation=q.explanation,
                        lesson_id=q.lesson_id, lesson_title=q.lesson_title, **solution(q))
            if not ok:
                title, n = wrong_lessons.get(q.lesson_id, (q.lesson_title, 0))
                wrong_lessons[q.lesson_id] = (title, n + 1)
        items.append(item)
    return {
        "attempt_id": attempt.id, "exam_id": exam.id, "title": exam.title, "student_id": attempt.student_id, "kind_label": KINDS.get(exam.kind, exam.kind),
        "results_visible": show_score, "corrections_visible": show_corrections,
        "results_visibility": exam.results_visibility, "closes_at": exam.closes_at.isoformat() if exam.closes_at else None,
        "score": attempt.score if show_score else None, "max_score": attempt.max_score, "overtime": attempt.overtime,
        "duration_seconds": attempt.duration_seconds,
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "questions": items,
        "to_review": [{"lesson_id": lid, "lesson_title": t, "errors": n} for lid, (t, n) in sorted(wrong_lessons.items(), key=lambda kv: -kv[1][1])],
    }


@router.post("/mock-attempts/{attempt_id}/submit")
def submit_attempt(attempt_id: int, data: SubmitIn, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    attempt = db.get(MockExamAttempt, attempt_id)
    if attempt is None or attempt.student_id != student.id:
        raise HTTPException(status_code=404, detail="Tentative introuvable.")
    if attempt.submitted_at is not None:
        raise HTTPException(status_code=409, detail="Cette tentative a déjà été rendue.")
    exam = db.get(MockExam, attempt.exam_id)
    now = utcnow()
    attempt.submitted_at = now
    attempt.duration_seconds = int((now - attempt.started_at).total_seconds())
    limit = deadline(exam, attempt.started_at)
    attempt.overtime = (now - limit).total_seconds() > EXAM_GRACE_SECONDS
    rows = _rows(db, exam)
    score = 0.0
    clean: dict = {}
    for mq, ex in rows:
        q = frozen(mq, ex)
        chosen = data.answers.get(str(mq.exercise_id))
        if isinstance(chosen, float) and chosen.is_integer() and q.kind in ("qcm", "vrai_faux"):
            chosen = int(chosen)
        result = grade(q, chosen) if chosen is not None else None
        if result is None or not result.valid:
            continue  # sans réponse ou réponse mal formée : 0 point
        clean[str(mq.exercise_id)] = chosen
        score += mq.points * result.score
        if not ex.archived and ex.kind == q.kind:  # progression : seulement si la question n'a pas changé de nature
            db.add(Attempt(
                student_id=student.id, exercise_id=ex.id, response=chosen, score=result.score, is_correct=result.is_correct,
                chosen_index=chosen if q.kind in ("qcm", "vrai_faux") else None,
            ))
    attempt.answers = clean
    score = round(score, 2)
    attempt.score = int(score) if float(score).is_integer() else score
    attempt.max_score = sum(mq.points for mq, _ in rows)
    if exam.class_id and results_visible(exam, now):
        notify(db, accepted_parent_ids(db, student.id), f"Résultat : {exam.title}", f"{student.full_name} a obtenu {attempt.score:g}/{attempt.max_score:g}.", link="/dashboard")
    db.commit()
    return _review(db, attempt, student)


@router.get("/mock-attempts/{attempt_id}")
def get_attempt(attempt_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    attempt = db.get(MockExamAttempt, attempt_id)
    if attempt is None or attempt.submitted_at is None:
        raise HTTPException(status_code=404, detail="Résultat introuvable.")
    exam = db.get(MockExam, attempt.exam_id)
    if not (can_view_student(db, user, attempt.student_id) and (user.role != "teacher" or exam.creator_id == user.id)):
        raise HTTPException(status_code=404, detail="Résultat introuvable.")
    return _review(db, attempt, user)


@router.get("/mock-exams/{exam_id}/results")
def exam_results(exam_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or (user.role != "admin" and exam.creator_id != user.id):
        raise HTTPException(status_code=404, detail="Évaluation introuvable.")
    attempts = db.scalars(select(MockExamAttempt).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.submitted_at.is_not(None)).order_by(MockExamAttempt.id)).all()
    best: dict[int, MockExamAttempt] = {}
    counts: dict[int, int] = {}
    for a in attempts:
        counts[a.student_id] = counts.get(a.student_id, 0) + 1
        if a.student_id not in best or (a.score or 0) > (best[a.student_id].score or 0):
            best[a.student_id] = a
    students = []
    for sid, a in best.items():
        u = db.get(User, sid)
        students.append({
            "student_id": sid, "full_name": u.full_name, "attempt_id": a.id, "score": a.score, "max_score": a.max_score,
            "overtime": a.overtime, "attempts": counts[sid], "duration_seconds": a.duration_seconds,
        })
    per_question = []
    for mq, ex in _rows(db, exam):
        q = frozen(mq, ex)
        answered = [a for a in best.values() if str(mq.exercise_id) in (a.answers or {})]
        correct = sum(1 for a in answered if grade(q, a.answers[str(mq.exercise_id)]).is_correct)
        per_question.append({
            "exercise_id": mq.exercise_id, "question": q.question, "lesson_title": q.lesson_title, "points": mq.points,
            "answered": len(answered), "success_rate": round(correct / len(answered), 2) if answered else None,
        })
    missing = []
    if exam.class_id:
        done = set(best)
        for sid in class_student_ids(db, exam.class_id):
            if sid not in done:
                missing.append({"student_id": sid, "full_name": db.get(User, sid).full_name})
    scores = [a.score / a.max_score for a in best.values() if a.max_score]
    return {
        "exam": {"id": exam.id, "title": exam.title, **_settings_out(exam)},
        "average": round(sum(scores) / len(scores), 2) if scores else None,
        "students": students, "not_taken": missing, "per_question": per_question,
    }
