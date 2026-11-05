import time
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import settings
from app.core.constants import LEVELS, SERIES
from app.core.deps import get_current_user
from app.core.security import (
    COOKIE_NAME,
    DUMMY_HASH,
    create_access_token,
    create_mfa_token,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.models import ClassTeacher, ParentStudentLink, Subject, User
from app.services.mailer import send_safely
from app.core.time import utcnow
from app.schemas.user import UserOut
from app.services import account, audit, lifecycle
from app.services.notifications import notify

router = APIRouter(prefix="/auth", tags=["auth"])

# Limitation simple des tentatives de connexion (mémoire du processus).
# En production avec plusieurs instances, la déplacer vers Redis ou le reverse proxy.
_failed: dict[str, list[float]] = defaultdict(list)
MAX_FAILED = 5
WINDOW_SECONDS = 15 * 60


def reset_rate_limits() -> None:
    _failed.clear()
    ratelimit.reset()


def _check_rate(key: str) -> None:
    now = time.time()
    recent = [t for t in _failed.get(key, []) if now - t < WINDOW_SECONDS]
    if recent:
        _failed[key] = recent
    else:  # pas d'entrée vide pour chaque adresse essayée : la mémoire ne grossit pas indéfiniment
        _failed.pop(key, None)
    if len(recent) >= MAX_FAILED:
        raise HTTPException(status_code=429, detail="Trop de tentatives. Réessaie dans quelques minutes.")


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    role: Literal["student", "parent", "teacher"]
    level: str | None = None
    serie: str | None = None  # élève du lycée : A, C (2nde) ; A1, A2, C, D (1ère, Terminale)
    subject_id: int | None = None  # enseignant : sa matière

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        return v.strip()


class LoginIn(BaseModel):
    # Adresse e-mail, ou identifiant d'un compte enfant créé par un parent.
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AuthOut(BaseModel):
    user: UserOut
    access_token: str
    token_type: str = "bearer"


class MfaChallenge(BaseModel):
    """Mot de passe correct, double authentification active : le code est demandé avant d'ouvrir la session."""
    mfa_required: bool = True
    mfa_token: str


def check_serie(level: str | None, serie: str | None) -> str | None:
    allowed = SERIES.get(level or "")
    if not allowed:
        return None  # collège : pas de série
    if serie not in allowed:
        raise HTTPException(status_code=422, detail=f"Choisis ta série : {', '.join(allowed)}.")
    return serie


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.access_token_minutes * 60,
        path="/",
    )


@router.post("/register", response_model=AuthOut, status_code=201)
def register(data: RegisterIn, response: Response, background: BackgroundTasks, request: Request, db: Session = Depends(get_db)):
    ratelimit.hit(f"register:{ratelimit.client_ip(request)}", 20, 3600)
    email = data.email.lower()
    if data.role == "student":
        if data.level not in LEVELS:
            raise HTTPException(status_code=422, detail="Choisis ton niveau scolaire.")
        level = data.level
        serie = check_serie(level, data.serie)
    else:
        level = serie = None
    subject_id = None
    if data.role == "teacher":
        if not data.subject_id or db.get(Subject, data.subject_id) is None:
            raise HTTPException(status_code=422, detail="Choisis la matière que tu enseignes.")
        subject_id = data.subject_id
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")
    user = User(
        email=email,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        role=data.role,
        level=level,
        serie=serie,
        subject_id=subject_id,
    )
    db.add(user)
    db.flush()
    account.send_verification(db, background, user)
    db.commit()
    token = create_access_token(user.id, user.role, user.token_version or 0)
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)


@router.post("/login", response_model=AuthOut | MfaChallenge)
def login(data: LoginIn, response: Response, db: Session = Depends(get_db)):
    email = data.email.strip().lower()
    _check_rate(email)
    user = db.scalar(select(User).where((User.email if "@" in email else User.username) == email))
    ok = verify_password(data.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok:
        _failed[email].append(time.time())
        raise HTTPException(status_code=401, detail="Identifiant ou mot de passe incorrect.")
    if not user.is_active:
        # Le mot de passe est juste : on peut expliquer pourquoi l'accès est fermé sans rien révéler à un tiers.
        if user.deletion_scheduled_at:
            raise HTTPException(status_code=403, detail=f"Ce compte sera supprimé le {user.deletion_scheduled_at:%d/%m/%Y}. "
                                                        "Pour annuler, écris à l'assistance avant cette date.")
        raise HTTPException(status_code=403, detail="Ce compte est suspendu. Écris à l'assistance pour en savoir plus.")
    _failed.pop(email, None)
    if user.mfa_enabled:
        return MfaChallenge(mfa_token=create_mfa_token(user.id, user.token_version or 0))
    token = create_access_token(user.id, user.role, user.token_version or 0)
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    level: str | None = None
    serie: str | None = None
    subject_id: int | None = None


@router.patch("/me", response_model=UserOut)
def update_me(data: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if data.full_name:
        user.full_name = data.full_name.strip()
    if data.level is not None:
        if user.role != "student":
            raise HTTPException(status_code=400, detail="Seuls les élèves ont un niveau scolaire.")
        if data.level not in LEVELS:
            raise HTTPException(status_code=422, detail="Niveau inconnu.")
        user.level = data.level
        user.serie = check_serie(data.level, data.serie)
    elif data.serie is not None and user.role == "student":
        user.serie = check_serie(user.level, data.serie)
    if data.subject_id is not None and data.subject_id != user.subject_id:
        if user.role != "teacher":
            raise HTTPException(status_code=400, detail="Seuls les enseignants ont une matière.")
        if db.get(Subject, data.subject_id) is None:
            raise HTTPException(status_code=422, detail="Matière inconnue.")
        if db.scalar(select(ClassTeacher.id).where(ClassTeacher.teacher_id == user.id).limit(1)):
            raise HTTPException(status_code=409, detail="Tu enseignes déjà cette matière dans des classes : demande à un administrateur de la changer.")
        user.subject_id = data.subject_id
    db.commit()
    return user


# --- Vérification de l'adresse, mot de passe oublié, changement de mot de passe ou d'adresse ---

class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EmailIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class EmailChangeIn(BaseModel):
    new_email: EmailStr
    password: str = Field(min_length=1, max_length=128)


@router.post("/verify-email")
def verify_email(data: TokenIn, background: BackgroundTasks, request: Request, db: Session = Depends(get_db)):
    """Lien reçu par e-mail : confirme l'adresse de l'inscription, ou la nouvelle adresse demandée."""
    ratelimit.hit(f"verify-ip:{ratelimit.client_ip(request)}", 30, 3600)
    token = account.find_token(db, data.token, (account.VERIFY, account.CHANGE))
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail=account.INVALID)
    if token.purpose == account.CHANGE:
        new_email = (token.new_email or "").lower()
        if db.scalar(select(User.id).where(User.email == new_email, User.id != user.id)):
            db.commit()  # le lien est consommé dans tous les cas
            raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée par un autre compte.")
        old_email = user.email
        user.email = new_email
        user.email_verified_at = utcnow()
        account.notify_email_changed(background, old_email, user)
    elif not user.email_verified_at:
        user.email_verified_at = utcnow()
    db.commit()
    return {"detail": "Adresse e-mail confirmée.", "email": user.email}


@router.post("/resend-verification", status_code=202)
def resend_verification(background: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.email_verified:
        return {"detail": "Ton adresse e-mail est déjà confirmée."}
    ratelimit.hit(f"resend:{user.id}", 3, 3600, "Tu as déjà demandé plusieurs e-mails : regarde aussi dans les courriers indésirables, puis réessaie dans une heure.")
    account.send_verification(db, background, user)
    db.commit()
    return {"detail": f"Un nouveau lien a été envoyé à {user.email}."}


SENT_IF_EXISTS = "Si un compte existe avec cette adresse, un lien pour choisir un nouveau mot de passe vient d'y être envoyé."


@router.post("/forgot-password", status_code=202)
def forgot_password(data: EmailIn, background: BackgroundTasks, request: Request, db: Session = Depends(get_db)):
    """Même réponse que le compte existe ou non : on ne révèle pas quelles adresses sont inscrites."""
    email = data.email.lower()
    ratelimit.hit(f"forgot-ip:{ratelimit.client_ip(request)}", 10, 3600)
    try:
        ratelimit.hit(f"forgot:{email}", 3, 3600)
    except HTTPException:
        return {"detail": SENT_IF_EXISTS}  # silencieux : une réponse différente révélerait l'adresse
    user = db.scalar(select(User).where(User.email == email))
    if user and user.is_active:
        account.send_password_reset(db, background, user)
        db.commit()
    return {"detail": SENT_IF_EXISTS}


@router.post("/reset-password")
def reset_password(data: ResetIn, background: BackgroundTasks, request: Request, db: Session = Depends(get_db)):
    ratelimit.hit(f"reset-ip:{ratelimit.client_ip(request)}", 20, 3600)
    token = account.find_token(db, data.token, (account.RESET,))
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail=account.INVALID)
    user.password_hash = hash_password(data.password)
    user.token_version = (user.token_version or 0) + 1  # toutes les sessions ouvertes sont déconnectées
    if not user.email_verified_at:
        user.email_verified_at = utcnow()  # le lien reçu prouve l'accès à la boîte
    _failed.pop(user.email, None)
    account.notify_password_changed(background, user)
    db.commit()
    return {"detail": "Mot de passe modifié. Tu peux te connecter avec ton nouveau mot de passe."}


@router.post("/change-password", response_model=AuthOut)
def change_password(data: PasswordChangeIn, response: Response, background: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ratelimit.hit(f"change-pw:{user.id}", 5, WINDOW_SECONDS, "Trop de tentatives. Réessaie dans quelques minutes.")
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Mot de passe actuel incorrect.")
    user.password_hash = hash_password(data.new_password)
    user.token_version = (user.token_version or 0) + 1  # les autres appareils sont déconnectés
    account.notify_password_changed(background, user)
    db.commit()
    token = create_access_token(user.id, user.role, user.token_version)  # cette session-ci reste ouverte
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)


@router.post("/change-email", status_code=202)
def change_email(data: EmailChangeIn, background: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ratelimit.hit(f"change-email:{user.id}", 5, 3600)
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Mot de passe incorrect.")
    new_email = data.new_email.lower()
    if new_email == user.email:
        raise HTTPException(status_code=422, detail="C'est déjà ton adresse actuelle.")
    if db.scalar(select(User.id).where(User.email == new_email)):
        raise HTTPException(status_code=409, detail="Cette adresse e-mail est déjà utilisée.")
    account.send_email_change(db, background, user, new_email)
    db.commit()
    return {"detail": f"Un lien de confirmation a été envoyé à {new_email}. Ton adresse actuelle reste active tant qu'il n'est pas ouvert."}


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="", max_length=1000)


@router.post("/delete-account", status_code=202)
def delete_account(data: DeleteAccountIn, response: Response, background: BackgroundTasks, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """L'utilisateur demande la suppression de son compte : bloqué tout de suite, effacé après le délai de récupération."""
    ratelimit.hit(f"delete-account:{user.id}", 5, WINDOW_SECONDS, "Trop de tentatives. Réessaie dans quelques minutes.")
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Mot de passe incorrect.")
    if lifecycle.last_active_admin(db, user):
        raise HTTPException(status_code=409, detail="Tu es le dernier administrateur actif : nomme d'abord un autre administrateur.")
    lifecycle.schedule_deletion(db, user, user, data.reason or "Demande de l'utilisateur")
    if user.role == "student":
        parents = db.scalars(select(ParentStudentLink.parent_id).where(ParentStudentLink.student_id == user.id,
                                                                       ParentStudentLink.status == "accepted"))
        notify(db, list(parents), "Suppression d'un compte élève", f"{user.full_name} a demandé la suppression de son compte Edu-CI.")
    when = f"{user.deletion_scheduled_at:%d/%m/%Y}"
    background.add_task(send_safely, user.email, "Suppression de ton compte Edu-CI",
                        f"Bonjour {user.full_name},\n\nTa demande de suppression a bien été enregistrée. Ton compte est désactivé "
                        f"et sera définitivement supprimé le {when}.\n\nTu as changé d'avis ? Réponds à ce message ou écris à "
                        "l'assistance avant cette date pour le récupérer.")
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"detail": f"Ton compte est désactivé et sera supprimé le {when}. Tu peux encore le récupérer d'ici là en écrivant à l'assistance."}
