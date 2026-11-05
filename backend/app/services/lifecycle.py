"""Suspension et suppression des comptes.

Suppression en deux temps : le compte est d'abord bloqué pendant DELETION_DAYS jours (récupérable par un
administrateur), puis effacé. Élèves et parents sont réellement supprimés avec leurs données personnelles ;
enseignants et administrateurs sont anonymisés, car leurs classes, devoirs et cours servent à d'autres.
"""
import logging
import secrets
from datetime import timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.core.time import utcnow
from app.db.base import Base
from app.models import (
    AccountToken,
    Assignment,
    ClassMembership,
    ClassTeacher,
    Lesson,
    MockExam,
    Notification,
    ParentStudentLink,
    School,
    SchoolClass,
    User,
)
from app.services import audit

DELETION_DAYS = 30
log = logging.getLogger("edu-ci.comptes")


def dependencies(db: Session, user: User) -> dict:
    """Ce qui est rattaché au compte, à montrer avant une suppression."""
    links = db.execute(
        select(ParentStudentLink, User)
        .join(User, User.id == (ParentStudentLink.student_id if user.role == "parent" else ParentStudentLink.parent_id))
        .where(ParentStudentLink.parent_id == user.id if user.role == "parent" else ParentStudentLink.student_id == user.id)
    ).all()
    out: dict = {
        "links": [{"id": l.id, "status": l.status, "user_id": u.id, "name": u.full_name, "managed": u.managed_by_id == user.id}
                  for l, u in links],
        "classes_joined": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.student_id == user.id)) or 0,
        "classes_created": db.scalar(select(func.count(SchoolClass.id)).where(SchoolClass.teacher_id == user.id)) or 0,
        "classes_taught": db.scalar(select(func.count(ClassTeacher.id)).where(ClassTeacher.teacher_id == user.id)) or 0,
        "assignments": db.scalar(select(func.count(Assignment.id)).where(Assignment.teacher_id == user.id)) or 0,
        "own_lessons": db.scalar(select(func.count(Lesson.id)).where(Lesson.owner_id == user.id)) or 0,
        "evaluations": db.scalar(select(func.count(MockExam.id)).where(MockExam.creator_id == user.id)) or 0,
    }
    warnings = []
    managed = [d["name"] for d in out["links"] if d["managed"]]
    if managed:
        warnings.append(f"Comptes enfants créés par ce parent : {', '.join(managed)}. Ils restent actifs mais n'auront plus "
                        "personne pour changer leur mot de passe s'ils n'ont pas d'adresse e-mail.")
    if out["classes_created"]:
        warnings.append(f"{out['classes_created']} classe(s) créée(s) : elles restent accessibles aux élèves et aux collègues, "
                        "le compte sera anonymisé et non effacé.")
    if user.role in ("teacher", "school_admin", "admin"):
        warnings.append("Compte enseignant ou administrateur : il sera anonymisé (nom et adresse effacés) pour garder les "
                        "classes, devoirs et cours qui servent à d'autres.")
    out["warnings"] = warnings
    return out


def last_active_admin(db: Session, user: User) -> bool:
    if user.role != "admin":
        return False
    others = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True), User.id != user.id))
    return not others


def schedule_deletion(db: Session, user: User, actor: User, reason: str) -> None:
    user.is_active = False
    user.deletion_scheduled_at = utcnow() + timedelta(days=DELETION_DAYS)
    user.status_reason = reason.strip()[:500]
    user.token_version = (user.token_version or 0) + 1  # sessions ouvertes fermées
    audit.record(db, actor, "account.deletion_scheduled" if actor.id != user.id else "account.deletion_requested", user, reason,
                 effective=user.deletion_scheduled_at.isoformat())


def _blocking_references(db: Session, user_id: int) -> bool:
    """Références obligatoires (sans suppression en cascade) vers ce compte : il faut alors anonymiser."""
    users = User.__table__
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            for fk in col.foreign_keys:
                if fk.column.table is users and fk.ondelete is None and not col.nullable:
                    if db.scalar(select(func.count()).select_from(table).where(col == user_id)):
                        return True
    return False


def _clear_optional_references(db: Session, user_id: int, target=None) -> None:
    """Références facultatives sans règle de suppression en base (auteur, créateur, classe d'une évaluation…) : mises à vide."""
    target = User.__table__ if target is None else target
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            for fk in col.foreign_keys:
                if fk.column.table is target and fk.ondelete is None and col.nullable and table is not target:
                    db.execute(update(table).where(col == user_id).values({col.name: None}))


def _anonymize(db: Session, user: User) -> None:
    user.email = None
    user.username = None
    user.full_name = "Compte supprimé"
    user.password_hash = hash_password(secrets.token_urlsafe(32))
    user.is_active = False
    user.token_version = (user.token_version or 0) + 1
    user.deleted_at = utcnow()
    user.deletion_scheduled_at = None
    for model, col in ((Notification, Notification.user_id), (AccountToken, AccountToken.user_id)):
        db.execute(delete(model).where(col == user.id))
    db.execute(delete(ParentStudentLink).where(or_(ParentStudentLink.parent_id == user.id, ParentStudentLink.student_id == user.id)))


def purge(db: Session, user: User) -> str:
    """Efface (élève, parent) ou anonymise (enseignant, administrateur, ou compte encore référencé)."""
    target = audit.label(user)
    uid = user.id
    if user.role in ("teacher", "school_admin", "admin") or _blocking_references(db, uid):
        _anonymize(db, user)
        mode = "anonymized"
    else:
        _clear_optional_references(db, uid)
        db.execute(delete(User).where(User.id == uid))  # données personnelles supprimées en cascade par la base
        mode = "deleted"
    audit.record(db, None, f"account.{mode}", user if mode == "anonymized" else None, "Fin du délai de récupération",
                 target_label=target, user_id=uid)
    return mode


def purge_trash(db: Session) -> int:
    """Classes et établissements restés 30 jours dans la corbeille. Un établissement effacé ne supprime ni ses classes
    (redevenues indépendantes) ni les comptes ; une classe effacée emporte ses inscriptions et ses devoirs."""
    limit = utcnow() - timedelta(days=DELETION_DAYS)
    n = 0
    for s in db.scalars(select(School).where(School.deleted_at.is_not(None), School.deleted_at <= limit)).all():
        db.execute(update(SchoolClass).where(SchoolClass.school_id == s.id).values(school_id=None, school_status=None))
        audit.record(db, None, "school.purged", None, "Fin du délai de récupération", target_label=f"Établissement {s.name} ({s.city})")
        db.delete(s)
        n += 1
    for c in db.scalars(select(SchoolClass).where(SchoolClass.deleted_at.is_not(None), SchoolClass.deleted_at <= limit)).all():
        _clear_optional_references(db, c.id, SchoolClass.__table__)
        audit.record(db, None, "class.purged", None, "Fin du délai de récupération", target_label=f"Classe {c.name} (n°{c.id})")
        db.execute(delete(SchoolClass).where(SchoolClass.id == c.id))  # inscriptions, devoirs… supprimés en cascade par la base
        n += 1
    return n


def purge_due(db: Session) -> int:
    """Comptes, classes et établissements dont le délai de récupération est écoulé.
    Appelé au démarrage et à l'ouverture de l'administration."""
    due = list(db.scalars(select(User).where(User.deletion_scheduled_at.is_not(None), User.deletion_scheduled_at <= utcnow(),
                                             User.deleted_at.is_(None))))
    for user in due:
        purge(db, user)
    trashed = purge_trash(db)
    if due or trashed:
        db.commit()
        log.warning("Fin du délai de récupération : %d compte(s), %d classe(s) ou établissement(s) effacé(s)", len(due), trashed)
    return len(due) + trashed
