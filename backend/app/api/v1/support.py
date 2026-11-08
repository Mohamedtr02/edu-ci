from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, EmailStr, Field

from app.core import ratelimit
from app.core.config import settings
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import SupportRequest, User
from app.services.mailer import link as site_link
from app.services.mailer import send_safely
from app.services.notifications import notify

router = APIRouter(prefix="/support", tags=["assistance"])

TOPICS = {
    "compte": "Compte et connexion",
    "parent": "Lien parent / élève",
    "classe": "Classe ou école",
    "contenu": "Erreur dans un contenu",
    "partenariat": "Partenariat (école, établissement)",
    "autre": "Autre",
}


class SupportIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    topic: Literal["compte", "parent", "classe", "contenu", "partenariat", "autre"]
    message: str = Field(min_length=10, max_length=5000)


@router.post("", status_code=202)
def contact_support(data: SupportIn, background: BackgroundTasks, request: Request, db: Session = Depends(get_db)):
    """Formulaire d'assistance, ouvert sans connexion (compte perdu…). Le message part vers la boîte de l'assistance ;
    « Répondre » s'adresse directement à l'expéditeur. Aucun accusé n'est envoyé à l'adresse saisie (pas d'envoi
    vers une adresse quelconque à la demande d'un inconnu)."""
    ip = ratelimit.client_ip(request)
    ratelimit.hit(f"support:{ip}", 5, 3600, "Tu as déjà envoyé plusieurs messages : l'équipe te répondra. Réessaie dans une heure.")
    inbox = settings.support_email or settings.smtp_from or "assistance@edu-ci.local"
    topic = TOPICS[data.topic]
    text = (f"Nouvelle demande d'assistance\n\nSujet : {topic}\nNom : {data.name.strip()}\nAdresse : {data.email}\n"
            f"Adresse IP : {ip}\n\n{data.message.strip()}")
    email = str(data.email).lower()
    known = db.scalar(select(User.id).where(User.email == email))
    req = SupportRequest(user_id=known, name=data.name.strip(), email=email, topic=data.topic, message=data.message.strip())
    db.add(req)
    admins = list(db.scalars(select(User.id).where(User.role == "admin", User.is_active.is_(True))))
    notify(db, admins, "Nouvelle demande d'assistance", f"{topic} : {data.name.strip()}", link="/admin/support")
    db.commit()
    text += f"\n\nÀ traiter dans l'administration : {site_link('/admin/support')}"
    background.add_task(send_safely, inbox, f"[Assistance] {topic} : {data.name.strip()}", text, str(data.email))
    return {"detail": "Message envoyé. L'équipe Edu-CI te répondra par e-mail."}
