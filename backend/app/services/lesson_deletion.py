"""Suppression définitive d'une leçon ou d'un chapitre (administrateur).

Règle : on ne supprime que ce qui n'a jamais servi aux élèves. Une leçon dont les questions ont reçu des
réponses, figurent dans une évaluation, ou qui est publiée à une classe, s'archive : elle disparaît de la
bibliothèque et des recherches, mais les notes et l'historique des élèves restent intacts.

Les suppressions sont faites explicitement (pas seulement par les cascades de la base) pour fonctionner de la
même façon partout et pour effacer aussi les fichiers du stockage S3.
"""
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import (
    AIConversation,
    Assignment,
    Attempt,
    Course,
    Exercise,
    HintUse,
    LatexBuild,
    Lesson,
    LessonAsset,
    LessonVersion,
    MockExamQuestion,
    Publication,
)
from app.services import blob_storage


def lesson_usage(db: Session, lesson: Lesson) -> dict:
    exercise_ids = select(Exercise.id).where(Exercise.lesson_id == lesson.id)
    usage = {
        "attempts": db.scalar(select(func.count(Attempt.id)).where(Attempt.exercise_id.in_(exercise_ids))) or 0,
        "evaluations": db.scalar(select(func.count(func.distinct(MockExamQuestion.exam_id))).where(MockExamQuestion.exercise_id.in_(exercise_ids))) or 0,
        "publications": db.scalar(select(func.count(Publication.id)).where(Publication.lesson_id == lesson.id)) or 0,
        "versions": db.scalar(select(func.count(LessonVersion.id)).where(LessonVersion.lesson_id == lesson.id)) or 0,
        "exercises": db.scalar(select(func.count()).select_from(exercise_ids.subquery())) or 0,
        "files": db.scalar(select(func.count(LessonAsset.id)).where(LessonAsset.lesson_id == lesson.id)) or 0,
        "copies": db.scalar(select(func.count(Lesson.id)).where(Lesson.origin_lesson_id == lesson.id)) or 0,
    }
    reasons = []
    if usage["attempts"]:
        reasons.append(f"{usage['attempts']} réponse(s) d'élèves à ses questions")
    if usage["evaluations"]:
        reasons.append(f"utilisée dans {usage['evaluations']} évaluation(s)")
    if usage["publications"]:
        reasons.append(f"publiée à {usage['publications']} classe(s)")
    usage["deletable"] = not reasons
    usage["blocking"] = reasons
    return usage


def blocked_message(title: str, reasons: list[str]) -> str:
    return (f"« {title} » ne peut pas être supprimée : {', '.join(reasons)}. Archive-la plutôt : elle disparaît "
            "de la bibliothèque et des recherches, et les résultats des élèves sont conservés.")


def delete_lesson(db: Session, lesson: Lesson) -> None:
    """Supprime la leçon et tout ce qui en dépend. À n'appeler que si lesson_usage(...)["deletable"]."""
    exercise_ids = list(db.scalars(select(Exercise.id).where(Exercise.lesson_id == lesson.id)))
    if exercise_ids:
        db.execute(delete(HintUse).where(HintUse.exercise_id.in_(exercise_ids)))
        db.execute(update(AIConversation).where(AIConversation.exercise_id.in_(exercise_ids)).values(exercise_id=None))
    db.execute(update(AIConversation).where(AIConversation.lesson_id == lesson.id).values(lesson_id=None))
    # Les copies d'enseignants restent : elles perdent seulement le lien vers l'original.
    db.execute(update(Lesson).where(Lesson.origin_lesson_id == lesson.id).values(origin_lesson_id=None))
    for asset in db.scalars(select(LessonAsset).where(LessonAsset.lesson_id == lesson.id)):
        blob_storage.delete(asset)
    db.execute(delete(LessonAsset).where(LessonAsset.lesson_id == lesson.id))
    db.execute(delete(LatexBuild).where(LatexBuild.lesson_id == lesson.id))
    lesson.current_version_id = None
    db.flush()
    db.execute(delete(LessonVersion).where(LessonVersion.lesson_id == lesson.id))
    db.execute(delete(Exercise).where(Exercise.lesson_id == lesson.id))
    db.delete(lesson)
    db.flush()


def chapter_usage(db: Session, chapter: Course) -> dict:
    lessons = list(db.scalars(select(Lesson).where(Lesson.course_id == chapter.id).order_by(Lesson.position, Lesson.id)))
    blocked = []
    for lesson in lessons:
        u = lesson_usage(db, lesson)
        reasons = list(u["blocking"])
        if lesson.owner_id is not None:  # travail personnel d'un enseignant : jamais effacé avec le chapitre
            reasons.append("leçon personnelle d'un enseignant")
        if reasons:
            blocked.append({"id": lesson.id, "title": lesson.title, "blocking": reasons})
    return {"lessons": len(lessons), "blocked": blocked, "deletable": not blocked}


def delete_chapter(db: Session, chapter: Course) -> None:
    """Supprime le chapitre et ses leçons. À n'appeler que si chapter_usage(...)["deletable"]."""
    for lesson in db.scalars(select(Lesson).where(Lesson.course_id == chapter.id)).all():
        delete_lesson(db, lesson)
    db.execute(delete(Exercise).where(Exercise.course_id == chapter.id))  # anciennes questions sans leçon
    db.execute(update(Assignment).where(Assignment.course_id == chapter.id).values(course_id=None))  # le devoir reste
    db.delete(chapter)
    db.flush()
