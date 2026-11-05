"""Rappels : à exécuter une à deux fois par jour (tâche planifiée ou `python -m app.cli reminders`)."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import today, utcnow
from app.models import Assignment, AssignmentPreparation, ClassMembership, SchoolClass
from app.services.access import accepted_parent_ids
from app.services.notifications import notify


def run_reminders(db: Session) -> dict:
    day = today()
    counts = {"preparations": 0, "assignments": 0, "parents": 0}

    now = utcnow()
    # Seulement les étapes d'un devoir pas encore rendu, et d'un élève toujours membre de la classe :
    # une étape oubliée d'un devoir passé ne doit pas déclencher un rappel chaque jour indéfiniment.
    preps = db.scalars(
        select(AssignmentPreparation)
        .join(Assignment, Assignment.id == AssignmentPreparation.assignment_id)
        .join(
            ClassMembership,
            (ClassMembership.class_id == Assignment.class_id) & (ClassMembership.student_id == AssignmentPreparation.student_id),
        )
        .join(SchoolClass, SchoolClass.id == Assignment.class_id)
        .where(SchoolClass.deleted_at.is_(None), AssignmentPreparation.status == "pending", AssignmentPreparation.scheduled_date <= day, Assignment.due_at > now)
    ).all()
    for p in preps:
        overdue = p.scheduled_date < day
        title = "Étape en retard" if overdue else "Étape à faire aujourd'hui"
        counts["preparations"] += notify(db, [p.student_id], title, p.title, link="/assignments", dedup_key=f"prep:{p.id}:{day}")
        if overdue and p.mandatory:
            counts["parents"] += notify(
                db, accepted_parent_ids(db, p.student_id), "Préparation obligatoire en retard", p.title, link="/dashboard", dedup_key=f"prep-parent:{p.id}:{day}"
            )

    tomorrow_start = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    for a in db.scalars(select(Assignment).join(SchoolClass, SchoolClass.id == Assignment.class_id).where(SchoolClass.deleted_at.is_(None), Assignment.due_at >= tomorrow_start, Assignment.due_at < tomorrow_start + timedelta(days=1))):
        students = list(db.scalars(select(ClassMembership.student_id).where(ClassMembership.class_id == a.class_id)))
        counts["assignments"] += notify(db, students, f"Demain : {a.title}", "Relis les consignes et ta fiche de révision.", link="/assignments", dedup_key=f"due:{a.id}:{day}")
    db.commit()
    return counts
