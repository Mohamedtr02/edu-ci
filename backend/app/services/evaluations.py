"""Règles des évaluations : fenêtre d'ouverture, tentatives, visibilité des notes et des corrections, questions figées."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.core.time import utcnow
from app.models import Exercise, MockExam, MockExamQuestion
from app.services.access import EXAM_GRACE_SECONDS

KINDS = {
    "interrogation": "Interrogation",
    "devoir": "Devoir",
    "examen_blanc": "Examen blanc",
    "evaluation": "Évaluation de chapitre",
    "entrainement": "Entraînement",
}
RESULTS_VISIBILITY = ("immediate", "after_close", "manual")
CORRECTIONS_VISIBILITY = ("immediate", "after_close", "never")


def snapshot_of(exercise: Exercise, lesson_title: str) -> dict:
    return {
        "kind": exercise.kind, "question": exercise.question, "choices": list(exercise.choices or []),
        "correct_index": exercise.correct_index, "answer": exercise.answer, "explanation": exercise.explanation or "",
        "lesson_id": exercise.lesson_id, "lesson_title": lesson_title,
    }


def frozen(mq: MockExamQuestion, exercise: Exercise | None = None) -> SimpleNamespace:
    """Question telle qu'elle était à la création de l'évaluation (objet accepté par services/grading.py)."""
    if mq.snapshot:
        return SimpleNamespace(id=mq.exercise_id, **mq.snapshot)
    e = exercise  # évaluation créée avant le figement : état actuel de l'exercice
    return SimpleNamespace(id=e.id, kind=e.kind, question=e.question, choices=e.choices, correct_index=e.correct_index,
                           answer=e.answer, explanation=e.explanation, lesson_id=e.lesson_id, lesson_title="")


def state(exam: MockExam, now: datetime | None = None) -> str:
    """a_venir | ouvert | ferme"""
    now = now or utcnow()
    if exam.opens_at and now < exam.opens_at:
        return "a_venir"
    if exam.closes_at and now > exam.closes_at + timedelta(seconds=EXAM_GRACE_SECONDS):
        return "ferme"
    return "ouvert"


def _closed(exam: MockExam, now: datetime) -> bool:
    return exam.closes_at is None or now > exam.closes_at


def results_visible(exam: MockExam, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if exam.results_visibility == "manual":
        return exam.results_released
    if exam.results_visibility == "after_close":
        return _closed(exam, now)
    return True


def corrections_visible(exam: MockExam, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if not results_visible(exam, now) or exam.corrections_visibility == "never":
        return False
    if exam.corrections_visibility == "after_close":
        return _closed(exam, now)
    return True


def deadline(exam: MockExam, started_at: datetime) -> datetime:
    end = started_at + timedelta(minutes=exam.duration_minutes)
    return min(end, exam.closes_at) if exam.closes_at else end
