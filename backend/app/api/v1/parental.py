"""Autorisations parentales : le parent fixe ses règles pour chaque enfant associé ; l'élève les voit (transparence)."""
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import ParentalControl, User
from app.services import audit, parental
from app.services.access import accepted_children_ids
from app.services.notifications import notify

router = APIRouter(prefix="/parental", tags=["parents"])
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ControlIn(BaseModel):
    start_time: str | None = None
    end_time: str | None = None
    daily_minutes: int | None = Field(default=None, ge=15, le=720)
    share_results_with_school: bool = True

    @field_validator("start_time", "end_time")
    @classmethod
    def hhmm(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if not HHMM.match(v):
            raise ValueError("Heure au format HH:MM.")
        return v


def _out(c: ParentalControl | None) -> dict:
    return {"start_time": c.start_time if c else None, "end_time": c.end_time if c else None,
            "daily_minutes": c.daily_minutes if c else None, "share_results_with_school": c.share_results_with_school if c else True}


@router.get("/status")
def my_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """État pour l'élève connecté (toujours accessible, même quand l'accès est bloqué)."""
    if user.role != "student":
        return {"allowed": True, "reason": None}
    return parental.status(db, user)


def _child(db: Session, parent: User, student_id: int) -> User:
    if student_id not in accepted_children_ids(db, parent.id):
        raise HTTPException(status_code=404, detail="Enfant introuvable parmi tes enfants associés.")
    return db.get(User, student_id)


@router.get("/{student_id}")
def get_controls(student_id: int, parent: User = Depends(require_roles("parent")), db: Session = Depends(get_db)):
    child = _child(db, parent, student_id)
    mine = db.scalar(select(ParentalControl).where(ParentalControl.parent_id == parent.id, ParentalControl.student_id == child.id))
    s = parental.status(db, child)
    return {"mine": _out(mine), "effective": {k: s[k] for k in ("windows", "daily_minutes", "share_results_with_school")},
            "minutes_used_today": s["minutes_used"], "allowed_now": s["allowed"]}


@router.put("/{student_id}")
def set_controls(student_id: int, data: ControlIn, parent: User = Depends(require_roles("parent")), db: Session = Depends(get_db)):
    child = _child(db, parent, student_id)
    if bool(data.start_time) != bool(data.end_time):
        raise HTTPException(status_code=422, detail="Indique l'heure de début et l'heure de fin, ou aucune des deux.")
    if data.start_time and data.start_time == data.end_time:
        raise HTTPException(status_code=422, detail="L'heure de fin doit différer de l'heure de début.")
    c = db.scalar(select(ParentalControl).where(ParentalControl.parent_id == parent.id, ParentalControl.student_id == child.id))
    if c is None:
        c = ParentalControl(parent_id=parent.id, student_id=child.id)
        db.add(c)
    c.start_time, c.end_time, c.daily_minutes = data.start_time, data.end_time, data.daily_minutes
    c.share_results_with_school, c.updated_at = data.share_results_with_school, utcnow()
    audit.record(db, parent, "parental.updated", child, "", **_out(c))
    notify(db, [child.id], "Autorisations parentales", f"{parent.full_name} a mis à jour tes autorisations. Elles sont visibles dans « Parents ».",
           link="/family")
    db.commit()
    return _out(c)
