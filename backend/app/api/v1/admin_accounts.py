"""Administration des comptes : suspension, suppression différée, changement d'adresse, retrait d'un parent, journal."""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import AuditLog, ClassMembership, LinkRemovalRequest, ParentStudentLink, SchoolClass, SchoolMember, User
from app.services import account, audit, lifecycle
from app.services.mailer import send_safely
from app.services.notifications import notify

router = APIRouter(prefix="/admin", tags=["administration"])
admin_only = require_roles("admin")


def _status(u: User) -> str:
    if u.deleted_at:
        return "deleted"
    if u.deletion_scheduled_at:
        return "deletion_scheduled"
    return "active" if u.is_active else "suspended"


def _row(u: User) -> dict:
    return {"id": u.id, "email": u.email, "username": u.username, "full_name": u.full_name, "role": u.role, "level": u.level,
            "email_verified": u.email_verified, "mfa_enabled": u.mfa_enabled, "status": _status(u), "status_reason": u.status_reason,
            "deletion_scheduled_at": u.deletion_scheduled_at.isoformat() if u.deletion_scheduled_at else None,
            "created_at": u.created_at.isoformat()}


def _target(db: Session, user_id: int, admin: User) -> User:
    u = db.get(User, user_id)
    if u is None or u.deleted_at:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if u.id == admin.id:
        raise HTTPException(status_code=400, detail="Tu ne peux pas agir sur ton propre compte ici.")
    return u


class ReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.get("/accounts")
def accounts(q: str | None = None, status: str | None = None, role: str | None = None, scope: str | None = None,
             _: User = Depends(admin_only), db: Session = Depends(get_db)):
    lifecycle.purge_due(db)
    query = select(User).where(User.deleted_at.is_(None)).order_by(User.id.desc()).limit(300)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like), User.username.like(like)))
    if status == "suspended":
        query = query.where(User.is_active.is_(False), User.deletion_scheduled_at.is_(None))
    elif status == "deletion_scheduled":
        query = query.where(User.deletion_scheduled_at.is_not(None))
    if role:
        query = query.where(User.role == role)
    if scope == "independent":
        # Enseignants sans établissement, élèves sans classe d'établissement, parents dont aucun enfant n'en a.
        in_school_students = (select(ClassMembership.student_id).join(SchoolClass, SchoolClass.id == ClassMembership.class_id)
                              .where(SchoolClass.school_id.is_not(None), SchoolClass.school_status == "approved",
                                     SchoolClass.deleted_at.is_(None)))
        members = select(SchoolMember.user_id).where(SchoolMember.status == "active")
        parents_in_school = select(ParentStudentLink.parent_id).where(ParentStudentLink.student_id.in_(in_school_students),
                                                                       ParentStudentLink.status == "accepted")
        query = query.where(or_(
            (User.role == "teacher") & User.id.not_in(members),
            (User.role == "student") & User.id.not_in(in_school_students),
            (User.role == "parent") & User.id.not_in(parents_in_school),
        ))
    return [_row(u) for u in db.scalars(query)]


@router.get("/accounts/{user_id}")
def account_detail(user_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None or u.deleted_at:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    history = db.scalars(select(AuditLog).where(AuditLog.target_user_id == u.id).order_by(AuditLog.id.desc()).limit(30))
    return {**_row(u), "dependencies": lifecycle.dependencies(db, u),
            "history": [_audit_row(a) for a in history], "deletion_days": lifecycle.DELETION_DAYS}


@router.post("/accounts/{user_id}/suspend")
def suspend(user_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = _target(db, user_id, admin)
    if lifecycle.last_active_admin(db, u):
        raise HTTPException(status_code=409, detail="C'est le dernier administrateur actif.")
    u.is_active = False
    u.status_reason = data.reason.strip()
    u.token_version = (u.token_version or 0) + 1  # déconnecté tout de suite
    audit.record(db, admin, "account.suspended", u, data.reason)
    db.commit()
    return _row(u)


@router.post("/accounts/{user_id}/reactivate")
def reactivate(user_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Réactive un compte suspendu, ou annule une suppression pas encore effectuée."""
    u = _target(db, user_id, admin)
    action = "account.deletion_cancelled" if u.deletion_scheduled_at else "account.reactivated"
    u.is_active = True
    u.deletion_scheduled_at = None
    u.status_reason = None
    audit.record(db, admin, action, u, data.reason)
    db.commit()
    return _row(u)


class DeleteIn(ReasonIn):
    # Saisie de l'adresse (ou de l'identifiant) du compte : évite de supprimer le mauvais compte d'un clic.
    confirm: str = Field(min_length=1, max_length=255)


@router.post("/accounts/{user_id}/delete")
def schedule_delete(user_id: int, data: DeleteIn, background: BackgroundTasks, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = _target(db, user_id, admin)
    expected = (u.email or u.username or str(u.id)).lower()
    if data.confirm.strip().lower() != expected:
        raise HTTPException(status_code=422, detail="La confirmation ne correspond pas à l'adresse (ou l'identifiant) du compte.")
    if lifecycle.last_active_admin(db, u):
        raise HTTPException(status_code=409, detail="C'est le dernier administrateur actif.")
    lifecycle.schedule_deletion(db, u, admin, data.reason)
    background.add_task(send_safely, u.email, "Suppression de ton compte Edu-CI",
                        f"Bonjour {u.full_name},\n\nTon compte Edu-CI a été désactivé par l'administration et sera supprimé le "
                        f"{u.deletion_scheduled_at:%d/%m/%Y}.\n\nS'il s'agit d'une erreur, réponds à ce message avant cette date.")
    db.commit()
    return _row(u)


@router.post("/accounts/{user_id}/purge-now")
def purge_now(user_id: int, data: DeleteIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Effacement immédiat d'un compte déjà programmé pour suppression (comptes de test, demande expresse),
    sans attendre la fin du délai. Même règle qu'à l'échéance : élèves et parents effacés, autres profils anonymisés."""
    u = _target(db, user_id, admin)
    if not u.deletion_scheduled_at:
        raise HTTPException(status_code=409, detail="Programme d'abord la suppression du compte (« Supprimer… »).")
    expected = (u.email or u.username or str(u.id)).lower()
    if data.confirm.strip().lower() != expected:
        raise HTTPException(status_code=422, detail="La confirmation ne correspond pas à l'adresse (ou l'identifiant) du compte.")
    label = audit.label(u)
    audit.record(db, admin, "account.purged_now", None, data.reason, target_label=label, user_id=u.id)
    mode = lifecycle.purge(db, u)
    db.commit()
    return {"mode": mode, "detail": "Compte effacé." if mode == "deleted" else "Compte anonymisé (ses classes, devoirs et cours sont conservés)."}


class AdminEmailIn(ReasonIn):
    new_email: EmailStr


@router.post("/accounts/{user_id}/email", status_code=202)
def change_email(user_id: int, data: AdminEmailIn, background: BackgroundTasks, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Utilisateur qui n'a plus accès à son adresse : après vérification de son identité par l'assistance, un lien de
    confirmation part vers la nouvelle adresse. L'adresse ne change qu'une fois ce lien ouvert."""
    u = _target(db, user_id, admin)
    new_email = data.new_email.lower()
    if db.scalar(select(User.id).where(User.email == new_email)):
        raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")
    account.send_email_change(db, background, u, new_email)
    audit.record(db, admin, "account.email_change_sent", u, data.reason, new_email=new_email)
    db.commit()
    return {"detail": f"Lien de confirmation envoyé à {new_email}."}


@router.post("/accounts/{user_id}/reset-2fa")
def reset_mfa(user_id: int, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Téléphone et codes de secours perdus : après vérification de l'identité, la personne la réactivera à sa connexion."""
    from app.api.v1.mfa import clear

    u = _target(db, user_id, admin)
    if not u.mfa_enabled:
        raise HTTPException(status_code=409, detail="La double authentification n'est pas active sur ce compte.")
    clear(u)
    audit.record(db, admin, "mfa.reset_by_admin", u, data.reason)
    db.commit()
    return _row(u)


class LinkRemoveIn(ReasonIn):
    notify_parent: bool = False


def _remove_link(db: Session, link: ParentStudentLink, admin: User, reason: str, notify_parent: bool) -> None:
    parent, student = db.get(User, link.parent_id), db.get(User, link.student_id)
    audit.record(db, admin, "link.removed_by_admin", student, reason, parent=audit.label(parent), parent_notified=notify_parent)
    if notify_parent and parent:
        notify(db, [parent.id], "Association retirée", f"L'assistance Edu-CI a retiré ton accès au suivi de {student.full_name}.")
    # la demande éventuelle garde sa trace (lien vidé, comme le fait la base)
    for req in db.scalars(select(LinkRemovalRequest).where(LinkRemovalRequest.link_id == link.id)):
        req.link_id = None
    db.delete(link)


@router.post("/links/{link_id}/remove")
def remove_link(link_id: int, data: LinkRemoveIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    link = db.get(ParentStudentLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Association introuvable.")
    _remove_link(db, link, admin, data.reason, data.notify_parent)
    db.commit()
    return {"detail": "Association retirée."}


@router.get("/link-requests")
def link_requests(status: str = "pending", _: User = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(LinkRemovalRequest).order_by(LinkRemovalRequest.confidential.desc(), LinkRemovalRequest.id.desc()).limit(200)
    if status != "all":
        query = query.where(LinkRemovalRequest.status == status)
    out = []
    for r in db.scalars(query):
        student = db.get(User, r.requested_by)
        parent = db.get(User, r.parent_id) if r.parent_id else None
        out.append({"id": r.id, "status": r.status, "confidential": r.confidential, "reason": r.reason,
                    "student": audit.label(student), "student_id": r.requested_by,
                    "parent": audit.label(parent), "parent_id": parent.id if parent else None,
                    "decision_note": r.decision_note, "created_at": r.created_at.isoformat(),
                    "decided_at": r.decided_at.isoformat() if r.decided_at else None})
    return out


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(min_length=5, max_length=2000)
    notify_parent: bool = False


@router.post("/link-requests/{request_id}/decide")
def decide(request_id: int, data: DecisionIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    r = db.get(LinkRemovalRequest, request_id)
    if r is None or r.status != "pending":
        raise HTTPException(status_code=404, detail="Demande introuvable ou déjà traitée.")
    if r.confidential and data.notify_parent:
        raise HTTPException(status_code=422, detail="Demande confidentielle : le parent ne doit pas être prévenu.")
    r.status, r.decided_by, r.decision_note, r.decided_at = ("approved" if data.approve else "refused"), admin.id, data.note.strip(), utcnow()
    link = db.get(ParentStudentLink, r.link_id) if r.link_id else None
    student = db.get(User, r.requested_by)
    if data.approve and link:
        _remove_link(db, link, admin, data.note, data.notify_parent)
        notify(db, [r.requested_by], "Demande de retrait acceptée", "Ce parent n'a plus accès à ton suivi.", link="/family")
    else:
        audit.record(db, admin, "link.removal_refused", student, data.note, request_id=r.id)
        notify(db, [r.requested_by], "Demande de retrait refusée", data.note.strip(), link="/family")
    db.commit()
    return {"id": r.id, "status": r.status}


def _audit_row(a: AuditLog) -> dict:
    return {"id": a.id, "action": a.action, "actor_id": a.actor_id, "target_user_id": a.target_user_id,
            "target_label": a.target_label, "reason": a.reason, "details": a.details, "created_at": a.created_at.isoformat()}


@router.get("/audit")
def audit_log(limit: int = 100, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(max(limit, 1), 500))))
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({a.actor_id for a in rows if a.actor_id}))).all())
    return [{**_audit_row(a), "actor": names.get(a.actor_id, "Système" if a.actor_id is None else "")} for a in rows]
