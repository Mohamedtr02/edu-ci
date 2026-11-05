from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_roles, require_verified
from app.db.session import get_db
from app.models import ParentStudentLink, User
from app.services.notifications import notify

router = APIRouter(prefix="/links", tags=["parents"])


class LinkRequest(BaseModel):
    student_email: EmailStr


@router.post("", status_code=202)
def request_link(data: LinkRequest, parent: User = Depends(require_roles("parent")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Le parent demande l'association. Réponse identique que le compte existe ou non (pas d'énumération)."""
    student = db.scalar(select(User).where(User.email == data.student_email.lower(), User.role == "student"))
    if student and student.is_active:
        link = db.scalar(
            select(ParentStudentLink).where(
                ParentStudentLink.parent_id == parent.id, ParentStudentLink.student_id == student.id
            )
        )
        if link is None:
            db.add(ParentStudentLink(parent_id=parent.id, student_id=student.id))
            notify(
                db,
                [student.id],
                "Demande d'association parent",
                f"{parent.full_name} souhaite suivre ta progression. Accepte ou refuse dans ton espace.",
                link="/family",
            )
            db.commit()
    return {"detail": "Si un compte élève existe avec cette adresse, il recevra ta demande."}


@router.get("")
def my_links(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "parent":
        rows = db.execute(
            select(ParentStudentLink, User)
            .join(User, User.id == ParentStudentLink.student_id)
            .where(ParentStudentLink.parent_id == user.id)
        ).all()
        return [
            {"id": l.id, "status": l.status, "student_id": u.id, "name": u.full_name, "level": u.level}
            for l, u in rows
        ]
    if user.role == "student":
        rows = db.execute(
            select(ParentStudentLink, User)
            .join(User, User.id == ParentStudentLink.parent_id)
            .where(ParentStudentLink.student_id == user.id)
        ).all()
        return [{"id": l.id, "status": l.status, "parent_id": u.id, "name": u.full_name} for l, u in rows]
    return []


@router.post("/{link_id}/accept")
def accept(link_id: int, student: User = Depends(require_roles("student")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    link = db.get(ParentStudentLink, link_id)
    if link is None or link.student_id != student.id:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    link.status = "accepted"
    notify(db, [link.parent_id], "Association acceptée", f"{student.full_name} a accepté ta demande.", link="/dashboard")
    db.commit()
    return {"id": link.id, "status": link.status}


@router.delete("/{link_id}", status_code=204)
def remove(link_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    link = db.scalar(
        select(ParentStudentLink).where(
            ParentStudentLink.id == link_id,
            or_(ParentStudentLink.parent_id == user.id, ParentStudentLink.student_id == user.id),
        )
    )
    if link is None:
        raise HTTPException(status_code=404, detail="Association introuvable.")
    db.delete(link)
    db.commit()
