from datetime import datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import today, utcnow
from app.models import (
    Assignment,
    AssignmentPreparation,
    Attempt,
    Course,
    Exercise,
    HintUse,
    Lesson,
    MockExam,
    MockExamAttempt,
    StudySession,
    Subject,
    User,
)
from app.services.self_assessments import student_self_checks


def _latest_attempts(db: Session, student_id: int):
    last = (
        select(func.max(Attempt.id)).where(Attempt.student_id == student_id).group_by(Attempt.exercise_id)
    )
    return db.execute(
        select(Attempt, Exercise, Course)
        .join(Exercise, Exercise.id == Attempt.exercise_id)
        .join(Course, Course.id == Exercise.course_id)
        .where(Attempt.id.in_(last))
    ).all()


def student_progress(db: Session, student: User) -> dict:
    rows = _latest_attempts(db, student.id)

    q = select(Subject.id, Subject.name, func.count(Exercise.id)).join(Course, Course.subject_id == Subject.id).join(
        Exercise, Exercise.course_id == Course.id
    ).where(Course.published.is_(True), Exercise.archived.is_(False))
    if student.level:
        q = q.where(Course.level == student.level)
    q = q.group_by(Subject.id, Subject.name).order_by(Subject.name)
    subjects = {sid: {"subject_id": sid, "name": name, "total_exercises": n, "attempted": 0, "correct": 0}
                for sid, name, n in db.execute(q)}

    wrong_by_lesson: dict[int, int] = {}
    for attempt, exercise, course in rows:
        entry = subjects.get(course.subject_id)
        if entry is not None:
            entry["attempted"] += 1
            entry["correct"] += 1 if attempt.is_correct else 0
        if not attempt.is_correct:
            wrong_by_lesson[exercise.lesson_id] = wrong_by_lesson.get(exercise.lesson_id, 0) + 1
    for entry in subjects.values():
        entry["success_rate"] = round(entry["correct"] / entry["attempted"], 2) if entry["attempted"] else None

    weak = []
    for lesson_id, errors in sorted(wrong_by_lesson.items(), key=lambda kv: -kv[1])[:5]:
        lesson = db.get(Lesson, lesson_id)
        course = db.get(Course, lesson.course_id)
        weak.append({"lesson_id": lesson_id, "lesson_title": lesson.title, "course_title": course.title, "errors": errors})

    now = utcnow()
    monday = datetime.combine(today() - timedelta(days=today().weekday()), time.min)
    week = db.scalars(
        select(StudySession).where(
            StudySession.student_id == student.id,
            StudySession.start_at >= monday,
            StudySession.start_at < monday + timedelta(days=7),
        )
    ).all()
    sessions = {
        "week_planned": len(week),
        "week_done": sum(1 for s in week if s.status == "done"),
        "late": db.scalar(
            select(func.count(StudySession.id)).where(
                StudySession.student_id == student.id, StudySession.status == "planned", StudySession.end_at < now
            )
        ),
    }

    preps = db.scalars(select(AssignmentPreparation).where(AssignmentPreparation.student_id == student.id)).all()
    preparations = {
        "done": sum(1 for p in preps if p.status == "done"),
        "pending": sum(1 for p in preps if p.status == "pending"),
        "overdue": sum(1 for p in preps if p.status == "pending" and p.scheduled_date < today()),
    }

    exam_rows = db.execute(
        select(MockExamAttempt, MockExam)
        .join(MockExam, MockExam.id == MockExamAttempt.exam_id)
        .where(MockExamAttempt.student_id == student.id, MockExamAttempt.submitted_at.is_not(None))
        .order_by(MockExamAttempt.submitted_at.desc())
        .limit(5)
    ).all()
    from app.services.evaluations import results_visible  # import local : évite une dépendance circulaire

    # Une note encore masquée par l'enseignant n'apparaît ni à l'élève ni à ses parents.
    mock_exams = [
        {"attempt_id": a.id, "title": e.title, "score": a.score, "max_score": a.max_score, "date": a.submitted_at.isoformat()}
        for a, e in exam_rows
        if results_visible(e)
    ]
    hints_used = db.scalar(select(func.count(HintUse.id)).where(HintUse.student_id == student.id))
    return {
        "student": {"id": student.id, "full_name": student.full_name, "level": student.level},
        "hints_used": hints_used,
        "subjects": list(subjects.values()),
        "weak_lessons": weak,
        "sessions": sessions,
        "preparations": preparations,
        "mock_exams": mock_exams,
        "self_checks": student_self_checks(db, student),
    }


def upcoming_assignments_for(db: Session, class_ids: list[int], days: int = 21) -> list[Assignment]:
    if not class_ids:
        return []
    now = utcnow()
    return list(
        db.scalars(
            select(Assignment)
            .where(Assignment.class_id.in_(class_ids), Assignment.due_at >= now - timedelta(days=1),
                   Assignment.due_at <= now + timedelta(days=days))
            .order_by(Assignment.due_at)
        )
    )
