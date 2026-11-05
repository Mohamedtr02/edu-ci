"""Règles d'autorisation : qui peut voir ou planifier le travail de quel élève."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import (
    ClassMembership,
    ClassTeacher,
    MockExam,
    MockExamAttempt,
    MockExamQuestion,
    ParentStudentLink,
    School,
    SchoolClass,
    SchoolMember,
    User,
)

EXAM_GRACE_SECONDS = 60


def accepted_children_ids(db: Session, parent_id: int) -> list[int]:
    return list(
        db.scalars(
            select(ParentStudentLink.student_id).where(
                ParentStudentLink.parent_id == parent_id, ParentStudentLink.status == "accepted"
            )
        )
    )


def accepted_parent_ids(db: Session, student_id: int) -> list[int]:
    return list(
        db.scalars(
            select(ParentStudentLink.parent_id).where(
                ParentStudentLink.student_id == student_id, ParentStudentLink.status == "accepted"
            )
        )
    )


def class_student_ids(db: Session, class_id: int) -> list[int]:
    return list(db.scalars(select(ClassMembership.student_id).where(ClassMembership.class_id == class_id)))


# Une classe dans la corbeille ne compte plus nulle part (devoirs, évaluations, tuteur, droits) jusqu'à sa restauration.
LIVE_CLASS = SchoolClass.deleted_at.is_(None)


def student_class_ids(db: Session, student_id: int) -> list[int]:
    return list(db.scalars(
        select(ClassMembership.class_id).join(SchoolClass, SchoolClass.id == ClassMembership.class_id)
        .where(ClassMembership.student_id == student_id, LIVE_CLASS)
    ))


def is_class_member(db: Session, class_id: int | None, student_id: int) -> bool:
    return class_id in student_class_ids(db, student_id) if class_id else False


def teacher_class_ids(db: Session, teacher_id: int) -> list[int]:
    """Classes où l'enseignant intervient (dans sa matière) ou dont il est le créateur (hors corbeille)."""
    ids = set(db.scalars(select(ClassTeacher.class_id).join(SchoolClass, SchoolClass.id == ClassTeacher.class_id)
                         .where(ClassTeacher.teacher_id == teacher_id, LIVE_CLASS)))
    ids |= set(db.scalars(select(SchoolClass.id).where(SchoolClass.teacher_id == teacher_id, LIVE_CLASS)))
    return sorted(ids)


def school_admin_school_ids(db: Session, user_id: int) -> list[int]:
    """Établissements actifs dont l'utilisateur est administrateur (membre validé)."""
    return list(db.scalars(
        select(SchoolMember.school_id).join(School, School.id == SchoolMember.school_id)
        .where(SchoolMember.user_id == user_id, SchoolMember.role == "admin", SchoolMember.status == "active",
               School.status == "active", School.deleted_at.is_(None))
    ))


def school_admin_class_ids(db: Session, user_id: int) -> list[int]:
    """Classes rattachées (et acceptées) aux établissements que l'utilisateur administre."""
    schools = school_admin_school_ids(db, user_id)
    if not schools:
        return []
    return list(db.scalars(select(SchoolClass.id).where(SchoolClass.school_id.in_(schools), SchoolClass.school_status == "approved", LIVE_CLASS)))


def teacher_subject_in_class(db: Session, teacher_id: int, class_id: int) -> int | None:
    return db.scalar(select(ClassTeacher.subject_id).where(ClassTeacher.class_id == class_id, ClassTeacher.teacher_id == teacher_id))


def exercise_in_open_exam(db: Session, student_id: int, exercise_id: int, *, for_hints: bool = False) -> bool:
    """Vrai si l'exercice fait partie d'une évaluation en cours pour cet élève (réponses à ne pas révéler).

    for_hints : les indices restent permis pendant une évaluation qui les autorise (entraînement).
    """
    rows = db.execute(
        select(MockExamAttempt.started_at, MockExam.duration_minutes, MockExam.hints_allowed)
        .join(MockExam, MockExam.id == MockExamAttempt.exam_id)
        .join(MockExamQuestion, MockExamQuestion.exam_id == MockExam.id)
        .where(
            MockExamAttempt.student_id == student_id,
            MockExamAttempt.submitted_at.is_(None),
            MockExamQuestion.exercise_id == exercise_id,
        )
    ).all()
    now = utcnow()
    return any(
        now < started + timedelta(minutes=minutes, seconds=EXAM_GRACE_SECONDS) and not (for_hints and hints_allowed)
        for started, minutes, hints_allowed in rows
    )


def can_view_student(db: Session, user: User, student_id: int) -> bool:
    """Lecture des résultats et de la progression."""
    if user.id == student_id:
        return True
    if user.role == "admin":
        return True
    if user.role == "parent":
        return student_id in accepted_children_ids(db, user.id)
    if user.role == "teacher":
        class_ids = teacher_class_ids(db, user.id)
        found = db.scalar(
            select(ClassMembership.id)
            .where(ClassMembership.class_id.in_(class_ids or [0]), ClassMembership.student_id == student_id)
            .limit(1)
        )
        return found is not None
    return False


def can_plan_for_student(db: Session, user: User, student_id: int) -> bool:
    """Planning et contraintes : l'élève lui-même ou un parent associé (lien accepté)."""
    if user.id == student_id:
        return user.role == "student"
    if user.role == "parent":
        return student_id in accepted_children_ids(db, user.id)
    return False


def resolve_student(db: Session, user: User, student_id: int | None, *, plan: bool = False) -> User:
    """Renvoie l'élève ciblé en vérifiant les droits. Sans student_id, l'élève connecté."""
    if student_id is None:
        if user.role != "student":
            raise HTTPException(status_code=400, detail="Précise l'élève concerné (student_id).")
        return user
    student = db.get(User, student_id)
    if student is None or student.role != "student" or not student.is_active:
        raise HTTPException(status_code=404, detail="Élève introuvable.")
    allowed = can_plan_for_student(db, user, student_id) if plan else can_view_student(db, user, student_id)
    if not allowed:
        raise HTTPException(status_code=403, detail="Tu n'as pas accès aux données de cet élève.")
    return student
