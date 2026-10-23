from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notification


def notify(
    db: Session,
    user_ids: Iterable[int],
    title: str,
    body: str = "",
    link: str | None = None,
    dedup_key: str | None = None,
) -> int:
    """Crée une notification par destinataire. Avec dedup_key, n'en crée pas deux fois."""
    created = 0
    for uid in set(user_ids):
        if dedup_key:
            exists = db.scalar(
                select(Notification.id).where(Notification.user_id == uid, Notification.dedup_key == dedup_key)
            )
            if exists:
                continue
        db.add(Notification(user_id=uid, title=title, body=body, link=link, dedup_key=dedup_key))
        created += 1
    return created
