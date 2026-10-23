from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles
from app.core.time import NaiveDT, today, utcnow
from app.db.session import get_db
from app.models import (
    Assignment,
    AssignmentChange,
    AssignmentPreparation,
    ClassMembership,
    Course,
    SchoolClass,
    StudySession,
    Subject,
    User,
)
from app.services.access import (
    accepted_parent_ids,
    class_student_ids,
    resolve_student,
    teacher_subject_in_class,
)
from app.services.notifications import notify
from app.services.preparation import generate_preparations, regenerate_after_change

router = APIRouter(tags=["devoirs"])


class AssignmentIn(BaseModel):
    class_id: int
    subject_id: int | None = None  # par défaut : la matière de l'enseignant dans cette classe
    course_id: int | None = None
    title: str = Field(min_length=3, max_length=160)
    description: str = ""
    kind: str = Field(default="devoir", pattern="^(devoir|composition|interrogation)$")
    due_at: NaiveDT
    estimated_minutes: int = Field(default=60, ge=5, le=600)
    mandatory_prep: bool = False
    success_criteria: str = ""


class AssignmentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = None
    course_id: int | None = None
    due_at: NaiveDT | None = None
    estimated_minutes: int | None = Field(default=None, ge=5, le=600)
    mandatory_prep: bool | None = None
    success_criteria: str | None = None


def _out(db: Session, a: Assignment, student_id: int | None = None) -> dict:
    subject = db.get(Subject, a.subject_id)
    c = db.get(SchoolClass, a.class_id)
    out = {
        "id": a.id,
        "class_id": a.class_id,
        "class_name": c.name if c else "",
        "subject_id": a.subject_id,
        "subject_name": subject.name if subject else "",
        "course_id": a.course_id,
        "title": a.title,
        "description": a.description,
        "kind": a.kind,
        "due_at": a.due_at.isoformat(),
        "estimated_minutes": a.estimated_minutes,
        "mandatory_prep": a.mandatory_prep,
        "success_criteria": a.success_criteria,
    }
    q = select(AssignmentPreparation).where(AssignmentPreparation.assignment_id == a.id)
    if student_id:
        q = q.where(AssignmentPreparation.student_id == student_id)
    preps = db.scalars(q).all()
    out["prep_total"] = len(preps)
    out["prep_done"] = sum(1 for p in preps if p.status == "done")
    return out


def _prep_out(db: Session, p: AssignmentPreparation) -> dict:
    a = db.get(Assignment, p.assignment_id)
    return {
        "id": p.id,
        "assignment_id": p.assignment_id,
        "assignment_title": a.title if a else "",
        "subject_id": a.subject_id if a else None,
        "course_id": a.course_id if a else None,
        "step_key": p.step_key,
        "title": p.title,
        "description": p.description,
        "minutes": p.minutes,
        "scheduled_date": p.scheduled_date.isoformat(),
        "mandatory": p.mandatory,
        "status": p.status,
        "overdue": p.status == "pending" and p.scheduled_date < today(),
    }


def _teacher_assignment(db: Session, user: User, assignment_id: int) -> Assignment:
    a = db.get(Assignment, assignment_id)
    if a is None or (user.role != "admin" and a.teacher_id != user.id):
        raise HTTPException(status_code=404, detail="Devoir introuvable.")
    return a


def _check_course(db: Session, course_id: int | None, subject_id: int) -> None:
    if course_id is None:
        return
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=422, detail="Cours inconnu.")
    if course.subject_id != subject_id:
        raise HTTPException(status_code=422, detail="Ce cours n'est pas de la matière du devoir.")


def _audience(db: Session, class_id: int) -> list[int]:
    students = class_student_ids(db, class_id)
    parents: list[int] = []
    for sid in students:
        parents += accepted_parent_ids(db, sid)
    return students + parents


@router.post("/assignments", status_code=201)
def create_assignment(data: AssignmentIn, teacher: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    c = db.get(SchoolClass, data.class_id)
    subject_id = teacher_subject_in_class(db, teacher.id, data.class_id) if c else None
    if c is None or subject_id is None:
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    if data.subject_id is not None and data.subject_id != subject_id:
        subject = db.get(Subject, subject_id)
        raise HTTPException(status_code=422, detail=f"Dans cette classe, tu enseignes uniquement : {subject.name}.")
    _check_course(db, data.course_id, subject_id)
    if data.due_at <= utcnow():
        raise HTTPException(status_code=422, detail="La date limite doit être dans le futur.")
    a = Assignment(teacher_id=teacher.id, **{**data.model_dump(), "subject_id": subject_id})
    db.add(a)
    db.flush()
    generate_preparations(db, a, class_student_ids(db, c.id))
    notify(
        db,
        _audience(db, c.id),
        f"Nouveau devoir : {a.title}",
        f"À rendre le {a.due_at:%d/%m/%Y à %H:%M}. Un parcours de préparation a été généré.",
        link="/assignments",
    )
    db.commit()
    return _out(db, a)


@router.get("/assignments")
def list_assignments(
    student_id: int | None = None,
    include_past: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = select(Assignment).order_by(Assignment.due_at)
    if not include_past:
        q = q.where(Assignment.due_at >= utcnow().replace(hour=0, minute=0) )
    if user.role in ("teacher", "admin"):
        if user.role == "teacher":
            q = q.where(Assignment.teacher_id == user.id)
        return [_out(db, a) for a in db.scalars(q)]
    student = resolve_student(db, user, student_id)
    class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == student.id)))
    if not class_ids:
        return []
    return [_out(db, a, student.id) for a in db.scalars(q.where(Assignment.class_id.in_(class_ids)))]


@router.get("/assignments/{assignment_id}")
def get_assignment(assignment_id: int, student_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.get(Assignment, assignment_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Devoir introuvable.")
    changes = [
        {"summary": ch.summary, "created_at": ch.created_at.isoformat()}
        for ch in db.scalars(select(AssignmentChange).where(AssignmentChange.assignment_id == a.id).order_by(AssignmentChange.id.desc()))
    ]
    if user.role in ("teacher", "admin"):
        a = _teacher_assignment(db, user, assignment_id)
        rows = db.execute(
            select(User.id, User.full_name)
            .join(ClassMembership, ClassMembership.student_id == User.id)
            .where(ClassMembership.class_id == a.class_id)
            .order_by(User.full_name)
        ).all()
        students = []
        for sid, name in rows:
            preps = db.scalars(
                select(AssignmentPreparation).where(
                    AssignmentPreparation.assignment_id == a.id, AssignmentPreparation.student_id == sid
                )
            ).all()
            students.append({"id": sid, "full_name": name, "prep_done": sum(1 for p in preps if p.status == "done"), "prep_total": len(preps)})
        return {**_out(db, a), "changes": changes, "students": students}
    student = resolve_student(db, user, student_id)
    if not db.scalar(select(ClassMembership.id).where(ClassMembership.class_id == a.class_id, ClassMembership.student_id == student.id)):
        raise HTTPException(status_code=404, detail="Devoir introuvable.")
    preps = db.scalars(
        select(AssignmentPreparation)
        .where(AssignmentPreparation.assignment_id == a.id, AssignmentPreparation.student_id == student.id)
        .order_by(AssignmentPreparation.scheduled_date)
    ).all()
    return {**_out(db, a, student.id), "changes": changes, "preparations": [_prep_out(db, p) for p in preps]}


@router.patch("/assignments/{assignment_id}")
def patch_assignment(assignment_id: int, data: AssignmentPatch, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    a = _teacher_assignment(db, user, assignment_id)
    changes: list[str] = []
    regenerate = False
    fields = data.model_dump(exclude_unset=True)
    labels = {
        "title": "titre", "description": "description", "course_id": "cours associé", "due_at": "date limite",
        "estimated_minutes": "durée estimée", "mandatory_prep": "préparation obligatoire", "success_criteria": "critères de réussite",
    }
    if "due_at" in fields and fields["due_at"] is not None and fields["due_at"] <= utcnow():
        raise HTTPException(status_code=422, detail="La date limite doit être dans le futur.")
    if "course_id" in fields:
        _check_course(db, fields["course_id"], a.subject_id)
    for key, value in fields.items():
        if value is None and key != "course_id":
            continue
        old = getattr(a, key)
        if old == value:
            continue
        if key == "due_at":
            changes.append(f"date limite : {old:%d/%m/%Y %H:%M} → {value:%d/%m/%Y %H:%M}")
            regenerate = True
        else:
            changes.append(f"{labels[key]} modifié")
            if key in ("course_id", "mandatory_prep"):
                regenerate = True
        setattr(a, key, value)
    if not changes:
        return _out(db, a)
    db.add(AssignmentChange(assignment_id=a.id, changed_by=user.id, summary="; ".join(changes)))
    if regenerate:
        regenerate_after_change(db, a)
        db.flush()
        for p in db.scalars(select(AssignmentPreparation).where(AssignmentPreparation.assignment_id == a.id)):
            p.mandatory = a.mandatory_prep
    notify(db, _audience(db, a.class_id), f"Devoir modifié : {a.title}", "; ".join(changes), link="/assignments")
    db.commit()
    return _out(db, a)


@router.get("/preparations")
def list_preparations(
    student_id: int | None = None,
    status: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = resolve_student(db, user, student_id)
    q = select(AssignmentPreparation).where(AssignmentPreparation.student_id == student.id).order_by(AssignmentPreparation.scheduled_date)
    if status in ("pending", "done"):
        q = q.where(AssignmentPreparation.status == status)
    return [_prep_out(db, p) for p in db.scalars(q)]


@router.post("/preparations/{prep_id}/complete")
def complete_preparation(prep_id: int, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    p = db.get(AssignmentPreparation, prep_id)
    if p is None or p.student_id != student.id:
        raise HTTPException(status_code=404, detail="Étape introuvable.")
    p.status = "done"
    p.completed_at = utcnow()
    for s in db.scalars(select(StudySession).where(StudySession.prep_id == p.id)):
        s.status = "done"
    db.commit()
    return _prep_out(db, p)
