"""Génération du parcours de préparation d'un devoir (J-5 … jour J)."""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import today as today_fn
from app.models import Assignment, AssignmentPreparation, ClassMembership, StudySession

STEP_INFO = {
    "diagnostic": ("Diagnostic rapide", "Quelques questions pour repérer ce que tu maîtrises déjà.", 20),
    "revision": ("Révision du cours et des exemples", "Relis le cours et refais les exemples sans regarder la solution.", 40),
    "guided": ("Exercices guidés", "Des exercices avec indices pour consolider les notions.", 45),
    "targeted": ("Entraînement ciblé sur les erreurs", "Reprends les exercices où tu t'es trompé.", 45),
    "mini_test": ("Mini-test ou devoir blanc", "Fais un mini-test dans les conditions du devoir.", 30),
    "final": ("Rappel des consignes et fiche de révision", "Relis les consignes et ta fiche de révision courte.", 15),
}

# Étapes conservées selon le nombre de jours restant avant l'échéance (ordre chronologique).
# Avec moins de 5 jours, on retire d'abord le diagnostic puis les exercices guidés,
# pour ne pas entasser plusieurs séances le même jour.
STEPS_BY_DAYS_LEFT = {
    0: ["final"],
    1: ["revision", "final"],
    2: ["revision", "mini_test", "final"],
    3: ["revision", "targeted", "mini_test", "final"],
    4: ["revision", "guided", "targeted", "mini_test", "final"],
}
FULL_STEPS = ["diagnostic", "revision", "guided", "targeted", "mini_test", "final"]


def plan_steps(due_date: date, today: date) -> list[tuple[str, date]]:
    days_left = (due_date - today).days
    if days_left < 0:
        return []
    keys = FULL_STEPS if days_left >= 5 else STEPS_BY_DAYS_LEFT[days_left]
    n = len(keys)
    return [(key, due_date - timedelta(days=n - 1 - i)) for i, key in enumerate(keys)]


def generate_preparations(db: Session, assignment: Assignment, student_ids: list[int]) -> int:
    """Crée les étapes manquantes (les étapes déjà présentes, notamment terminées, sont conservées)."""
    steps = plan_steps(assignment.due_at.date(), today_fn())
    if not steps:
        return 0
    created = 0
    for student_id in student_ids:
        existing = {
            p.step_key
            for p in db.scalars(
                select(AssignmentPreparation).where(
                    AssignmentPreparation.assignment_id == assignment.id,
                    AssignmentPreparation.student_id == student_id,
                )
            )
        }
        for key, when in steps:
            if key in existing:
                continue
            title, description, minutes = STEP_INFO[key]
            db.add(
                AssignmentPreparation(
                    assignment_id=assignment.id,
                    student_id=student_id,
                    step_key=key,
                    title=f"{title} — {assignment.title}",
                    description=description,
                    minutes=minutes,
                    scheduled_date=when,
                    mandatory=assignment.mandatory_prep,
                )
            )
            created += 1
    return created


def delete_pending_steps(db: Session, assignment_ids: list[int], student_id: int | None = None) -> int:
    """Supprime les étapes non terminées et les séances encore prévues qui leur sont liées.

    Sans cela, les séances planifiées pour une étape supprimée resteraient dans le planning de
    l'élève (aux anciennes heures) et le planning automatique en ajouterait de nouvelles : doublons.
    """
    if not assignment_ids:
        return 0
    q = select(AssignmentPreparation).where(
        AssignmentPreparation.assignment_id.in_(assignment_ids), AssignmentPreparation.status == "pending"
    )
    if student_id is not None:
        q = q.where(AssignmentPreparation.student_id == student_id)
    pending = db.scalars(q).all()
    ids = [p.id for p in pending]
    if ids:
        for s in db.scalars(select(StudySession).where(StudySession.prep_id.in_(ids))):
            if s.status == "planned":
                db.delete(s)
            else:
                s.prep_id = None
    for p in pending:
        db.delete(p)
    db.flush()
    return len(pending)


def regenerate_after_change(db: Session, assignment: Assignment) -> None:
    """Après modification de la date ou du contenu : supprime les étapes non terminées, regénère le reste."""
    delete_pending_steps(db, [assignment.id])
    student_ids = list(
        db.scalars(select(ClassMembership.student_id).where(ClassMembership.class_id == assignment.class_id))
    )
    generate_preparations(db, assignment, student_ids)
