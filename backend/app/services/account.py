"""Liens envoyés par e-mail (vérification, mot de passe oublié, changement d'adresse) et messages associés."""
import hashlib
import secrets
from datetime import timedelta

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import utcnow
from app.models import AccountToken, User
from app.services.mailer import link, send_safely

VERIFY, RESET, CHANGE = "verify_email", "reset_password", "change_email"
INVALID = "Ce lien n'est plus valable : il a expiré ou a déjà servi. Demande un nouveau lien."


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def create_token(db: Session, user: User, purpose: str, lifetime: timedelta, new_email: str | None = None) -> str:
    """Nouveau lien pour cet usage ; les liens précédents encore valables pour le même usage sont annulés."""
    now = utcnow()
    db.execute(update(AccountToken)
               .where(AccountToken.user_id == user.id, AccountToken.purpose == purpose, AccountToken.used_at.is_(None))
               .values(used_at=now))
    raw = secrets.token_urlsafe(32)
    db.add(AccountToken(user_id=user.id, purpose=purpose, token_hash=_hash(raw), new_email=new_email, expires_at=now + lifetime))
    return raw


def find_token(db: Session, raw: str, purposes: tuple[str, ...]) -> AccountToken:
    """Valide le lien (bon usage, non expiré, jamais utilisé) et le marque comme utilisé."""
    token = db.scalar(select(AccountToken).where(AccountToken.token_hash == _hash(raw or "")))
    if token is None or token.purpose not in purposes or token.used_at is not None or token.expires_at < utcnow():
        raise HTTPException(status_code=400, detail=INVALID)
    token.used_at = utcnow()
    return token


def send_verification(db: Session, background: BackgroundTasks, user: User) -> None:
    raw = create_token(db, user, VERIFY, timedelta(hours=settings.email_verify_hours))
    background.add_task(send_safely, user.email, "Confirme ton adresse e-mail",
                        f"Bonjour {user.full_name},\n\nBienvenue sur Edu-CI ! Pour confirmer ton adresse e-mail, ouvre ce lien :\n\n"
                        f"{link('/verifier-email?token=' + raw)}\n\nCe lien est valable {settings.email_verify_hours} heures "
                        "et ne peut servir qu'une fois.")


def send_password_reset(db: Session, background: BackgroundTasks, user: User) -> None:
    raw = create_token(db, user, RESET, timedelta(minutes=settings.password_reset_minutes))
    background.add_task(send_safely, user.email, "Réinitialise ton mot de passe",
                        f"Bonjour {user.full_name},\n\nUne demande de nouveau mot de passe a été faite pour ton compte Edu-CI. "
                        f"Pour choisir un nouveau mot de passe, ouvre ce lien :\n\n{link('/reinitialiser-mot-de-passe?token=' + raw)}\n\n"
                        f"Ce lien est valable {settings.password_reset_minutes} minutes et ne peut servir qu'une fois. "
                        "Si tu n'as rien demandé, ignore ce message : ton mot de passe actuel reste valable.")


def send_email_change(db: Session, background: BackgroundTasks, user: User, new_email: str) -> None:
    raw = create_token(db, user, CHANGE, timedelta(hours=settings.email_verify_hours), new_email=new_email)
    background.add_task(send_safely, new_email, "Confirme ta nouvelle adresse e-mail",
                        f"Bonjour {user.full_name},\n\nPour utiliser cette adresse avec ton compte Edu-CI, ouvre ce lien :\n\n"
                        f"{link('/verifier-email?token=' + raw)}\n\nTant que tu ne l'as pas ouvert, ton ancienne adresse reste active.")
    background.add_task(send_safely, user.email, "Changement d'adresse e-mail demandé",
                        f"Bonjour {user.full_name},\n\nUn changement d'adresse e-mail a été demandé pour ton compte Edu-CI, "
                        f"vers {_mask(new_email)}. Si ce n'est pas toi, change ton mot de passe tout de suite et préviens l'assistance.")


def notify_password_changed(background: BackgroundTasks, user: User) -> None:
    background.add_task(send_safely, user.email, "Ton mot de passe a été modifié",
                        f"Bonjour {user.full_name},\n\nLe mot de passe de ton compte Edu-CI vient d'être modifié et tes autres sessions "
                        "ont été déconnectées. Si ce n'est pas toi, utilise « Mot de passe oublié » tout de suite et préviens l'assistance.")


def notify_email_changed(background: BackgroundTasks, old_email: str, user: User) -> None:
    background.add_task(send_safely, old_email, "Ton adresse e-mail a été modifiée",
                        f"Bonjour {user.full_name},\n\nTon compte Edu-CI utilise désormais l'adresse {_mask(user.email)}. "
                        "Si ce n'est pas toi, préviens l'assistance immédiatement.")


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return (name[:2] + "•••@" + domain) if domain else email
