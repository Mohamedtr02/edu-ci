"""Journal d'audit des opérations sensibles : qui, quoi, sur quel compte, pourquoi."""
from sqlalchemy.orm import Session

from app.models import AuditLog, User


def label(user: User | None) -> str:
    if user is None:
        return ""
    ident = user.email or (f"identifiant {user.username}" if user.username else f"compte n°{user.id}")
    return f"{user.full_name} ({ident})"[:300]


def record(db: Session, actor: User | None, action: str, target: User | None = None, reason: str = "",
           target_label: str | None = None, **details) -> None:
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, target_user_id=target.id if target else None,
                    target_label=target_label if target_label is not None else label(target), reason=reason.strip(), details=details))
