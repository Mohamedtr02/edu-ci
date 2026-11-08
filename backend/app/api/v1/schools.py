"""Établissements : inscription (enseignant, ou administrateur d'établissement depuis le formulaire public), adhésion des
enseignants par code, gestion par l'administrateur (classes, élèves, codes parents, statistiques)."""
import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.auth import AuthOut, _set_cookie
from app.api.v1.classes import CODE_ALPHABET, ClassIn, _new_code, new_class
from app.api.v1.links import _username
from app.core import ratelimit
from app.core.config import settings
from app.core.constants import level_label
from app.core.deps import require_roles, require_verified
from app.core.security import create_access_token, hash_password
from app.core.time import utcnow
from app.db.session import get_db
from app.models import (
    Assignment,
    Attempt,
    ClassMembership,
    ClassTeacher,
    MockExam,
    MockExamAttempt,
    ParentInvite,
    School,
    SchoolClass,
    SchoolMember,
    Subject,
    User,
)
from app.schemas.user import UserOut
from app.services import account, audit
from app.services.access import LIVE_CLASS, accepted_parent_ids, school_admin_school_ids
from app.services.parental import hidden_from_school
from app.services.preparation import delete_pending_steps, generate_preparations
from app.services.progress import _latest_attempts
from app.services.mailer import link as site_link
from app.services.mailer import send_safely
from app.services.notifications import notify

router = APIRouter(prefix="/schools", tags=["établissements"])
teacher_only = require_roles("teacher")
# Enseignant (éventuellement co-administrateur) ou administrateur d'établissement (profil distinct, sans matière).
staff = require_roles("teacher", "school_admin")
INVITE_DAYS = 30
MAX_BATCH = 60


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
def request_school(data: SchoolRequestIn, background: BackgroundTasks, user: User = Depends(staff),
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
def my_schools(user: User = Depends(staff), db: Session = Depends(get_db)):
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
def school_detail(school_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    members = db.execute(select(SchoolMember, User).join(User, User.id == SchoolMember.user_id)
                         .where(SchoolMember.school_id == s.id).order_by(SchoolMember.status.desc(), User.full_name)).all()
    classes = db.scalars(select(SchoolClass).where(SchoolClass.school_id == s.id, SchoolClass.deleted_at.is_(None)).order_by(SchoolClass.name)).all()
    owners = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_({c.teacher_id for c in classes} or {0})))}
    subjects = dict(db.execute(select(Subject.id, Subject.name)).all())
    return {
        **_school_out(s), "teacher_code": s.teacher_code,
        "members": [{"user_id": u.id, "full_name": u.full_name, "email": u.email, "role": m.role, "status": m.status,
                     "account": u.role, "subject": subjects.get(u.subject_id, "")} for m, u in members],
        "classes": [{"id": c.id, "name": c.name, "level_label": level_label(c.level, c.serie), "status": c.school_status,
                     "level": c.level, "serie": c.serie, "owner": owners.get(c.teacher_id, ""), "owner_id": c.teacher_id,
                     "member_count": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.class_id == c.id))}
                    for c in classes],
    }


def _member(db: Session, school: School, user_id: int) -> SchoolMember:
    m = db.scalar(select(SchoolMember).where(SchoolMember.school_id == school.id, SchoolMember.user_id == user_id))
    if m is None:
        raise HTTPException(status_code=404, detail="Membre introuvable.")
    return m


@router.post("/{school_id}/members/{user_id}/approve")
def approve_member(school_id: int, user_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    m.status = "active"
    target = db.get(User, user_id)
    audit.record(db, user, "school.member_approved", target, "", school_id=s.id)
    notify(db, [user_id], "Adhésion acceptée", f"Tu fais partie de {s.name}. Tu peux y rattacher tes classes.", link="/school")
    db.commit()
    return {"detail": "Enseignant validé."}


@router.post("/{school_id}/members/{user_id}/role")
def set_role(school_id: int, user_id: int, data: RoleIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    if m.status != "active":
        raise HTTPException(status_code=409, detail="Valide d'abord l'adhésion de cet enseignant.")
    if data.role != "admin" and db.get(User, user_id).role == "school_admin":
        raise HTTPException(status_code=409, detail="Ce compte est un compte d'administration : retire-le de l'établissement plutôt.")
    if m.role == "admin" and data.role != "admin" and len(_admin_ids(db, s.id)) <= 1:
        raise HTTPException(status_code=409, detail="L'établissement doit garder au moins un administrateur.")
    m.role = data.role
    audit.record(db, user, "school.member_role", db.get(User, user_id), "", school_id=s.id, role=data.role)
    db.commit()
    return {"detail": "Rôle modifié."}


@router.delete("/{school_id}/members/{user_id}", status_code=204)
def remove_member(school_id: int, user_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Refus d'une demande, ou départ d'un enseignant : ses accès à l'établissement sont retirés, ses classes restent rattachées."""
    s = managed_school(db, user, school_id)
    m = _member(db, s, user_id)
    if m.role == "admin" and m.status == "active" and len(_admin_ids(db, s.id)) <= 1:
        raise HTTPException(status_code=409, detail="L'établissement doit garder au moins un administrateur.")
    audit.record(db, user, "school.member_removed", db.get(User, user_id), "", school_id=s.id, was=m.status)
    db.delete(m)
    db.commit()


@router.post("/{school_id}/classes/{class_id}/approve")
def approve_class(school_id: int, class_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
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
def regenerate_code(school_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Nouveau code (ancien code divulgué) : l'ancien ne marche plus, les membres actuels restent membres."""
    s = managed_school(db, user, school_id)
    s.teacher_code = _new_code(db)
    audit.record(db, user, "school.code_regenerated", None, "", target_label=f"Établissement {s.name}", school_id=s.id)
    db.commit()
    return {"teacher_code": s.teacher_code}



# --- Inscription publique d'un établissement par son administrateur (proviseur, directeur, secrétariat) ---

class SchoolRegisterIn(SchoolRequestIn):
    full_name: str = Field(min_length=2, max_length=120)
    function: str = Field(min_length=2, max_length=80)  # fonction dans l'établissement
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name", "function")
    @classmethod
    def strip(cls, v: str) -> str:
        return v.strip()


@router.post("/register", response_model=AuthOut, status_code=201)
def register_school(data: SchoolRegisterIn, response: Response, background: BackgroundTasks, request: Request,
                    db: Session = Depends(get_db)):
    """Crée le compte administrateur d'établissement et la demande. Edu-CI vérifie avant d'activer l'un et l'autre :
    en attendant, le compte ne voit que l'état de sa demande."""
    ratelimit.hit(f"register-school:{ratelimit.client_ip(request)}", 5, 3600)
    email = data.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")
    user = User(email=email, password_hash=hash_password(data.password), full_name=data.full_name, role="school_admin")
    db.add(user)
    db.flush()
    s = School(name=data.name.strip(), city=data.city.strip(), region=data.region.strip(), contact_phone=data.contact_phone.strip(),
               message=f"Fonction : {data.function}\n{data.message.strip()}".strip(), requested_by=user.id)
    db.add(s)
    db.flush()
    db.add(SchoolMember(school_id=s.id, user_id=user.id, role="admin", status="pending"))
    audit.record(db, user, "school.requested", user, "", target_label=f"Établissement {s.name} ({s.city})", school_id=s.id)
    account.send_verification(db, background, user)
    admins = list(db.scalars(select(User.id).where(User.role == "admin", User.is_active.is_(True))))
    notify(db, admins, "Nouvel établissement à vérifier", f"{s.name} ({s.city}), demandé par {user.full_name} ({data.function}).",
           link="/admin/schools")
    db.commit()
    inbox = settings.support_email or settings.smtp_from
    if inbox:
        background.add_task(send_safely, inbox, f"[Edu-CI] Établissement à vérifier : {s.name}",
                            f"{user.full_name} ({user.email}), {data.function}, demande l'inscription de :\n\n{s.name}\n"
                            f"{s.city} {s.region}\nTéléphone : {s.contact_phone or '—'}\n\n{data.message}\n\n"
                            f"À examiner : {site_link('/admin/schools')}", user.email)
    token = create_access_token(user.id, user.role, user.token_version or 0)
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)


# --- Gestion par l'administrateur d'établissement ---

def _school_class_ids(db: Session, school: School) -> list[int]:
    return list(db.scalars(select(SchoolClass.id).where(SchoolClass.school_id == school.id, SchoolClass.school_status == "approved",
                                                        LIVE_CLASS)))


def _school_class(db: Session, school: School, class_id: int) -> SchoolClass:
    c = db.get(SchoolClass, class_id)
    if c is None or c.school_id != school.id or c.school_status != "approved" or c.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    return c


def _active_teacher(db: Session, school: School, teacher_id: int) -> User:
    t = db.get(User, teacher_id)
    m = db.scalar(select(SchoolMember).where(SchoolMember.school_id == school.id, SchoolMember.user_id == teacher_id,
                                             SchoolMember.status == "active"))
    if t is None or m is None or t.role != "teacher" or not t.is_active:
        raise HTTPException(status_code=404, detail="Enseignant introuvable parmi les membres validés de l'établissement.")
    return t


def _school_student(db: Session, school: School, student_id: int) -> User:
    """Élève inscrit dans une classe de l'établissement (sinon introuvable)."""
    found = db.scalar(select(ClassMembership.id).where(ClassMembership.student_id == student_id,
                                                       ClassMembership.class_id.in_(_school_class_ids(db, school) or [0])).limit(1))
    student = db.get(User, student_id)
    if found is None or student is None or student.role != "student":
        raise HTTPException(status_code=404, detail="Élève introuvable dans l'établissement.")
    return student


class SchoolClassIn(ClassIn):
    teacher_id: int


class OwnerIn(BaseModel):
    teacher_id: int


@router.post("/{school_id}/classes", status_code=201)
def create_school_class(school_id: int, data: SchoolClassIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Classe créée par l'établissement et confiée à un enseignant membre (son professeur principal)."""
    s = managed_school(db, user, school_id)
    teacher = _active_teacher(db, s, data.teacher_id)
    c = new_class(db, data, teacher)
    c.school_id, c.school_status = s.id, "approved"
    audit.record(db, user, "class.created_by_school", teacher, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=s.id)
    if teacher.id != user.id:
        notify(db, [teacher.id], "Nouvelle classe", f"{s.name} t'a confié la classe {c.name} (professeur principal).",
               link=f"/classes/{c.id}")
    db.commit()
    return {"id": c.id, "name": c.name, "join_code": c.join_code}


@router.post("/{school_id}/classes/{class_id}/owner")
def change_owner(school_id: int, class_id: int, data: OwnerIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Change le professeur principal ; l'ancien garde sa matière dans la classe."""
    s = managed_school(db, user, school_id)
    c = _school_class(db, s, class_id)
    teacher = _active_teacher(db, s, data.teacher_id)
    if db.scalar(select(ClassTeacher.id).where(ClassTeacher.class_id == c.id, ClassTeacher.teacher_id == teacher.id)) is None:
        if not teacher.subject_id:
            raise HTTPException(status_code=422, detail="Cet enseignant n'a pas renseigné sa matière.")
        taken = db.scalar(select(ClassTeacher).where(ClassTeacher.class_id == c.id, ClassTeacher.subject_id == teacher.subject_id))
        if taken is not None:
            other = db.get(User, taken.teacher_id)
            raise HTTPException(status_code=409, detail=f"La classe a déjà un enseignant de cette matière ({other.full_name}).")
        db.add(ClassTeacher(class_id=c.id, teacher_id=teacher.id, subject_id=teacher.subject_id))
    c.teacher_id = teacher.id
    audit.record(db, user, "class.owner_changed", teacher, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=s.id)
    notify(db, [teacher.id], "Professeur principal", f"Tu es maintenant professeur principal de {c.name}.", link=f"/classes/{c.id}")
    db.commit()
    return {"detail": f"{teacher.full_name} est professeur principal de {c.name}."}


@router.get("/{school_id}/students")
def school_students(school_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    rows = db.execute(
        select(User, SchoolClass).join(ClassMembership, ClassMembership.student_id == User.id)
        .join(SchoolClass, SchoolClass.id == ClassMembership.class_id)
        .where(SchoolClass.id.in_(_school_class_ids(db, s) or [0])).order_by(SchoolClass.name, User.full_name)
    ).all()
    return [{"id": u.id, "full_name": u.full_name, "class_id": c.id, "class_name": c.name,
             "managed": u.managed_by_school_id == s.id, "username": u.username if u.managed_by_school_id == s.id else None,
             "has_email": bool(u.email), "parents": len(accepted_parent_ids(db, u.id)), "active": u.is_active}
            for u, c in rows]


class StudentsIn(BaseModel):
    names: list[str] = Field(min_length=1, max_length=MAX_BATCH)

    @field_validator("names")
    @classmethod
    def clean(cls, v: list[str]) -> list[str]:
        names = [n.strip() for n in v if n.strip()]
        if not names or any(len(n) < 2 or len(n) > 120 for n in names):
            raise ValueError("Chaque nom doit faire entre 2 et 120 caractères.")
        return names


def _password() -> str:
    alphabet = CODE_ALPHABET.lower()
    return "".join(secrets.choice(alphabet) for _ in range(5)) + "-" + "".join(secrets.choice(alphabet) for _ in range(5))


def _enroll(db: Session, c: SchoolClass, student_id: int) -> None:
    if db.scalar(select(ClassMembership.id).where(ClassMembership.class_id == c.id, ClassMembership.student_id == student_id)) is None:
        db.add(ClassMembership(class_id=c.id, student_id=student_id))
        db.flush()
        for a in db.scalars(select(Assignment).where(Assignment.class_id == c.id, Assignment.due_at > utcnow())):
            generate_preparations(db, a, [student_id])


@router.post("/{school_id}/classes/{class_id}/students", status_code=201)
def create_students(school_id: int, class_id: int, data: StudentsIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Comptes élèves sans adresse e-mail (connexion par identifiant), inscrits dans la classe.
    Les mots de passe ne sont montrés qu'ici : à imprimer et remettre aux élèves."""
    s = managed_school(db, user, school_id)
    c = _school_class(db, s, class_id)
    out = []
    for name in data.names:
        password = _password()
        student = User(email=None, username=_username(db, name), password_hash=hash_password(password), full_name=name,
                       role="student", level=c.level, serie=c.serie, managed_by_school_id=s.id, email_verified_at=utcnow())
        db.add(student)
        db.flush()
        _enroll(db, c, student.id)
        out.append({"id": student.id, "full_name": name, "username": student.username, "password": password})
    audit.record(db, user, "school.students_created", None, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=s.id,
                 count=len(out))
    db.commit()
    return {"class_name": c.name, "school_name": s.name, "students": out}


class MoveIn(BaseModel):
    from_class_id: int
    to_class_id: int


@router.post("/{school_id}/students/{student_id}/move")
def move_student(school_id: int, student_id: int, data: MoveIn, user: User = Depends(staff), db: Session = Depends(get_db)):
    s = managed_school(db, user, school_id)
    student = _school_student(db, s, student_id)
    src, dst = _school_class(db, s, data.from_class_id), _school_class(db, s, data.to_class_id)
    m = db.scalar(select(ClassMembership).where(ClassMembership.class_id == src.id, ClassMembership.student_id == student.id))
    if m is None or src.id == dst.id:
        raise HTTPException(status_code=404, detail="Élève introuvable dans la classe de départ.")
    delete_pending_steps(db, list(db.scalars(select(Assignment.id).where(Assignment.class_id == src.id))), student.id)
    db.delete(m)
    db.flush()
    _enroll(db, dst, student.id)
    if student.managed_by_school_id == s.id:  # compte de l'établissement : son niveau suit la classe
        student.level, student.serie = dst.level, dst.serie
    audit.record(db, user, "school.student_moved", student, "", school_id=s.id, from_class=src.name, to_class=dst.name)
    db.commit()
    return {"detail": f"{student.full_name} est maintenant en {dst.name}."}


@router.post("/{school_id}/students/{student_id}/password")
def reset_student_password(school_id: int, student_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Nouveau mot de passe pour un compte créé par l'établissement, tant que l'élève n'a pas sa propre adresse."""
    s = managed_school(db, user, school_id)
    student = _school_student(db, s, student_id)
    if student.managed_by_school_id != s.id or student.email:
        raise HTTPException(status_code=403, detail="Seuls les comptes créés par l'établissement et sans adresse e-mail sont gérés ici.")
    password = _password()
    student.password_hash = hash_password(password)
    student.token_version = (student.token_version or 0) + 1
    audit.record(db, user, "school.student_password_reset", student, "", school_id=s.id)
    db.commit()
    return {"full_name": student.full_name, "username": student.username, "password": password}


def invite_hash(code: str) -> str:
    return hashlib.sha256("".join(ch for ch in code.upper() if ch.isalnum()).encode()).hexdigest()


@router.post("/{school_id}/students/{student_id}/parent-code", status_code=201)
def parent_code(school_id: int, student_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Code à remettre à la famille : le parent le saisit dans « Famille » et se retrouve associé à l'élève.
    Usage unique, 30 jours ; un code par parent."""
    s = managed_school(db, user, school_id)
    student = _school_student(db, s, student_id)
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
    expires = utcnow() + timedelta(days=INVITE_DAYS)
    db.add(ParentInvite(school_id=s.id, student_id=student.id, code_hash=invite_hash(raw), created_by=user.id, expires_at=expires))
    audit.record(db, user, "school.parent_code_created", student, "", school_id=s.id)
    db.commit()
    return {"code": f"{raw[:5]}-{raw[5:]}", "full_name": student.full_name, "school_name": s.name, "expires_at": expires.isoformat()}


@router.get("/{school_id}/stats")
def school_stats(school_id: int, user: User = Depends(staff), db: Session = Depends(get_db)):
    """Statistiques de l'établissement : effectifs, activité des 7 derniers jours, réussite par classe et par matière."""
    s = managed_school(db, user, school_id)
    classes = db.scalars(select(SchoolClass).where(SchoolClass.id.in_(_school_class_ids(db, s) or [0])).order_by(SchoolClass.name)).all()
    week_ago = utcnow() - timedelta(days=7)
    subjects = dict(db.execute(select(Subject.id, Subject.name)).all())
    by_subject: dict[int, list[int]] = {}
    all_students: set[int] = set()
    active_all: set[int] = set()
    out_classes = []
    for c in classes:
        ids = list(db.scalars(select(ClassMembership.student_id).where(ClassMembership.class_id == c.id)))
        all_students |= set(ids)
        active = set(db.scalars(select(Attempt.student_id).where(Attempt.student_id.in_(ids or [0]), Attempt.created_at >= week_ago)))
        active_all |= active
        attempted = correct = 0
        hidden = hidden_from_school(db, ids)  # choix des parents : résultats non partagés exclus
        shared = [i for i in ids if i not in hidden]
        for sid in shared:
            for a, _, course in _latest_attempts(db, sid):
                attempted += 1
                correct += bool(a.is_correct)
                tally = by_subject.setdefault(course.subject_id, [0, 0])
                tally[0] += 1
                tally[1] += bool(a.is_correct)
        exam_ids = list(db.scalars(select(MockExam.id).where(MockExam.class_id == c.id)))
        scores = [a.score / a.max_score for a in db.scalars(select(MockExamAttempt).where(
            MockExamAttempt.exam_id.in_(exam_ids or [0]), MockExamAttempt.student_id.in_(shared or [0]),
            MockExamAttempt.submitted_at.is_not(None))) if a.max_score]
        owner = db.get(User, c.teacher_id)
        out_classes.append({"id": c.id, "name": c.name, "level_label": level_label(c.level, c.serie),
                            "owner": owner.full_name if owner else "", "students": len(ids), "active_7d": len(active),
                            "success_rate": round(correct / attempted, 2) if attempted else None,
                            "mock_exam_average": round(sum(scores) / len(scores), 2) if scores else None})
    teachers = db.scalar(select(func.count(SchoolMember.id)).join(User, User.id == SchoolMember.user_id).where(
        SchoolMember.school_id == s.id, SchoolMember.status == "active", User.role == "teacher")) or 0
    return {
        "totals": {"classes": len(classes), "students": len(all_students), "teachers": teachers, "active_7d": len(active_all)},
        "classes": out_classes,
        "subjects": sorted(({"subject_id": k, "name": subjects.get(k, "?"), "attempted": v[0], "success_rate": round(v[1] / v[0], 2)}
                            for k, v in by_subject.items()), key=lambda x: x["name"]),
    }
