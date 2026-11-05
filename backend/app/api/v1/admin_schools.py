"""Établissements, côté administration Edu-CI : vérification des demandes, suspension, corbeille, administrateurs."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.classes import _new_code
from app.core.deps import require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import School, SchoolClass, SchoolMember, User
from app.services import audit
from app.services.lifecycle import DELETION_DAYS, purge_due
from app.services.notifications import notify

router = APIRouter(prefix="/admin/schools", tags=["administration"])
admin_only = require_roles("admin")


class ReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(min_length=5, max_length=2000)


class DeleteIn(ReasonIn):
    confirm: str = Field(min_length=1, max_length=160)  # nom exact de l'établissement


class AdminIn(ReasonIn):
    email: EmailStr


def _label(s: School) -> str:
    return f"Établissement {s.name} ({s.city})"


def _out(db: Session, s: School) -> dict:
    requester = db.get(User, s.requested_by) if s.requested_by else None
    return {
        "id": s.id, "name": s.name, "city": s.city, "region": s.region, "contact_phone": s.contact_phone, "message": s.message,
        "status": s.status, "teacher_code": s.teacher_code, "decision_note": s.decision_note,
        "requested_by": audit.label(requester), "created_at": s.created_at.isoformat(),
        "requester_role": requester.role if requester else None,
        "requester_verified": bool(requester and requester.email_verified),
        "deleted_at": s.deleted_at.isoformat() if s.deleted_at else None,
        "purge_at": (s.deleted_at + timedelta(days=DELETION_DAYS)).isoformat() if s.deleted_at else None,
        "members": db.scalar(select(func.count(SchoolMember.id)).where(SchoolMember.school_id == s.id, SchoolMember.status == "active")),
        "classes": db.scalar(select(func.count(SchoolClass.id)).where(SchoolClass.school_id == s.id, SchoolClass.school_status == "approved")),
    }


def _school(db: Session, school_id: int) -> School:
    s = db.get(School, school_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Établissement introuvable.")
    return s


@router.get("")
def schools(status: str | None = None, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    purge_due(db)
    q = select(School).order_by(School.status != "pending", School.name)
    if status == "trash":
        q = q.where(School.deleted_at.is_not(None))
    else:
        q = q.where(School.deleted_at.is_(None))
        if status:
            q = q.where(School.status == status)
    return [_out(db, s) for s in db.scalars(q)]


@router.post("/{school_id}/decide")
def decide(school_id: int, data: DecisionIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = _school(db, school_id)
    if s.status != "pending" or s.deleted_at:
        raise HTTPException(status_code=409, detail="Demande déjà traitée.")
    requester = db.get(User, s.requested_by) if s.requested_by else None
    if data.approve and requester is not None and not requester.email_verified:
        raise HTTPException(status_code=409, detail="Le demandeur n'a pas encore confirmé son adresse e-mail.")
    s.status, s.decision_note, s.decided_at = ("active" if data.approve else "refused"), data.note.strip(), utcnow()
    if data.approve:
        s.teacher_code = _new_code(db)
        for m in db.scalars(select(SchoolMember).where(SchoolMember.school_id == s.id, SchoolMember.role == "admin")):
            m.status = "active"
    audit.record(db, admin, "school.approved" if data.approve else "school.refused", None, data.note, target_label=_label(s), school_id=s.id)
    if s.requested_by:
        notify(db, [s.requested_by], "Établissement validé" if data.approve else "Demande d'établissement refusée",
               f"{s.name} : {data.note.strip()}", link="/school")
    db.commit()
    return _out(db, s)


@router.post("/{school_id}/suspend")
def suspend(school_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Suspendu : ses administrateurs perdent l'accès à la gestion ; classes, enseignants et élèves continuent normalement."""
    s = _school(db, school_id)
    if s.status != "active":
        raise HTTPException(status_code=409, detail="Seul un établissement actif peut être suspendu.")
    s.status = "suspended"
    audit.record(db, admin, "school.suspended", None, data.reason, target_label=_label(s), school_id=s.id)
    db.commit()
    return _out(db, s)


@router.post("/{school_id}/reactivate")
def reactivate(school_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = _school(db, school_id)
    if s.status != "suspended":
        raise HTTPException(status_code=409, detail="Cet établissement n'est pas suspendu.")
    s.status = "active"
    audit.record(db, admin, "school.reactivated", None, data.reason, target_label=_label(s), school_id=s.id)
    db.commit()
    return _out(db, s)


@router.post("/{school_id}/delete")
def delete(school_id: int, data: DeleteIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Corbeille : l'établissement disparaît, restaurable 30 jours. Classes et comptes ne sont jamais supprimés :
    à l'effacement définitif, les classes redeviennent indépendantes."""
    s = _school(db, school_id)
    if s.deleted_at:
        raise HTTPException(status_code=409, detail="Déjà dans la corbeille.")
    if data.confirm.strip().lower() != s.name.strip().lower():
        raise HTTPException(status_code=422, detail="La confirmation ne correspond pas au nom de l'établissement.")
    s.deleted_at = utcnow()
    audit.record(db, admin, "school.trashed", None, data.reason, target_label=_label(s), school_id=s.id)
    db.commit()
    return _out(db, s)


@router.post("/{school_id}/restore")
def restore(school_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = _school(db, school_id)
    if not s.deleted_at:
        raise HTTPException(status_code=409, detail="Cet établissement n'est pas dans la corbeille.")
    s.deleted_at = None
    audit.record(db, admin, "school.restored", None, data.reason, target_label=_label(s), school_id=s.id)
    db.commit()
    return _out(db, s)


@router.post("/{school_id}/admins")
def add_admin(school_id: int, data: AdminIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Nomme un administrateur d'établissement (compte enseignant ou d'administration d'établissement existant),
    par exemple après le départ du précédent."""
    s = _school(db, school_id)
    u = db.scalar(select(User).where(User.email == data.email.lower(), User.role.in_(("teacher", "school_admin")),
                                     User.is_active.is_(True)))
    if u is None:
        raise HTTPException(status_code=404, detail="Aucun compte enseignant ou administrateur d'établissement actif avec cette adresse.")
    m = db.scalar(select(SchoolMember).where(SchoolMember.school_id == s.id, SchoolMember.user_id == u.id))
    if m is None:
        m = SchoolMember(school_id=s.id, user_id=u.id)
        db.add(m)
    m.role, m.status = "admin", "active"
    audit.record(db, admin, "school.admin_added", u, data.reason, school_id=s.id)
    notify(db, [u.id], "Administrateur d'établissement", f"Tu administres maintenant {s.name}.", link="/school")
    db.commit()
    return _out(db, s)
