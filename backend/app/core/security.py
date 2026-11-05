from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import settings

COOKIE_NAME = "edu_ci_token"
_ph = PasswordHasher()
# Hash factice : comparé quand l'e-mail est inconnu pour garder un temps de réponse similaire.
DUMMY_HASH = _ph.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: int, role: str, token_version: int = 0) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode(
        {"sub": str(user_id), "role": role, "tv": token_version, "exp": expires},
        settings.secret_key,
        algorithm="HS256",
    )


def create_mfa_token(user_id: int, token_version: int) -> str:
    """Jeton intermédiaire après un mot de passe correct : n'ouvre pas de session, seulement l'étape du code (5 min)."""
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    return jwt.encode({"sub": str(user_id), "tv": token_version, "purpose": "mfa", "exp": expires}, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    """Lève jwt.PyJWTError si le jeton est invalide ou expiré."""
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])
