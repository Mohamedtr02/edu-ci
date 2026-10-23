from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import OFFICIAL_EXAMS
from app.core.deps import require_roles
from app.db.session import get_db
from app.models import OfficialExamDate, User
from app.services.notifications import notify

router = APIRouter(prefix="/official-exams", tags=["examens officiels"])

# Niveaux concernés par chaque examen (pour les notifications de changement de date).
EXAM_LEVELS = {"BEPC": ["3e"], "BAC": ["Tle"], "CEPE": []}


class OfficialIn(BaseModel):
    exam: str
    label: str = Field(min_length=3, max_length=160)
    session_year: int = Field(ge=2024, le=2100)
    date_start: date | None = None
    date_end: date | None = None
    status: str = Field(default="unconfirmed", pattern="^(confirmed|unconfirmed)$")
    source_name: str = ""
    source_url: str = ""

    @model_validator(mode="after")
    def check(self):
        if self.exam not in OFFICIAL_EXAMS:
            raise ValueError("Examen inconnu.")
        if self.date_start and self.date_end and self.date_end < self.date_start:
            raise ValueError("La date de fin précède la date de début.")
        if self.status == "confirmed":
            if not self.date_start:
                raise ValueError("Une date confirmée doit avoir une date de début.")
            if not self.source_url.startswith(("http://", "https://")):
                raise ValueError("Une date confirmée doit citer une source officielle (URL).")
        return self


def _out(e: OfficialExamDate) -> dict:
    return {
        "id": e.id,
        "exam": e.exam,
        "label": e.label,
        "session_year": e.session_year,
        "date_start": e.date_start.isoformat() if e.date_start else None,
        "date_end": e.date_end.isoformat() if e.date_end else None,
        "is_official": e.status == "confirmed",
        "status": e.status,
        "status_label": "Confirmée par une source officielle" if e.status == "confirmed" else "À confirmer — ne pas considérer comme officielle",
        "source_name": e.source_name,
        "source_url": e.source_url,
        "updated_at": e.updated_at.isoformat(),
    }


@router.get("")
def list_official(exam: str | None = None, year: int | None = None, db: Session = Depends(get_db)):
    q = select(OfficialExamDate).order_by(OfficialExamDate.session_year.desc(), OfficialExamDate.exam)
    if exam:
        q = q.where(OfficialExamDate.exam == exam)
    if year:
        q = q.where(OfficialExamDate.session_year == year)
    return [_out(e) for e in db.scalars(q)]


@router.post("", status_code=201)
def create_official(data: OfficialIn, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    e = OfficialExamDate(**data.model_dump(), verified_by=admin.id if data.status == "confirmed" else None)
    db.add(e)
    db.commit()
    return _out(e)


@router.put("/{exam_id}")
def update_official(exam_id: int, data: OfficialIn, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    e = db.get(OfficialExamDate, exam_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Entrée introuvable.")
    changed = (e.date_start, e.date_end, e.status) != (data.date_start, data.date_end, data.status)
    for k, v in data.model_dump().items():
        setattr(e, k, v)
    e.verified_by = admin.id if data.status == "confirmed" else None
    if changed:
        levels = EXAM_LEVELS.get(e.exam, [])
        if levels:
            ids = list(db.scalars(select(User.id).where(User.role == "student", User.level.in_(levels))))
            when = f"{e.date_start:%d/%m/%Y}" if e.date_start else "date à confirmer"
            notify(db, ids, f"{e.exam} {e.session_year} : mise à jour", f"{e.label} — {when}.", link="/exams")
    db.commit()
    return _out(e)


@router.delete("/{exam_id}", status_code=204)
def delete_official(exam_id: int, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    e = db.get(OfficialExamDate, exam_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Entrée introuvable.")
    db.delete(e)
    db.commit()
