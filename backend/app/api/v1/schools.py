"""Établissements, côté enseignants : inscription d'un établissement, adhésion par code, gestion par son administrateur."""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.classes import _new_code
from app.core.config import settings
from app.core.constants import level_label
from app.core.deps import require_roles, require_verified
from app.db.session import get_db
from app.models import ClassMembership, School, SchoolClass, SchoolMember, User
from app.services import audit
from app.services.access import school_admin_school_ids
from app.services.mailer import link as site_link
from app.services.mailer import send_safely
from app.services.notifications import notify

router = APIRouter(prefix="/schools", tags=["établissements"])
teacher_only = require_roles("teacher")


class SchoolRequestIn(BaseModel):
    name: str = Field(min_length=3, max_length=160)
    city: str = Field(min_length=2, max_length=80)
    region: str = Field(default="", max_length=80)
    contact_phone: str = Field(default="", max_length=40)
    message: str = Field(default="", max_length=2000)


class CodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=12)


class RoleIn(BaseModel):
    role: str = Field(pattern="^(teacher|admin)$")


def _school_out(s: School) -> dict:
    return {"id": s.id, "name": s.name, "city": s.city, "region": s.region, "status": s.status,
            "created_at": s.created_at.isoformat(), "decision_note": s.decision_note}


def _admin_ids(db: Session, school_id: int) -> list[int]:
    return list(db.scalars(select(SchoolMember.user_id).where(SchoolMember.school_id == school_id, SchoolMember.role == "admin",
                                                              SchoolMember.status == "active")))


def managed_school(db: Session, user: User, school_id: int) -> School:
    """Établissement actif que l'utilisateur administre ; sinon introuvable (aucune information sur les autres)."""
    if school_id not in school_admin_school_ids(db, user.id):
        raise HTTPException(status_code=404, detail="Établissement introuvable.")
    return db.get(School, school_id)


@router.post("/requests", status_code=201)
def request_school(data: SchoolRequestIn, background: BackgroundTasks, user: User = Depends(teacher_only),
                   _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Inscription d'un établissement : vérifiée par l'administration Edu-CI avant activation."""
    pending = db.scalar(select(func.count(School.id)).where(School.requested_by == user.id, School.status == "pending")) or 0
    if pending >= 2:
        raise HTTPException(status_code=429, detail="Tu as déjà des demandes en cours d'examen.")
    s = School(name=data.name.strip(), city=data.city.strip(), region=data.region.strip(), contact_phone=data.contact_phone.strip(),
               message=data.message.strip(), requested_by=user.id)
    db.add(s)
    db.flush()
    db.add(SchoolMember(school_id=s.id, user_id=user.id, role="admin", status="pending"))
    audit.record(db, user, "school.requested", user, "", target_label=f"Établissement {s.name} ({s.city})", school_id=s.id)
    admins = list(db.scalars(select(User.id).where(User.role == "admin", User.is_active.is_(True))))
    notify(db, admins, "Nouvel établissement à vérifier", f"{s.name} ({s.city}), demandé par {user.full_name}.", link="/admin/schools")
    db.commit()
    inbox = settings.support_email or settings.smtp_from
    if inbox:
        background.add_task(send_safely, inbox, f"[Edu-CI] Établissement à vérifier : {s.name}",
                            f"{user.full_name} ({user.email}) demande l'inscription de :\n\n{s.name}\n{s.city} {s.region}\n"
                            f"Téléphone : {s.contact_phone or '—'}\n\n{s.message}\n\nÀ examiner : {site_link('/admin/schools')}",
                            user.email)
    return {**_school_out(s), "detail": "Demande envoyée. L'équipe Edu-CI va vérifier l'établissement (un appel est possible)."}


@router.get("/mine")
def my_schools(user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    rows = db.execute(select(SchoolMember, School).join(School, School.id == SchoolMember.school_id)
                      .where(SchoolMember.user_id == user.id, School.deleted_at.is_(None)).order_by(School.name)).all()
    out = []
    for m, s in rows:
        item = {**_school_out(s), "my_role": m.role, "my_status": m.status}
        if m.role == "admin" and m.status == "active" and s.status == "active":
            item["teacher_code"] = s.teacher_code
        out.append(item)
    return out


@router.post("/join")
def join_school(data: CodeIn, user: User = Depends(teacher_only), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """L'enseignant demande à rejoindre l'établissement avec son code ; un administrateur de l'établissement valide."""
    s = db.scalar(select(School).where(School.teacher_code == data.code.strip().upper(), School.status == "active", School.deleted_at.is_(None)))
    if s is None:
        raise HTTPException(status_code=404, detail="Code d'établissement invalide.")
    if db.scalar(select(SchoolMember.id).where(SchoolMember.school_id == s.id, SchoolMember.user_id == user.id)) is None:
        db.add(SchoolMember(school_id=s.id, user_id=user.id, role="teacher", status="pending"))
        notify(db, _admin_ids(db, s.id), "Enseignant à valider", f"{user.full_name} demande à rejoindre {s.name}.", link="/school")
        db.commit()
    return {**_school_out(s), "detail": f"Demande envoyée à l'administrateur de {s.name}."}


@router.get("/{school_id}")
def school_detail(school_id: int, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    members = db.execute(select(SchoolMember, User).join(User, User.id == SchoolMember.user_id)
                         .where(SchoolMember.school_id == s.id).order_by(SchoolMember.status.desc(), User.full_name)).all()
    classes = db.scalars(select(SchoolClass).where(SchoolClass.school_id == s.id, SchoolClass.deleted_at.is_(None)).order_by(SchoolClass.name)).all()
    owners = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_({c.teacher_id for c in classes} or {0})))}
    return {
        **_school_out(s), "teacher_code": s.teacher_code,
        "members": [{"user_id": u.id, "full_name": u.full_name, "email": u.email, "role": m.role, "status": m.status} for m, u in members],
        "classes": [{"id": c.id, "name": c.name, "level_label": level_label(c.level, c.serie), "status": c.school_status,
                     "owner": owners.get(c.teacher_id, ""),
                     "member_count": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.class_id == c.id))}
                    for c in classes],
    }


def _member(db: Session, school: School, user_id: int) -> SchoolMember:
    m = db.scalar(select(SchoolMember).where(SchoolMember.school_id == school.id, SchoolMember.user_id == user_id))
    if m is None:
        raise HTTPException(status_code=404, detail="Membre introuvable.")
    return m


@router.post("/{school_id}/members/{user_id}/approve")
def approve_member(school_id: int, user_id: int, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    m.status = "active"
    target = db.get(User, user_id)
    audit.record(db, user, "school.member_approved", target, "", school_id=s.id)
    notify(db, [user_id], "Adhésion acceptée", f"Tu fais partie de {s.name}. Tu peux y rattacher tes classes.", link="/school")
    db.commit()
    return {"detail": "Enseignant validé."}


@router.post("/{school_id}/members/{user_id}/role")
def set_role(school_id: int, user_id: int, data: RoleIn, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    if m.status != "active":
        raise HTTPException(status_code=409, detail="Valide d'abord l'adhésion de cet enseignant.")
    if m.role == "admin" and data.role != "admin" and len(_admin_ids(db, s.id)) <= 1:
        raise HTTPException(status_code=409, detail="L'établissement doit garder au moins un administrateur.")
    m.role = data.role
    audit.record(db, user, "school.member_role", db.get(User, user_id), "", school_id=s.id, role=data.role)
    db.commit()
    return {"detail": "Rôle modifié."}


@router.delete("/{school_id}/members/{user_id}", status_code=204)
def remove_member(school_id: int, user_id: int, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    """Refus d'une demande, ou départ d'un enseignant : ses accès à l'établissement sont retirés, ses classes restent rattachées."""
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    if m.role == "admin" and m.status == "active" and len(_admin_ids(db, s.id)) <= 1:
        raise HTTPException(status_code=409, detail="L'établissement doit garder au moins un administrateur.")
    audit.record(db, user, "school.member_removed", db.get(User, user_id), "", school_id=s.id, was=m.status)
    db.delete(m)
    db.commit()


@router.post("/{school_id}/classes/{class_id}/approve")
def approve_class(school_id: int, class_id: int, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    c = db.get(SchoolClass, class_id)
    if c is None or c.school_id != s.id or c.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    c.school_status = "approved"
    audit.record(db, user, "class.school_approved", None, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=s.id)
    notify(db, [c.teacher_id], "Classe rattachée", f"{c.name} fait maintenant partie de {s.name}.", link="/classes")
    db.commit()
    return {"detail": "Classe rattachée."}


@router.post("/{school_id}/code")
def regenerate_code(school_id: int, user: User = Depends(teacher_only), db: Session = Depends(get_db)):
    """Nouveau code (ancien code divulgué) : l'ancien ne marche plus, les membres actuels restent membres."""
    s = managed_school(db, user, school_id)
    s.teacher_code = _new_code(db)
    audit.record(db, user, "school.code_regenerated", None, "", target_label=f"Établissement {s.name}", school_id=s.id)
    db.commit()
    return {"teacher_code": s.teacher_code}
