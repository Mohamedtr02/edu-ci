import random
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import (
    Attempt,
    ClassMembership,
    Course,
    Exercise,
    Lesson,
    MockExam,
    MockExamAttempt,
    MockExamQuestion,
    SchoolClass,
    Subject,
    User,
)
from app.services.access import EXAM_GRACE_SECONDS, accepted_parent_ids, can_view_student, class_student_ids, teacher_subject_in_class
from app.services.grading import grade, solution
from app.services.notifications import notify

router = APIRouter(tags=["examens blancs"])


class MockExamIn(BaseModel):
    subject_id: int
    title: str | None = Field(default=None, max_length=160)
    duration_minutes: int = Field(default=30, ge=5, le=240)
    n_questions: int = Field(default=10, ge=1, le=40)
    course_ids: list[int] | None = None
    difficulty: int | None = Field(default=None, ge=1, le=3)
    exercise_ids: list[int] | None = None  # enseignant : sélection manuelle
    class_id: int | None = None  # enseignant : attribution à une classe


class SubmitIn(BaseModel):
    # exercise_id -> réponse : index, liste d'index, nombre ou texte selon le type de question
    answers: dict[str, list[int] | int | float | str]


def _can_access_exam(db: Session, user: User, exam: MockExam) -> bool:
    if exam.creator_id == user.id or user.role == "admin":
        return True
    if user.role == "student" and exam.class_id:
        return bool(db.scalar(select(ClassMembership.id).where(ClassMembership.class_id == exam.class_id, ClassMembership.student_id == user.id)))
    return False


def _exam_out(db: Session, exam: MockExam, *, user: User, with_answers: bool = False) -> dict:
    subject = db.get(Subject, exam.subject_id)
    rows = db.execute(
        select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id).where(MockExamQuestion.exam_id == exam.id).order_by(MockExamQuestion.position)
    ).all()
    questions = []
    for mq, ex in rows:
        q = {
            "exercise_id": ex.id, "position": mq.position, "kind": ex.kind, "question": ex.question, "choices": ex.choices,
            "unit": (ex.answer or {}).get("unit", "") if ex.kind == "numerique" else "", "points": mq.points,
        }
        if with_answers:
            q.update(explanation=ex.explanation, **solution(ex))
        questions.append(q)
    return {
        "id": exam.id,
        "title": exam.title,
        "subject_id": exam.subject_id,
        "subject_name": subject.name if subject else "",
        "level": exam.level,
        "duration_minutes": exam.duration_minutes,
        "class_id": exam.class_id,
        "by_teacher": exam.class_id is not None,
        "question_count": len(questions),
        "questions": questions,
    }


@router.post("/mock-exams", status_code=201)
def create_mock_exam(data: MockExamIn, user: User = Depends(require_roles("student", "teacher")), db: Session = Depends(get_db)):
    subject = db.get(Subject, data.subject_id)
    if subject is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    klass = None
    if user.role == "teacher":
        if not data.class_id:
            raise HTTPException(status_code=422, detail="Choisis la classe qui passera l'examen.")
        klass = db.get(SchoolClass, data.class_id)
        my_subject = teacher_subject_in_class(db, user.id, data.class_id) if klass else None
        if klass is None or my_subject is None:
            raise HTTPException(status_code=404, detail="Classe introuvable.")
        if my_subject != subject.id:
            raise HTTPException(status_code=422, detail="Tu ne peux créer un examen blanc que dans ta matière.")
        level = klass.level
    else:
        if data.class_id or data.exercise_ids:
            raise HTTPException(status_code=403, detail="Seul un enseignant peut attribuer un examen à une classe.")
        if not user.level:
            raise HTTPException(status_code=422, detail="Renseigne ton niveau dans ton profil.")
        level = user.level

    q = select(Exercise).join(Course, Course.id == Exercise.course_id).where(
        Course.published.is_(True), Course.subject_id == subject.id, Course.level == level, Exercise.archived.is_(False)
    )
    if data.course_ids:
        q = q.where(Course.id.in_(data.course_ids))
    if data.difficulty:
        q = q.where(Exercise.difficulty == data.difficulty)
    if data.exercise_ids:
        q = q.where(Exercise.id.in_(data.exercise_ids))
    pool = list(db.scalars(q))
    if not pool:
        raise HTTPException(status_code=422, detail="Aucun exercice ne correspond à ces critères. Élargis les chapitres ou la difficulté.")
    chosen = pool if data.exercise_ids else random.sample(pool, min(data.n_questions, len(pool)))

    exam = MockExam(
        creator_id=user.id,
        subject_id=subject.id,
        class_id=klass.id if klass else None,
        title=(data.title or f"Examen blanc — {subject.name}").strip(),
        level=level,
        duration_minutes=data.duration_minutes,
    )
    db.add(exam)
    db.flush()
    for i, ex in enumerate(chosen, start=1):
        db.add(MockExamQuestion(exam_id=exam.id, exercise_id=ex.id, position=i))
    if klass:
        students = class_student_ids(db, klass.id)
        notify(db, students, f"Examen blanc : {exam.title}", f"{len(chosen)} questions, {exam.duration_minutes} min.", link="/mock-exams")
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
            best = db.scalars(
                select(MockExamAttempt).where(MockExamAttempt.exam_id == e.id, MockExamAttempt.student_id == user.id, MockExamAttempt.submitted_at.is_not(None)).order_by(MockExamAttempt.id.desc())
            ).first()
            item["last_result"] = {"attempt_id": best.id, "score": best.score, "max_score": best.max_score} if best else None
        out.append(item)
    return out


@router.get("/mock-exams/{exam_id}")
def get_mock_exam(exam_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or not _can_access_exam(db, user, exam):
        raise HTTPException(status_code=404, detail="Examen introuvable.")
    return _exam_out(db, exam, user=user, with_answers=exam.creator_id == user.id and user.role in ("teacher", "admin"))


@router.post("/mock-exams/{exam_id}/attempts", status_code=201)
def start_attempt(exam_id: int, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or not _can_access_exam(db, student, exam):
        raise HTTPException(status_code=404, detail="Examen introuvable.")
    attempt = db.scalar(
        select(MockExamAttempt).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.student_id == student.id, MockExamAttempt.submitted_at.is_(None))
    )
    if attempt is None:
        attempt = MockExamAttempt(exam_id=exam.id, student_id=student.id)
        db.add(attempt)
        db.commit()
    return {
        "attempt_id": attempt.id,
        "started_at": attempt.started_at.isoformat(),
        "deadline": (attempt.started_at + timedelta(minutes=exam.duration_minutes)).isoformat(),
        "duration_minutes": exam.duration_minutes,
    }


def _review(db: Session, attempt: MockExamAttempt) -> dict:
    exam = db.get(MockExam, attempt.exam_id)
    rows = db.execute(
        select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id).where(MockExamQuestion.exam_id == exam.id).order_by(MockExamQuestion.position)
    ).all()
    answers = attempt.answers or {}
    items = []
    wrong_lessons: dict[int, int] = {}
    for mq, ex in rows:
        chosen = answers.get(str(ex.id))
        result = grade(ex, chosen) if chosen is not None else None
        ok = bool(result and result.is_correct)
        lesson = db.get(Lesson, ex.lesson_id)
        items.append(
            {
                "exercise_id": ex.id, "kind": ex.kind, "question": ex.question, "choices": ex.choices,
                "chosen_index": chosen if ex.kind in ("qcm", "vrai_faux") else None, "response": chosen,
                "is_correct": ok, "score": result.score if result else 0, "points": mq.points, "explanation": ex.explanation,
                "lesson_id": lesson.id, "lesson_title": lesson.title, **solution(ex),
            }
        )
        if not ok:
            wrong_lessons[lesson.id] = wrong_lessons.get(lesson.id, 0) + 1
    to_review = [
        {"lesson_id": lid, "lesson_title": db.get(Lesson, lid).title, "errors": n}
        for lid, n in sorted(wrong_lessons.items(), key=lambda kv: -kv[1])
    ]
    return {
        "attempt_id": attempt.id, "exam_id": exam.id, "title": exam.title, "student_id": attempt.student_id,
        "score": attempt.score, "max_score": attempt.max_score, "overtime": attempt.overtime,
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "questions": items, "to_review": to_review,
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
    attempt.overtime = now > attempt.started_at + timedelta(minutes=exam.duration_minutes, seconds=EXAM_GRACE_SECONDS)
    rows = db.execute(
        select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id).where(MockExamQuestion.exam_id == exam.id)
    ).all()
    score = 0.0
    clean: dict = {}
    for mq, ex in rows:
        chosen = data.answers.get(str(ex.id))
        if isinstance(chosen, float) and chosen.is_integer() and ex.kind in ("qcm", "vrai_faux"):
            chosen = int(chosen)
        result = grade(ex, chosen) if chosen is not None else None
        if result is None or not result.valid:
            continue  # sans réponse ou réponse mal formée : 0 point
        clean[str(ex.id)] = chosen
        score += mq.points * result.score
        db.add(Attempt(
            student_id=student.id, exercise_id=ex.id, response=chosen, score=result.score, is_correct=result.is_correct,
            chosen_index=chosen if ex.kind in ("qcm", "vrai_faux") else None,
        ))
    attempt.answers = clean
    score = round(score, 2)
    attempt.score = int(score) if float(score).is_integer() else score
    attempt.max_score = sum(mq.points for mq, _ in rows)
    if exam.class_id:
        notify(db, accepted_parent_ids(db, student.id), f"Résultat : {exam.title}", f"{student.full_name} a obtenu {score}/{attempt.max_score}.", link="/dashboard")
    db.commit()
    return _review(db, attempt)


@router.get("/mock-attempts/{attempt_id}")
def get_attempt(attempt_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    attempt = db.get(MockExamAttempt, attempt_id)
    if attempt is None or attempt.submitted_at is None:
        raise HTTPException(status_code=404, detail="Résultat introuvable.")
    exam = db.get(MockExam, attempt.exam_id)
    if not (can_view_student(db, user, attempt.student_id) and (user.role != "teacher" or exam.creator_id == user.id)):
        raise HTTPException(status_code=404, detail="Résultat introuvable.")
    return _review(db, attempt)


@router.get("/mock-exams/{exam_id}/results")
def exam_results(exam_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    exam = db.get(MockExam, exam_id)
    if exam is None or (user.role != "admin" and exam.creator_id != user.id):
        raise HTTPException(status_code=404, detail="Examen introuvable.")
    attempts = db.scalars(select(MockExamAttempt).where(MockExamAttempt.exam_id == exam.id, MockExamAttempt.submitted_at.is_not(None)).order_by(MockExamAttempt.id)).all()
    best: dict[int, MockExamAttempt] = {}
    for a in attempts:
        if a.student_id not in best or (a.score or 0) > (best[a.student_id].score or 0):
            best[a.student_id] = a
    students = []
    for sid, a in best.items():
        u = db.get(User, sid)
        students.append({"student_id": sid, "full_name": u.full_name, "attempt_id": a.id, "score": a.score, "max_score": a.max_score, "overtime": a.overtime})
    rows = db.execute(select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id).where(MockExamQuestion.exam_id == exam.id).order_by(MockExamQuestion.position)).all()
    per_question = []
    for mq, ex in rows:
        answered = [a for a in best.values() if str(ex.id) in (a.answers or {})]
        correct = sum(1 for a in answered if grade(ex, a.answers[str(ex.id)]).is_correct)
        lesson = db.get(Lesson, ex.lesson_id)
        per_question.append({"exercise_id": ex.id, "question": ex.question, "lesson_title": lesson.title, "answered": len(answered), "success_rate": round(correct / len(answered), 2) if answered else None})
    missing = []
    if exam.class_id:
        done = set(best)
        for sid in class_student_ids(db, exam.class_id):
            if sid not in done:
                missing.append({"student_id": sid, "full_name": db.get(User, sid).full_name})
    return {"exam": {"id": exam.id, "title": exam.title}, "students": students, "not_taken": missing, "per_question": per_question}
