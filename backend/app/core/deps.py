import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import COOKIE_NAME, decode_access_token
from app.db.session import get_db
from app.models import User


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = None
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token:
        token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Connexion requise.")
    try:
        payload = decode_access_token(token)
        if payload.get("purpose"):  # jeton intermédiaire (étape du code de double authentification) : pas une session
            raise KeyError("purpose")
        user_id = int(payload["sub"])
        token_version = int(payload.get("tv", 0))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Session expirée. Reconnecte-toi.")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Compte introuvable ou désactivé.")
    if token_version != (user.token_version or 0):  # mot de passe changé depuis : session révoquée
        raise HTTPException(status_code=401, detail="Session expirée. Reconnecte-toi.")
    return user


def require_verified(user: User = Depends(get_current_user)) -> User:
    """Actions qui engagent d'autres personnes (rattacher un parent, rejoindre une classe) : adresse vérifiée exigée."""
    if not user.email_verified:
        raise HTTPException(status_code=403, detail="Vérifie d'abord ton adresse e-mail : clique sur le lien reçu (ou renvoie-le depuis le bandeau en haut de page).")
    return user


MFA_REQUIRED = ("Double authentification obligatoire pour les administrateurs : active-la dans « Mon compte » "
                "avant d'utiliser l'administration.")


def require_roles(*roles: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Action non autorisée pour ce profil.")
        if user.role == "admin" and settings.require_admin_mfa and not user.mfa_enabled:
            raise HTTPException(status_code=403, detail=MFA_REQUIRED)
        return user

    return dependency
