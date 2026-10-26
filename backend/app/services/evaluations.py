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


STATEMENT_TYPES = ("paragraph", "tikz", "image", "heading", "bloc")


def _statement(items: list) -> list:
    """Énoncé seul : texte, figures, images ; jamais les questions, la correction ni la réponse attendue."""
    return [b for b in items if b["type"] in STATEMENT_TYPES and not any(i["type"] == "correction" for i in b.get("items") or [])]


def exercise_context(db, exercise: Exercise) -> dict | None:
    """Exercice et sous-question d'une question (\\begin{exercice}) : énoncé commun et texte de la sous-question,
    pour que la question se comprenne seule dans une évaluation (figures et images comprises)."""
    from app.models import Lesson, LessonVersion  # import local : évite une dépendance circulaire
    from app.services.latex_lesson import iter_blocks

    if not exercise.group_uid or not exercise.latex_key:
        return None
    lesson = db.get(Lesson, exercise.lesson_id)
    version = db.get(LessonVersion, lesson.current_version_id) if lesson and lesson.current_version_id else None
    if version is None:
        return None
    for _, ex in iter_blocks(version.blocks):
        if ex["type"] == "exercice" and ex["uid"] == exercise.group_uid:
            sub = next((b for _, b in iter_blocks(ex["items"]) if b["type"] == "sousquestion" and exercise.latex_key in b.get("qcm_keys", [])), None)
            assets = version.assets or {}
            out = {
                "exercise": {"uid": ex["uid"], "number": ex["number"], "title": ex.get("title")},
                "statement": _statement(ex["items"]),
                "subquestion": {"label": sub["label"], "items": _statement(sub["items"])} if sub else None,
                "lesson_id": lesson.id, "source_hash": version.source_hash,
            }
            for _, b in iter_blocks(out["statement"] + (out["subquestion"]["items"] if sub else [])):
                if b["type"] == "image":
                    b["asset_id"] = assets.get(b["path"])
            return out
    return None


def snapshot_of(exercise: Exercise, lesson_title: str, context: dict | None = None) -> dict:
    return {
        "kind": exercise.kind, "question": exercise.question, "choices": list(exercise.choices or []),
        "correct_index": exercise.correct_index, "answer": exercise.answer, "explanation": exercise.explanation or "",
        "lesson_id": exercise.lesson_id, "lesson_title": lesson_title, "context": context,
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
