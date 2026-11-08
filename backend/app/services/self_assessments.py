"""Auto-évaluations des démonstrations : synthèse pour l'enseignant (par critère, par élève) et pour le suivi de l'élève.

L'élève coche les critères qu'il pense avoir atteints : c'est un indicateur de suivi, pas une note. La synthèse
par critère montre à l'enseignant les étapes de démonstration à reprendre en classe.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, Lesson, LessonVersion, Publication, SelfAssessment, User
from app.services.access import class_student_ids
from app.services.latex_lesson import iter_blocks, latex_to_text
from app.services.lessons import visible_version


def _demonstrations(version: LessonVersion) -> dict[str, dict]:
    """Sous-questions en auto-évaluation d'une version : uid -> {label, exercice, énoncé, critères}."""
    out = {}
    for _, ex in iter_blocks(version.blocks):
        if ex["type"] != "exercice":
            continue
        for _, sq in iter_blocks(ex["items"]):
            if sq["type"] == "sousquestion" and sq["format"] == "autoeval":
                first = next((b["content"] for b in sq["items"] if b["type"] == "paragraph"), "")
                out[sq["uid"]] = {
                    "uid": sq["uid"], "label": sq["label"], "statement": first[:300],
                    "exercise": {"number": ex["number"], "title": ex.get("title")}, "criteria": sq.get("criteria") or [],
                }
    return out


def class_self_assessments(db: Session, class_id: int, subject_id: int | None, exclude: set[int] | None = None) -> list[dict]:
    """Démonstrations travaillées ou proposées à la classe, avec la réussite de chaque critère et le détail par élève.
    exclude : élèves à écarter (résultats non partagés avec l'établissement)."""
    ids = [i for i in class_student_ids(db, class_id) if i not in (exclude or set())]
    students = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids or [0])).order_by(User.full_name))}
    rows = list(db.scalars(select(SelfAssessment).where(SelfAssessment.student_id.in_(list(students) or [0]))))
    # Leçons concernées : publiées à la classe (dans la version publiée) ou déjà travaillées par un élève.
    versions: dict[int, LessonVersion] = {}
    for pub in db.scalars(select(Publication).where(Publication.class_id == class_id).order_by(Publication.id)):
        versions[pub.lesson_id] = db.get(LessonVersion, pub.version_id)
    for lesson_id in {r.lesson_id for r in rows} - set(versions):
        lesson = db.get(Lesson, lesson_id)
        if lesson and lesson.current_version_id:
            versions[lesson_id] = db.get(LessonVersion, lesson.current_version_id)
    by_key: dict[tuple[int, str], list[SelfAssessment]] = {}
    for r in rows:
        by_key.setdefault((r.lesson_id, r.uid), []).append(r)

    out = []
    for lesson_id, version in versions.items():
        lesson = db.get(Lesson, lesson_id)
        course = db.get(Course, lesson.course_id) if lesson else None
        if version is None or course is None or (subject_id is not None and course.subject_id != subject_id):
            continue
        for uid, demo in _demonstrations(version).items():
            done = by_key.get((lesson_id, uid), [])
            submitted = [r for r in done if r.submitted_at is not None]
            counts = [0] * len(demo["criteria"])
            for r in submitted:
                for i in r.checked or []:
                    if 0 <= i < len(counts):
                        counts[i] += 1
            seen = {r.student_id for r in done}
            out.append({
                **demo, "lesson_id": lesson_id, "lesson_title": lesson.title,
                "criteria": [{"text": t, "count": c, "percent": round(100 * c / len(submitted)) if submitted else None}
                             for t, c in zip(demo["criteria"], counts)],
                "submitted": len(submitted), "revealed": len(done),
                "students": [
                    {"id": r.student_id, "full_name": students[r.student_id].full_name, "checked": r.checked or [], "total": r.total,
                     "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None, "revealed_at": r.revealed_at.isoformat()}
                    for r in sorted(done, key=lambda r: students[r.student_id].full_name)
                ],
                "not_started": [{"id": u.id, "full_name": u.full_name} for sid, u in students.items() if sid not in seen],
            })
    out.sort(key=lambda d: (d["lesson_title"], d["exercise"]["number"], d["label"]))
    return out


def student_self_checks(db: Session, student: User, limit: int = 8) -> list[dict]:
    """Dernières auto-évaluations d'un élève (pour lui et ses parents)."""
    out = []
    rows = db.scalars(select(SelfAssessment).where(SelfAssessment.student_id == student.id, SelfAssessment.submitted_at.is_not(None))
                      .order_by(SelfAssessment.submitted_at.desc()).limit(limit))
    for r in rows:
        lesson = db.get(Lesson, r.lesson_id)
        try:
            version = visible_version(db, student, lesson) if lesson else None
        except HTTPException:  # leçon qui n'est plus visible
            version = None
        demo = _demonstrations(version).get(r.uid) if version else None
        out.append({
            "lesson_id": r.lesson_id, "lesson_title": lesson.title if lesson else "", "label": demo["label"] if demo else "",
            "statement": latex_to_text(demo["statement"])[:120] if demo else "", "checked": len(r.checked or []), "total": r.total,
            "date": r.submitted_at.isoformat(),
        })
    return out
