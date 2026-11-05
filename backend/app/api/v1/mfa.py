"""Double authentification (TOTP) : mise en place, activation, codes de secours, étape du code à la connexion."""
import base64
import hashlib

import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.auth import WINDOW_SECONDS, AuthOut, _set_cookie
from app.core import ratelimit, totp
from app.core.config import settings
from app.core.deps import get_current_user
from app.core.security import create_access_token, decode_access_token, verify_password
from app.core.time import utcnow
from app.db.session import get_db
from app.models import User
from app.schemas.user import UserOut
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])
BAD_CODE = "Code incorrect ou expiré."


def _fernet() -> Fernet:
    digest = hashlib.sha256(f"edu-ci-totp:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _secret(user: User) -> str | None:
    try:
        return _fernet().decrypt(user.totp_secret.encode()).decode() if user.totp_secret else None
    except InvalidToken:  # SECRET_KEY changé : la double authentification doit être réinitialisée par un administrateur
        return None


def required_for(user: User) -> bool:
    return user.role == "admin" and settings.require_admin_mfa


def check_code(db: Session, user: User, code: str, allow_recovery: bool = True) -> bool:
    """Code de l'application (anti-rejeu) ou code de secours (usage unique). Tentatives limitées."""
    ratelimit.hit(f"mfa:{user.id}", 5, WINDOW_SECONDS, "Trop de codes essayés. Réessaie dans quelques minutes.")
    secret = _secret(user)
    step = totp.verify(secret, code, user.totp_last_step) if secret else None
    if step is not None:
        user.totp_last_step = step
        return True
    if allow_recovery and user.totp_recovery:
        h = totp.hash_recovery(code)
        if h in user.totp_recovery:
            user.totp_recovery = [x for x in user.totp_recovery if x != h]  # usage unique
            audit.record(db, user, "mfa.recovery_code_used", user, "", remaining=len(user.totp_recovery))
            return True
    return False


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableIn(PasswordIn):
    code: str = Field(min_length=6, max_length=20)


class MfaLoginIn(BaseModel):
    mfa_token: str = Field(min_length=10, max_length=2000)
    code: str = Field(min_length=6, max_length=20)


@router.get("/2fa")
def status(user: User = Depends(get_current_user)):
    return {"enabled": user.mfa_enabled, "required": required_for(user), "recovery_left": len(user.totp_recovery or [])}


@router.post("/2fa/setup")
def setup(data: PasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Nouveau secret, à enregistrer dans l'application d'authentification. Rien n'est actif avant la confirmation d'un code."""
    ratelimit.hit(f"mfa-setup:{user.id}", 5, WINDOW_SECONDS, "Trop de tentatives. Réessaie dans quelques minutes.")
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="La double authentification est déjà active.")
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Mot de passe incorrect.")
    secret = totp.new_secret()
    user.totp_secret = _fernet().encrypt(secret.encode()).decode()
    user.totp_last_step = None
    db.commit()
    account = user.email or user.username or f"compte-{user.id}"
    return {"secret": secret, "uri": totp.otpauth_uri(secret, account)}


@router.post("/2fa/enable", response_model=None)
def enable(data: CodeIn, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="La double authentification est déjà active.")
    if not user.totp_secret or not check_code(db, user, data.code, allow_recovery=False):
        raise HTTPException(status_code=400, detail=BAD_CODE)
    codes = totp.new_recovery_codes()
    user.totp_recovery = [totp.hash_recovery(c) for c in codes]
    user.totp_enabled_at = utcnow()
    user.token_version = (user.token_version or 0) + 1  # sessions ouvertes sans code : fermées
    audit.record(db, user, "mfa.enabled", user)
    db.commit()
    token = create_access_token(user.id, user.role, user.token_version)
    _set_cookie(response, token)
    return {"recovery_codes": codes, "access_token": token, "user": UserOut.model_validate(user).model_dump()}


@router.post("/2fa/recovery-codes")
def regenerate(data: CodeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.mfa_enabled or not check_code(db, user, data.code, allow_recovery=False):
        raise HTTPException(status_code=400, detail=BAD_CODE)
    codes = totp.new_recovery_codes()
    user.totp_recovery = [totp.hash_recovery(c) for c in codes]
    audit.record(db, user, "mfa.recovery_regenerated", user)
    db.commit()
    return {"recovery_codes": codes}


@router.post("/2fa/disable")
def disable(data: DisableIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.mfa_enabled:
        raise HTTPException(status_code=409, detail="La double authentification n'est pas active.")
    if required_for(user):
        raise HTTPException(status_code=409, detail="Obligatoire pour les administrateurs : elle ne peut pas être désactivée.")
    if not verify_password(data.password, user.password_hash) or not check_code(db, user, data.code):
        raise HTTPException(status_code=400, detail="Mot de passe ou code incorrect.")
    clear(user)
    audit.record(db, user, "mfa.disabled", user)
    db.commit()
    return {"detail": "Double authentification désactivée."}


def clear(user: User) -> None:
    user.totp_secret = user.totp_enabled_at = user.totp_last_step = user.totp_recovery = None
    user.token_version = (user.token_version or 0) + 1


@router.post("/login/mfa", response_model=AuthOut)
def login_mfa(data: MfaLoginIn, response: Response, db: Session = Depends(get_db)):
    """Deuxième étape de la connexion : code de l'application ou code de secours."""
    try:
        payload = decode_access_token(data.mfa_token)
        if payload.get("purpose") != "mfa":
            raise ValueError
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Étape expirée : reconnecte-toi.")
    if user is None or not user.is_active or int(payload.get("tv", 0)) != (user.token_version or 0) or not user.mfa_enabled:
        raise HTTPException(status_code=401, detail="Étape expirée : reconnecte-toi.")
    if not check_code(db, user, data.code):
        db.commit()
        raise HTTPException(status_code=400, detail=BAD_CODE)
    db.commit()
    token = create_access_token(user.id, user.role, user.token_version or 0)
    _set_cookie(response, token)
    return AuthOut(user=UserOut.model_validate(user), access_token=token)
