import re
import secrets
import unicodedata

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.auth import check_serie
from app.core import ratelimit
from app.core.config import settings
from app.core.constants import LEVELS
from app.core.deps import get_current_user, require_roles, require_verified
from app.core.security import hash_password
from app.core.time import utcnow
from app.db.session import get_db
from app.models import LinkRemovalRequest, ParentInvite, ParentStudentLink, School, User
from app.services import audit
from app.services.mailer import link as site_link
from app.services.mailer import send_safely
from app.services.notifications import notify

router = APIRouter(prefix="/links", tags=["parents"])


class LinkRequest(BaseModel):
    # Adresse e-mail du compte élève, ou identifiant d'un compte enfant (sans adresse).
    student_email: str = Field(min_length=3, max_length=255)


def find_student(db: Session, identifier: str) -> User | None:
    ident = identifier.strip().lower()
    col = User.email if "@" in ident else User.username
    return db.scalar(select(User).where(col == ident, User.role == "student"))


@router.post("", status_code=202)
def request_link(data: LinkRequest, parent: User = Depends(require_roles("parent")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Le parent demande l'association. Réponse identique que le compte existe ou non (pas d'énumération)."""
    student = find_student(db, data.student_email)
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
    return {"detail": "Si un compte élève existe avec cette adresse ou cet identifiant, il recevra ta demande."}


class InviteCodeIn(BaseModel):
    code: str = Field(min_length=10, max_length=20)


@router.post("/invite-code")
def redeem_invite(data: InviteCodeIn, request: Request, parent: User = Depends(require_roles("parent")),
                  _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Code remis par l'établissement de l'enfant : l'association est créée et acceptée d'office (l'établissement a vérifié la famille)."""
    from app.api.v1.schools import invite_hash

    ratelimit.hit(f"invite:{parent.id}", 10, 3600, "Trop d'essais. Réessaie dans une heure.")
    ratelimit.hit(f"invite-ip:{ratelimit.client_ip(request)}", 30, 3600, "Trop d'essais. Réessaie dans une heure.")
    inv = db.scalar(select(ParentInvite).where(ParentInvite.code_hash == invite_hash(data.code)))
    school = db.get(School, inv.school_id) if inv else None
    student = db.get(User, inv.student_id) if inv else None
    if (inv is None or inv.used_at is not None or inv.expires_at < utcnow() or school is None or school.status != "active"
            or school.deleted_at is not None or student is None or not student.is_active):
        raise HTTPException(status_code=400, detail="Code invalide, expiré ou déjà utilisé. Demande un nouveau code à l'établissement.")
    inv.used_at, inv.used_by = utcnow(), parent.id
    link = db.scalar(select(ParentStudentLink).where(ParentStudentLink.parent_id == parent.id, ParentStudentLink.student_id == student.id))
    if link is None:
        db.add(ParentStudentLink(parent_id=parent.id, student_id=student.id, status="accepted"))
    else:
        link.status = "accepted"
    audit.record(db, parent, "link.created_by_school_code", student, "", school_id=school.id, parent=audit.label(parent))
    notify(db, [student.id], "Parent associé", f"{parent.full_name} suit maintenant ta progression (code remis par {school.name}).",
           link="/family")
    db.commit()
    return {"detail": f"Tu es maintenant associé(e) à {student.full_name}.", "student_id": student.id}


@router.get("")
def my_links(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "parent":
        rows = db.execute(
            select(ParentStudentLink, User)
            .join(User, User.id == ParentStudentLink.student_id)
            .where(ParentStudentLink.parent_id == user.id)
        ).all()
        return [
            {"id": l.id, "status": l.status, "student_id": u.id, "name": u.full_name, "level": u.level,
             "username": u.username if u.managed_by_id == user.id else None,
             # le parent garde la main sur le mot de passe tant que l'enfant n'a pas sa propre adresse
             "can_reset_password": u.managed_by_id == user.id and not u.email}
            for l, u in rows
        ]
    if user.role == "student":
        rows = db.execute(
            select(ParentStudentLink, User)
            .join(User, User.id == ParentStudentLink.parent_id)
            .where(ParentStudentLink.student_id == user.id)
        ).all()
        pending = set(db.scalars(select(LinkRemovalRequest.link_id).where(
            LinkRemovalRequest.requested_by == user.id, LinkRemovalRequest.status == "pending")))
        return [{"id": l.id, "status": l.status, "parent_id": u.id, "name": u.full_name, "removal_requested": l.id in pending}
                for l, u in rows]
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


STUDENT_CANNOT_REMOVE = ("Un parent associé ne peut pas être retiré directement. Envoie une demande de retrait : "
                         "l'assistance Edu-CI l'examinera.")


@router.delete("/{link_id}", status_code=204)
def remove(link_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """L'élève peut refuser une demande en attente ; le parent peut retirer son propre accès (jamais celui d'un autre)."""
    link = db.scalar(
        select(ParentStudentLink).where(
            ParentStudentLink.id == link_id,
            or_(ParentStudentLink.parent_id == user.id, ParentStudentLink.student_id == user.id),
        )
    )
    if link is None:
        raise HTTPException(status_code=404, detail="Association introuvable.")
    if link.student_id == user.id and link.status == "accepted":
        raise HTTPException(status_code=403, detail=STUDENT_CANNOT_REMOVE)
    if link.parent_id == user.id and link.status == "accepted":
        student = db.get(User, link.student_id)
        audit.record(db, user, "link.removed_by_parent", student, "Retrait par le parent lui-même", parent=audit.label(user))
        notify(db, [link.student_id], "Association retirée", f"{user.full_name} ne suit plus ta progression.", link="/family")
    db.delete(link)
    db.commit()


class RemovalRequestIn(BaseModel):
    reason: str = Field(min_length=10, max_length=3000)
    confidential: bool = False


@router.post("/{link_id}/removal-request", status_code=201)
def request_removal(link_id: int, data: RemovalRequestIn, background: BackgroundTasks, student: User = Depends(require_roles("student")),
                    db: Session = Depends(get_db)):
    """Demande de retrait d'un parent, examinée par l'assistance. Le parent n'est jamais prévenu automatiquement."""
    link = db.get(ParentStudentLink, link_id)
    if link is None or link.student_id != student.id or link.status != "accepted":
        raise HTTPException(status_code=404, detail="Association introuvable.")
    if db.scalar(select(LinkRemovalRequest.id).where(LinkRemovalRequest.link_id == link.id, LinkRemovalRequest.status == "pending")):
        raise HTTPException(status_code=409, detail="Une demande est déjà en cours pour ce parent.")
    req = LinkRemovalRequest(link_id=link.id, parent_id=link.parent_id, requested_by=student.id, reason=data.reason.strip(),
                             confidential=data.confidential)
    db.add(req)
    audit.record(db, student, "link.removal_requested", student, "", confidential=data.confidential, link_id=link.id)
    admins = list(db.scalars(select(User.id).where(User.role == "admin", User.is_active.is_(True))))
    title = "Demande de retrait d'un parent" + (" (CONFIDENTIELLE)" if data.confidential else "")
    notify(db, admins, title, "À examiner dans Administration → Comptes.", link="/admin/accounts")
    db.commit()
    # Prévient la boîte de l'assistance, sans le contenu de la demande (lisible seulement dans l'administration).
    inbox = settings.support_email or settings.smtp_from
    if inbox:
        background.add_task(send_safely, inbox, f"[Edu-CI] {title}",
                            f"Un élève a demandé le retrait d'un parent associé.\nUrgence signalée : {'OUI' if data.confidential else 'non'}.\n\n"
                            f"À examiner ici : {site_link('/admin/accounts')}")
    return {"id": req.id, "detail": "Demande envoyée. L'assistance Edu-CI l'examinera et te répondra. "
                                    + ("Ton parent ne sera pas prévenu." if data.confidential else "")}


# --- Comptes enfants créés par un parent (élève sans adresse e-mail) ---

class ChildIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    level: str
    serie: str | None = None
    password: str = Field(min_length=8, max_length=128)


class ChildPasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)


def _username(db: Session, full_name: str) -> str:
    base = unicodedata.normalize("NFKD", full_name.split()[0]).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]", "", base)[:20] or "eleve"
    for _ in range(50):
        candidate = f"{base}.{secrets.randbelow(9000) + 1000}"
        if not db.scalar(select(User.id).where(User.username == candidate)):
            return candidate
    raise HTTPException(status_code=500, detail="Impossible de créer un identifiant, réessaie.")


@router.post("/children", status_code=201)
def create_child(data: ChildIn, parent: User = Depends(require_roles("parent")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Le parent crée le compte de son enfant : connexion par identifiant, association acceptée d'office.
    L'enfant pourra plus tard ajouter sa propre adresse e-mail (Mon compte) et devenir autonome."""
    if data.level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    if (db.scalar(select(func.count(User.id)).where(User.managed_by_id == parent.id)) or 0) >= 10:
        raise HTTPException(status_code=429, detail="Nombre maximal de comptes enfants atteint. Contacte l'assistance.")
    child = User(email=None, username=_username(db, data.full_name), password_hash=hash_password(data.password),
                 full_name=data.full_name.strip(), role="student", level=data.level, serie=check_serie(data.level, data.serie),
                 managed_by_id=parent.id, email_verified_at=utcnow())
    db.add(child)
    db.flush()
    db.add(ParentStudentLink(parent_id=parent.id, student_id=child.id, status="accepted"))
    audit.record(db, parent, "child.created", child, "Compte enfant créé par le parent")
    db.commit()
    return {"id": child.id, "username": child.username, "full_name": child.full_name,
            "detail": f"Compte créé. Identifiant de connexion : {child.username}"}


@router.post("/children/{student_id}/password")
def reset_child_password(student_id: int, data: ChildPasswordIn, parent: User = Depends(require_roles("parent")), db: Session = Depends(get_db)):
    child = db.get(User, student_id)
    if child is None or child.managed_by_id != parent.id or child.email:
        raise HTTPException(status_code=404, detail="Compte enfant introuvable.")
    child.password_hash = hash_password(data.password)
    child.token_version = (child.token_version or 0) + 1
    audit.record(db, parent, "child.password_reset", child, "Mot de passe changé par le parent")
    notify(db, [child.id], "Mot de passe modifié", f"{parent.full_name} a changé ton mot de passe.")
    db.commit()
    return {"detail": f"Mot de passe de {child.full_name} modifié. Identifiant : {child.username}"}
