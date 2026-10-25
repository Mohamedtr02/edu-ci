import time
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import LEVELS, SERIES
from app.core.deps import get_current_user
from app.core.security import (
    COOKIE_NAME,
    DUMMY_HASH,
    create_access_token,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.models import ClassTeacher, Subject, User
from app.schemas.user import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# Limitation simple des tentatives de connexion (mémoire du processus).
# En production avec plusieurs instances, la déplacer vers Redis ou le reverse proxy.
_failed: dict[str, list[float]] = defaultdict(list)
MAX_FAILED = 5
WINDOW_SECONDS = 15 * 60


def reset_rate_limits() -> None:
    _failed.clear()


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
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class AuthOut(BaseModel):
    user: UserOut
    access_token: str
    token_type: str = "bearer"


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
def register(data: RegisterIn, response: Response, db: Session = Depends(get_db)):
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
    db.commit()
    token = create_access_token(user.id, user.role)
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)


@router.post("/login", response_model=AuthOut)
def login(data: LoginIn, response: Response, db: Session = Depends(get_db)):
    email = data.email.lower()
    _check_rate(email)
    user = db.scalar(select(User).where(User.email == email))
    ok = verify_password(data.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok or not user.is_active:
        _failed[email].append(time.time())
        raise HTTPException(status_code=401, detail="E-mail ou mot de passe incorrect.")
    _failed.pop(email, None)
    token = create_access_token(user.id, user.role)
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
