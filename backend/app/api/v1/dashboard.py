from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles
from app.core.time import today, utcnow
from app.db.session import get_db
from app.models import (
    Assignment,
    AssignmentPreparation,
    ClassMembership,
    Notification,
    OfficialExamDate,
    SchoolClass,
    StudySession,
    Subject,
    User,
)
from app.services.access import accepted_children_ids, resolve_student, teacher_class_ids, teacher_subject_in_class
from app.services.progress import student_progress, upcoming_assignments_for
from app.services.revision import recommendations

router = APIRouter(tags=["tableaux de bord"])

LEVEL_EXAMS = {"3e": "BEPC", "Tle": "BAC"}


@router.get("/progress")
def progress(student_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, student_id)
    return student_progress(db, student)


@router.get("/revision")
def revision(student_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Leçons à revoir en priorité (élève, ou parent et enseignant qui le suivent)."""
    student = resolve_student(db, user, student_id)
    return {"items": recommendations(db, student)}


def _assignment_brief(db: Session, a: Assignment, student_id: int) -> dict:
    subject = db.get(Subject, a.subject_id)
    preps = db.scalars(
        select(AssignmentPreparation).where(AssignmentPreparation.assignment_id == a.id, AssignmentPreparation.student_id == student_id)
    ).all()
    return {
        "id": a.id,
        "title": a.title,
        "subject_name": subject.name if subject else "",
        "due_at": a.due_at.isoformat(),
        "mandatory_prep": a.mandatory_prep,
        "prep_done": sum(1 for p in preps if p.status == "done"),
        "prep_total": len(preps),
    }


@router.get("/dashboard/student")
def dashboard_student(student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    start = datetime.combine(today(), time.min)
    sessions = db.scalars(
        select(StudySession).where(StudySession.student_id == student.id, StudySession.start_at >= start, StudySession.start_at < start + timedelta(days=1)).order_by(StudySession.start_at)
    ).all()
    preps = db.scalars(
        select(AssignmentPreparation)
        .where(AssignmentPreparation.student_id == student.id, AssignmentPreparation.status == "pending", AssignmentPreparation.scheduled_date <= today() + timedelta(days=3))
        .order_by(AssignmentPreparation.scheduled_date)
    ).all()
    class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == student.id)))
    assignments = upcoming_assignments_for(db, class_ids, days=21)[:6]

    exam_name = LEVEL_EXAMS.get(student.level or "")
    official = []
    if exam_name:
        for e in db.scalars(select(OfficialExamDate).where(OfficialExamDate.exam == exam_name).order_by(OfficialExamDate.session_year.desc()).limit(2)):
            official.append(
                {"label": e.label, "date_start": e.date_start.isoformat() if e.date_start else None, "is_official": e.status == "confirmed", "session_year": e.session_year}
            )
    return {
        "today_sessions": [
            {"id": s.id, "title": s.title, "start_at": s.start_at.isoformat(), "end_at": s.end_at.isoformat(), "status": s.status, "mandatory": s.mandatory, "source": s.source}
            for s in sessions
        ],
        "preparations": [
            {"id": p.id, "title": p.title, "minutes": p.minutes, "scheduled_date": p.scheduled_date.isoformat(), "overdue": p.scheduled_date < today(), "mandatory": p.mandatory}
            for p in preps
        ],
        "assignments": [_assignment_brief(db, a, student.id) for a in assignments],
        "official_exams": official,
        "unread_notifications": db.scalar(select(func.count(Notification.id)).where(Notification.user_id == student.id, Notification.read.is_(False))),
        "progress": student_progress(db, student),
        "revision": recommendations(db, student),
    }


@router.get("/dashboard/parent")
def dashboard_parent(parent: User = Depends(require_roles("parent")), db: Session = Depends(get_db)):
    children = []
    for cid in accepted_children_ids(db, parent.id):
        child = db.get(User, cid)
        prog = student_progress(db, child)
        class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == cid)))
        rates = [s["success_rate"] for s in prog["subjects"] if s["success_rate"] is not None]
        children.append(
            {
                "id": child.id,
                "full_name": child.full_name,
                "level": child.level,
                "average_success_rate": round(sum(rates) / len(rates), 2) if rates else None,
                "sessions": prog["sessions"],
                "preparations": prog["preparations"],
                "weak_lessons": prog["weak_lessons"][:3],
                "upcoming_assignments": [_assignment_brief(db, a, cid) for a in upcoming_assignments_for(db, class_ids, days=14)[:3]],
            }
        )
    return {"children": children}


@router.get("/dashboard/teacher")
def dashboard_teacher(teacher: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    classes = db.scalars(select(SchoolClass).where(SchoolClass.id.in_(teacher_class_ids(db, teacher.id) or [0])).order_by(SchoolClass.name)).all()
    subject = db.get(Subject, teacher.subject_id) if teacher.subject_id else None
    upcoming = db.scalars(
        select(Assignment).where(Assignment.teacher_id == teacher.id, Assignment.due_at >= utcnow()).order_by(Assignment.due_at).limit(5)
    ).all()
    out = []
    for a in upcoming:
        preps = db.scalars(select(AssignmentPreparation).where(AssignmentPreparation.assignment_id == a.id)).all()
        c = db.get(SchoolClass, a.class_id)
        out.append(
            {
                "id": a.id, "title": a.title, "class_name": c.name, "due_at": a.due_at.isoformat(),
                "prep_total": len(preps), "prep_done": sum(1 for p in preps if p.status == "done"),
            }
        )
    return {
        "classes": [
            {
                "id": c.id, "name": c.name, "join_code": c.join_code, "is_owner": c.teacher_id == teacher.id,
                "my_subject_id": teacher_subject_in_class(db, teacher.id, c.id),
                "member_count": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.class_id == c.id)),
            }
            for c in classes
        ],
        "subject": {"id": subject.id, "name": subject.name} if subject else None,
        "upcoming_assignments": out,
    }
