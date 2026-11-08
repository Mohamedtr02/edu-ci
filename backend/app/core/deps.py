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
    if user.email and not user.email_verified and not request.url.path.startswith(_UNVERIFIED_OPEN):
        raise HTTPException(status_code=403, detail=EMAIL_NOT_VERIFIED)
    if user.role == "student" and not _parental_exempt(request.url.path):
        from app.services.parental import enforce

        enforce(db, user)  # autorisations parentales : temps compté, accès bloqué hors plage ou au-delà de la durée (423)
    return user


EMAIL_NOT_VERIFIED = ("Confirme d'abord ton adresse e-mail : ouvre le lien reçu (pense aux courriers indésirables) "
                      "ou demande un nouveau lien.")
# Avant confirmation de l'adresse : seulement le compte (renvoi du lien, changement d'adresse, déconnexion).
_UNVERIFIED_OPEN = ("/api/v1/auth/",)

# Restent ouverts malgré les autorisations parentales : compte et déconnexion, notifications, état des autorisations,
# liens avec les parents (dont la demande de retrait), et la remise d'une évaluation commencée.
_EXEMPT_PREFIXES = ("/api/v1/auth/", "/api/v1/notifications", "/api/v1/parental", "/api/v1/links")


def _parental_exempt(path: str) -> bool:
    return path.startswith(_EXEMPT_PREFIXES) or (path.startswith("/api/v1/mock-attempts/") and path.endswith("/submit"))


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
