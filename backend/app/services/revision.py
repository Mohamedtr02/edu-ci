"""Recommandations de révision : quelles leçons revoir en priorité, et pourquoi. Sans IA, à partir des résultats.

Signaux, par leçon :
- exercices dont la dernière tentative est fausse (à refaire) ;
- exercices réussis seulement avec des indices ;
- erreurs aux évaluations dont les notes sont visibles par l'élève ;
- évaluation de classe à venir sur le chapitre ;
- leçon réussie mais pas pratiquée depuis longtemps (pour ne pas oublier).
"""
from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import Attempt, Course, Exercise, HintUse, Lesson, MockExam, MockExamAttempt, MockExamQuestion, Subject, User
from app.services.evaluations import frozen, results_visible, state
from app.services.grading import grade
from app.services.lessons import student_class_ids, visible_version

FORGET_AFTER_DAYS = 21
UPCOMING_DAYS = 14
MAX_ITEMS = 6
WEIGHTS = {"wrong": 3, "exam": 2, "hinted": 1, "upcoming": 2, "forgotten": 1}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def _visible(db: Session, student: User, lesson: Lesson) -> bool:
    try:
        visible_version(db, student, lesson)
        return lesson.status != "archived"
    except HTTPException:
        return False


def recommendations(db: Session, student: User) -> list[dict]:
    now = utcnow()
    signals: dict[int, dict] = defaultdict(lambda: {"wrong": set(), "hinted": 0, "exam": defaultdict(int), "upcoming": None, "last": None, "attempted": 0})

    # Dernière tentative de chaque exercice
    last_ids = select(func.max(Attempt.id)).where(Attempt.student_id == student.id).group_by(Attempt.exercise_id)
    rows = db.execute(select(Attempt, Exercise).join(Exercise, Exercise.id == Attempt.exercise_id).where(Attempt.id.in_(last_ids), Exercise.archived.is_(False))).all()
    hinted = set(db.scalars(select(HintUse.exercise_id).where(HintUse.student_id == student.id)))
    for attempt, ex in rows:
        s = signals[ex.lesson_id]
        s["attempted"] += 1
        s["last"] = max(s["last"] or attempt.created_at, attempt.created_at)
        if not attempt.is_correct:
            s["wrong"].add(ex.id)
        elif ex.id in hinted:
            s["hinted"] += 1

    # Erreurs aux évaluations (seulement celles dont l'élève voit déjà la note)
    exam_rows = db.execute(
        select(MockExamAttempt, MockExam).join(MockExam, MockExam.id == MockExamAttempt.exam_id)
        .where(MockExamAttempt.student_id == student.id, MockExamAttempt.submitted_at.is_not(None))
        .order_by(MockExamAttempt.submitted_at.desc()).limit(10)
    ).all()
    for attempt, exam in exam_rows:
        if not results_visible(exam, now):
            continue
        answers = attempt.answers or {}
        for mq, ex in db.execute(select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id).where(MockExamQuestion.exam_id == exam.id)).all():
            q = frozen(mq, ex)
            response = answers.get(str(mq.exercise_id))
            result = grade(q, response) if response is not None else None
            if result is None or not result.is_correct:
                lesson_id = q.lesson_id or ex.lesson_id
                signals[lesson_id]["exam"][exam.title] += 1
                if not ex.archived:
                    signals[lesson_id]["wrong"].add(ex.id)

    # Évaluations de classe à venir : chapitres à préparer
    class_ids = student_class_ids(db, student.id)
    if class_ids:
        upcoming = db.scalars(select(MockExam).where(MockExam.class_id.in_(class_ids), MockExam.course_ids.is_not(None))).all()
        done = set(db.scalars(select(MockExamAttempt.exam_id).where(MockExamAttempt.student_id == student.id, MockExamAttempt.submitted_at.is_not(None))))
        for exam in upcoming:
            when = exam.opens_at or exam.closes_at
            if exam.id in done or state(exam, now) == "ferme" or when is None or when > now + timedelta(days=UPCOMING_DAYS):
                continue
            for lesson_id in db.scalars(select(Lesson.id).where(Lesson.course_id.in_(exam.course_ids or [0]))):
                current = signals[lesson_id]["upcoming"]
                if current is None or when < current[1]:
                    signals[lesson_id]["upcoming"] = (exam.title, when)

    items = []
    for lesson_id, s in signals.items():
        reasons, score = [], 0
        if s["wrong"]:
            score += WEIGHTS["wrong"] * min(len(s["wrong"]), 4)
            reasons.append(f"{_plural(len(s['wrong']), 'exercice')} à refaire")
        for title, n in s["exam"].items():
            score += WEIGHTS["exam"] * min(n, 3)
            reasons.append(f"{_plural(n, 'erreur')} à l'évaluation « {title} »")
        if s["hinted"]:
            score += WEIGHTS["hinted"] * min(s["hinted"], 3)
            reasons.append(f"{_plural(s['hinted'], 'exercice')} réussi{'s' if s['hinted'] > 1 else ''} avec des indices")
        if s["upcoming"]:
            title, when = s["upcoming"]
            score += WEIGHTS["upcoming"] + (2 if score else 0)  # une évaluation proche rend les difficultés urgentes
            reasons.append(f"évaluation « {title} » le {when.strftime('%d/%m')}")
        if not score and s["last"] and now - s["last"] > timedelta(days=FORGET_AFTER_DAYS):
            score += WEIGHTS["forgotten"]
            reasons.append(f"dernière révision il y a {(now - s['last']).days} jours")
        if score:
            items.append((score, lesson_id, reasons, s))
    items.sort(key=lambda t: (-t[0], t[1]))

    out = []
    for score, lesson_id, reasons, s in items:
        lesson = db.get(Lesson, lesson_id)
        if lesson is None or not _visible(db, student, lesson):
            continue
        course = db.get(Course, lesson.course_id)
        subject = db.get(Subject, course.subject_id)
        action = "refaire" if s["wrong"] else ("preparer" if s["upcoming"] and not s["attempted"] else "relire")
        out.append({
            "lesson_id": lesson.id, "lesson_title": lesson.title, "course_title": course.title, "subject_name": subject.name if subject else "",
            "priority": score, "reasons": reasons, "action": action, "exercise_ids": sorted(s["wrong"])[:10],
        })
        if len(out) >= MAX_ITEMS:
            break
    return out
