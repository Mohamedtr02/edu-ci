"""Super administrateur : boîte de l'assistance (réponse par e-mail) et état des sauvegardes (lecture seule)."""
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.support import TOPICS
from app.core.config import settings
from app.core.deps import require_roles
from app.core.time import utcnow
from app.db.session import get_db
from app.models import SupportRequest, User
from app.services import audit
from app.services.mailer import MailError, send, send_safely

router = APIRouter(prefix="/admin", tags=["administration"])
admin_only = require_roles("admin")


def _out(db: Session, r: SupportRequest) -> dict:
    by = db.get(User, r.answered_by) if r.answered_by else None
    return {"id": r.id, "name": r.name, "email": r.email, "topic": TOPICS.get(r.topic, r.topic), "message": r.message,
            "status": r.status, "reply": r.reply, "answered_by": by.full_name if by else None,
            "answered_at": r.answered_at.isoformat() if r.answered_at else None, "created_at": r.created_at.isoformat(),
            "user_id": r.user_id}


@router.get("/support")
def support_inbox(status: str = "open", _: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = select(SupportRequest).order_by(SupportRequest.id.desc()).limit(200)
    if status != "all":
        q = q.where(SupportRequest.status == status)
    return [_out(db, r) for r in db.scalars(q)]


class ReplyIn(BaseModel):
    message: str = Field(min_length=5, max_length=5000)


def _request(db: Session, request_id: int) -> SupportRequest:
    r = db.get(SupportRequest, request_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    return r


@router.post("/support/{request_id}/reply")
def reply(request_id: int, data: ReplyIn, background: BackgroundTasks, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Répond par e-mail à l'adresse saisie dans le formulaire ; la réponse est gardée avec la demande."""
    r = _request(db, request_id)
    r.reply, r.status, r.answered_by, r.answered_at = data.message.strip(), "answered", admin.id, utcnow()
    audit.record(db, admin, "support.answered", db.get(User, r.user_id) if r.user_id else None, "",
                 target_label=f"Demande d'assistance n°{r.id} ({r.email})", request_id=r.id)
    db.commit()
    background.add_task(send_safely, r.email, f"Réponse de l'assistance Edu-CI : {TOPICS.get(r.topic, r.topic)}",
                        f"Bonjour {r.name},\n\n{r.reply}\n\n— L'équipe Edu-CI\n\nVotre message :\n> "
                        + r.message.replace("\n", "\n> "), settings.support_email or settings.smtp_from)
    return _out(db, r)


@router.post("/support/{request_id}/status")
def set_status(request_id: int, status: str, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if status not in ("open", "closed"):
        raise HTTPException(status_code=422, detail="Statut inconnu.")
    r = _request(db, request_id)
    r.status = status if status == "closed" or not r.reply else "answered"
    db.commit()
    return _out(db, r)


@router.get("/email")
def email_status(_: User = Depends(admin_only)):
    """Configuration de l'envoi (sans aucun secret : seulement « renseigné » ou non)."""
    return {"backend": settings.email_backend, "smtp_host": settings.smtp_host, "smtp_port": settings.smtp_port,
            "smtp_user": settings.smtp_user, "smtp_from": settings.smtp_from, "smtp_password_set": bool(settings.smtp_password),
            "brevo_api_key_set": bool(settings.brevo_api_key), "app_url": settings.app_url}


@router.post("/email/test")
def email_test(admin: User = Depends(admin_only)):
    """Envoie tout de suite un e-mail à l'adresse du super administrateur et renvoie l'erreur exacte en cas d'échec."""
    try:
        send(admin.email, "Test d'envoi Edu-CI", "Si tu lis ce message, l'envoi des e-mails fonctionne.")
    except MailError as e:
        return {"ok": False, "error": str(e)[:500]}
    return {"ok": True, "detail": f"E-mail envoyé à {admin.email}. Regarde aussi dans les courriers indésirables."}


@router.get("/backups")
def backups(_: User = Depends(admin_only)):
    """Dernières exécutions de la sauvegarde GitHub Actions, si un jeton en lecture seule est configuré.
    La restauration reste manuelle (docs/SAUVEGARDES.md) : aucun bouton ne peut écraser la base d'ici."""
    repo, token = settings.backup_repo, settings.backup_status_token
    info = {"configured": bool(repo and token), "repo": repo, "runs": [], "error": None,
            "actions_url": f"https://github.com/{repo}/actions/workflows/sauvegarde.yml" if repo else None}
    if not info["configured"]:
        return info
    try:
        r = httpx.get(f"https://api.github.com/repos/{repo}/actions/workflows/sauvegarde.yml/runs", params={"per_page": 10},
                      headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=10)
        r.raise_for_status()
        info["runs"] = [{"id": w["id"], "status": w["status"], "conclusion": w["conclusion"], "event": w["event"],
                         "created_at": w["created_at"], "url": w["html_url"]} for w in r.json().get("workflow_runs", [])]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        info["error"] = f"GitHub injoignable ou jeton refusé ({type(exc).__name__})."
    return info
