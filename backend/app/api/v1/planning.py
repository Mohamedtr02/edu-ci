from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import CONSTRAINT_KINDS
from app.core.deps import get_current_user
from app.core.time import NaiveDT, utcnow
from app.db.session import get_db
from app.models import AssignmentPreparation, PlanningConstraint, StudySession, Subject, User, WeeklyGoal
from app.services.access import accepted_parent_ids, can_plan_for_student, resolve_student
from app.services.notifications import notify
from app.services.planner import find_conflicts, propose_plan

router = APIRouter(prefix="/planning", tags=["planning"])


def _session_out(db: Session, s: StudySession) -> dict:
    subject = db.get(Subject, s.subject_id) if s.subject_id else None
    return {
        "id": s.id,
        "student_id": s.student_id,
        "title": s.title,
        "note": s.note,
        "subject_id": s.subject_id,
        "subject_name": subject.name if subject else None,
        "prep_id": s.prep_id,
        "start_at": s.start_at.isoformat(),
        "end_at": s.end_at.isoformat(),
        "status": s.status,
        "source": s.source,
        "mandatory": s.mandatory,
        "late": s.status == "planned" and s.end_at < utcnow(),
    }


def _validate_times(start: datetime, end: datetime) -> None:
    if end <= start:
        raise HTTPException(status_code=422, detail="L'heure de fin doit être après l'heure de début.")
    if start.date() != end.date():
        raise HTTPException(status_code=422, detail="Une séance doit commencer et finir le même jour.")
    if (end - start) > timedelta(hours=4):
        raise HTTPException(status_code=422, detail="Une séance ne peut pas dépasser 4 heures. Prévois des pauses.")


def _conflict_response(conflicts: list[dict]) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": "Ce créneau entre en conflit avec d'autres éléments de ton planning.",
            "conflicts": conflicts,
        },
    )


class SessionIn(BaseModel):
    student_id: int | None = None
    title: str = Field(min_length=2, max_length=160)
    subject_id: int | None = None
    start_at: NaiveDT
    end_at: NaiveDT
    note: str = ""
    mandatory: bool = False
    force: bool = False


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    note: str | None = None
    start_at: NaiveDT | None = None
    end_at: NaiveDT | None = None
    status: str | None = Field(default=None, pattern="^(planned|done)$")
    force: bool = False


@router.get("/sessions")
def list_sessions(
    student_id: int | None = None,
    start: NaiveDT | None = None,
    end: NaiveDT | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    student = resolve_student(db, user, student_id)
    q = select(StudySession).where(StudySession.student_id == student.id).order_by(StudySession.start_at)
    if start:
        q = q.where(StudySession.end_at >= start)
    if end:
        q = q.where(StudySession.start_at <= end)
    return [_session_out(db, s) for s in db.scalars(q)]


@router.post("/sessions", status_code=201)
def create_session(data: SessionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, data.student_id, plan=True)
    _validate_times(data.start_at, data.end_at)
    if data.subject_id and db.get(Subject, data.subject_id) is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    imposed_by_parent = user.role == "parent"
    conflicts = find_conflicts(db, student.id, data.start_at, data.end_at)
    if conflicts and not data.force:
        return _conflict_response(conflicts)
    s = StudySession(
        student_id=student.id,
        subject_id=data.subject_id,
        title=data.title.strip(),
        note=data.note,
        start_at=data.start_at,
        end_at=data.end_at,
        source="parent" if imposed_by_parent else "self",
        mandatory=data.mandatory if imposed_by_parent else False,
        created_by=user.id,
    )
    db.add(s)
    if imposed_by_parent:
        notify(
            db,
            [student.id],
            "Nouveau créneau de travail",
            f"{user.full_name} a ajouté « {s.title} » le {s.start_at:%d/%m à %H:%M}.",
            link="/planning",
        )
    db.commit()
    return _session_out(db, s)


def _editable_session(db: Session, user: User, session_id: int) -> StudySession:
    s = db.get(StudySession, session_id)
    if s is None or not can_plan_for_student(db, user, s.student_id):
        raise HTTPException(status_code=404, detail="Séance introuvable.")
    return s


@router.patch("/sessions/{session_id}")
def update_session(session_id: int, data: SessionPatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _editable_session(db, user, session_id)
    parent_locked = s.mandatory and s.source == "parent" and user.role == "student"
    moving = data.start_at is not None or data.end_at is not None
    if parent_locked and (moving or data.title is not None):
        raise HTTPException(
            status_code=403,
            detail="Ce créneau est imposé par ton parent. Tu peux le marquer comme fait ou lui demander de le modifier.",
        )
    new_start = data.start_at or s.start_at
    new_end = data.end_at or s.end_at
    if moving:
        _validate_times(new_start, new_end)
        conflicts = find_conflicts(db, s.student_id, new_start, new_end, exclude_session_id=s.id)
        if conflicts and not data.force:
            return _conflict_response(conflicts)
        s.start_at, s.end_at = new_start, new_end
    if data.title is not None:
        s.title = data.title.strip()
    if data.note is not None:
        s.note = data.note
    if data.status is not None:
        s.status = data.status
        if s.prep_id:
            prep = db.get(AssignmentPreparation, s.prep_id)
            if prep:
                prep.status = "done" if data.status == "done" else "pending"
                prep.completed_at = utcnow() if data.status == "done" else None
    db.commit()
    return _session_out(db, s)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _editable_session(db, user, session_id)
    if s.mandatory and s.source == "parent" and user.role == "student":
        raise HTTPException(status_code=403, detail="Ce créneau est imposé par ton parent. Demande-lui de le retirer.")
    db.delete(s)
    db.commit()


@router.post("/sessions/{session_id}/request-change")
def request_change(session_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """L'élève demande à son parent une nouvelle organisation d'un créneau imposé."""
    s = _editable_session(db, user, session_id)
    if user.role != "student":
        raise HTTPException(status_code=403, detail="Réservé à l'élève.")
    notify(
        db,
        accepted_parent_ids(db, user.id),
        "Demande de changement de créneau",
        f"{user.full_name} demande de modifier « {s.title} » ({s.start_at:%d/%m à %H:%M}).",
        link="/planning",
    )
    db.commit()
    return {"detail": "Demande envoyée à tes parents."}


# --- Contraintes et disponibilités ------------------------------------------------------------


class ConstraintIn(BaseModel):
    student_id: int | None = None
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time
    kind: str
    label: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def check(self):
        if self.kind not in CONSTRAINT_KINDS:
            raise ValueError("Type de plage inconnu.")
        if self.end_time <= self.start_time:
            raise ValueError("L'heure de fin doit être après l'heure de début.")
        return self


def _constraint_out(c: PlanningConstraint) -> dict:
    return {
        "id": c.id,
        "weekday": c.weekday,
        "start_time": c.start_time.strftime("%H:%M"),
        "end_time": c.end_time.strftime("%H:%M"),
        "kind": c.kind,
        "label": c.label,
    }


@router.get("/constraints")
def list_constraints(student_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, student_id)
    rows = db.scalars(
        select(PlanningConstraint)
        .where(PlanningConstraint.student_id == student.id)
        .order_by(PlanningConstraint.weekday, PlanningConstraint.start_time)
    )
    return [_constraint_out(c) for c in rows]


@router.post("/constraints", status_code=201)
def add_constraint(data: ConstraintIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, data.student_id, plan=True)
    c = PlanningConstraint(
        student_id=student.id,
        weekday=data.weekday,
        start_time=data.start_time,
        end_time=data.end_time,
        kind=data.kind,
        label=data.label.strip(),
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    return _constraint_out(c)


@router.delete("/constraints/{constraint_id}", status_code=204)
def delete_constraint(constraint_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = db.get(PlanningConstraint, constraint_id)
    if c is None or not can_plan_for_student(db, user, c.student_id):
        raise HTTPException(status_code=404, detail="Plage introuvable.")
    db.delete(c)
    db.commit()


# --- Objectif hebdomadaire ----------------------------------------------------------------------


class GoalIn(BaseModel):
    student_id: int | None = None
    sessions_per_week: int = Field(ge=1, le=21)


@router.get("/goal")
def get_goal(student_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, student_id)
    g = db.scalar(select(WeeklyGoal).where(WeeklyGoal.student_id == student.id))
    return {"sessions_per_week": g.sessions_per_week if g else None, "set_by_parent": bool(g and g.set_by and g.set_by != student.id)}


@router.put("/goal")
def set_goal(data: GoalIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, data.student_id, plan=True)
    g = db.scalar(select(WeeklyGoal).where(WeeklyGoal.student_id == student.id))
    if g and g.set_by and g.set_by != user.id and user.role == "student":
        raise HTTPException(status_code=403, detail="Cet objectif a été fixé par ton parent.")
    if g is None:
        g = WeeklyGoal(student_id=student.id, sessions_per_week=data.sessions_per_week, set_by=user.id)
        db.add(g)
    else:
        g.sessions_per_week = data.sessions_per_week
        g.set_by = user.id
    if user.role == "parent":
        notify(db, [student.id], "Objectif hebdomadaire", f"Ton objectif est de {data.sessions_per_week} séances par semaine.", link="/planning")
    db.commit()
    return {"sessions_per_week": g.sessions_per_week}


# --- Planning automatique -----------------------------------------------------------------------


class AutoIn(BaseModel):
    student_id: int | None = None
    horizon_days: int = Field(default=7, ge=1, le=28)
    session_minutes: int = Field(default=45, ge=15, le=120)
    weekly_goal: int | None = Field(default=None, ge=1, le=21)
    dry_run: bool = True


@router.post("/auto")
def auto_plan(data: AutoIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = resolve_student(db, user, data.student_id, plan=True)
    result = propose_plan(
        db,
        student,
        start=utcnow(),
        horizon_days=data.horizon_days,
        session_minutes=data.session_minutes,
        weekly_goal=data.weekly_goal,
    )
    if result["error"] == "no_availability":
        raise HTTPException(
            status_code=422,
            detail="Indique d'abord tes disponibilités (jours et heures où tu peux travailler).",
        )
    if data.dry_run:
        return {"saved": False, **result}
    created = []
    for p in result["sessions"]:
        s = StudySession(
            student_id=student.id,
            subject_id=p["subject_id"],
            prep_id=p["prep_id"],
            title=p["title"],
            note=p["reason"],
            start_at=datetime.fromisoformat(p["start_at"]),
            end_at=datetime.fromisoformat(p["end_at"]),
            source=p["source"],
            mandatory=p["mandatory"],
            created_by=user.id,
        )
        db.add(s)
        created.append(s)
    db.commit()
    return {"saved": True, "sessions": [_session_out(db, s) for s in created], "unplaced": result["unplaced"]}
