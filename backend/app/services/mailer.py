"""Envoi des e-mails : console (développement), SMTP (Gmail…) ou Brevo (API web).

Les envois partent en tâche de fond : la réponse de l'API ne dépend ni de la lenteur du fournisseur ni de l'existence
du compte (pas d'information sur les adresses inscrites). Un échec est journalisé, jamais montré à l'utilisateur.
"""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

import httpx

from app.core.config import settings

log = logging.getLogger("edu-ci.mail")
SENDER_NAME = "Edu-CI"
# Boîte de réception des tests : les e-mails « console » y sont aussi conservés.
outbox: list[dict] = []


class MailError(Exception):
    pass


def _footer() -> str:
    return ("\n\n—\nEdu-CI, la plateforme éducative de Côte d'Ivoire.\n"
            "Si tu n'es pas à l'origine de ce message, ignore-le ou réponds pour prévenir l'assistance.")


def send(to: str, subject: str, text: str, reply_to: str | None = None) -> None:
    """Envoie un e-mail en texte simple. Lève MailError si le fournisseur refuse."""
    body = text + _footer()
    backend = (settings.email_backend or "console").lower()
    if backend == "console" or settings.environment == "test":
        outbox.append({"to": to, "subject": subject, "text": body, "reply_to": reply_to})
        # Niveau « warning » : visible dans le journal du serveur (uvicorn masque « info »).
        log.warning("E-mail (mode console, non envoyé) à %s : %s\n%s", to, subject, body)
        return
    sender = settings.smtp_from or settings.smtp_user
    if not sender:
        raise MailError("SMTP_FROM n'est pas défini.")
    if backend == "smtp":
        msg = EmailMessage()
        msg["From"] = formataddr((SENDER_NAME, sender))
        msg["To"] = to
        msg["Subject"] = subject
        if reply_to:
            msg["Reply-To"] = reply_to
        msg.set_content(body)
        try:
            with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password or "")
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as e:
            raise MailError(f"Envoi SMTP impossible : {e}") from e
        return
    if backend == "brevo":
        payload = {"sender": {"name": SENDER_NAME, "email": sender}, "to": [{"email": to}], "subject": subject, "textContent": body}
        if reply_to:
            payload["replyTo"] = {"email": reply_to}
        try:
            r = httpx.post("https://api.brevo.com/v3/smtp/email", json=payload, headers={"api-key": settings.brevo_api_key or ""}, timeout=20)
        except httpx.HTTPError as e:
            raise MailError(f"Brevo injoignable : {e}") from e
        if r.status_code >= 400:
            raise MailError(f"Brevo a refusé l'envoi ({r.status_code}) : {r.text[:200]}")
        return
    raise MailError(f"EMAIL_BACKEND inconnu : {backend}")


def send_safely(to: str, subject: str, text: str, reply_to: str | None = None) -> None:
    """Version pour les tâches de fond : l'échec est journalisé (Render → Logs).
    Sans adresse (compte enfant créé par un parent), rien n'est envoyé."""
    if not to:
        return
    try:
        send(to, subject, text, reply_to)
    except MailError:
        log.exception("Échec d'envoi d'e-mail à %s (%s)", to, subject)


def link(path: str) -> str:
    return settings.app_url.rstrip("/") + path
