from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import ALL_ROLES
from app.core.deps import require_roles
from app.core.time import today
from app.db.session import get_db
from app.models import AIMessage, ClassTeacher, Course, Document, Subject, User
from app.services import audit
from app.services.ai_config import get_ai_config
from app.services.reminders import run_reminders

router = APIRouter(prefix="/admin", tags=["administration"])


@router.get("/users")
def users(role: str | None = None, q: str | None = None, _: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    query = select(User).order_by(User.id.desc()).limit(200)
    if role:
        query = query.where(User.role == role)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(User.email).like(like) | func.lower(User.full_name).like(like))
    return [
        {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "level": u.level, "serie": u.serie, "is_active": u.is_active, "subject_id": u.subject_id, "created_at": u.created_at.isoformat()}
        for u in db.scalars(query)
    ]


class UserPatch(BaseModel):
    is_active: bool | None = None
    role: str | None = None
    subject_id: int | None = None


@router.patch("/users/{user_id}")
def patch_user(user_id: int, data: UserPatch, admin: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if u.id == admin.id:
        raise HTTPException(status_code=400, detail="Tu ne peux pas modifier ton propre compte ici.")
    if data.role is not None:
        if data.role not in ALL_ROLES:
            raise HTTPException(status_code=422, detail="Rôle inconnu.")
        if data.role != u.role:
            audit.record(db, admin, "account.role_changed", u, "", old=u.role, new=data.role)
        u.role = data.role
    if data.is_active is not None and data.is_active != u.is_active:
        u.is_active = data.is_active
        audit.record(db, admin, "account.reactivated" if data.is_active else "account.suspended", u, "Depuis le tableau de bord")
    if data.subject_id is not None and data.subject_id != u.subject_id:
        if u.role != "teacher":
            raise HTTPException(status_code=422, detail="Seuls les enseignants ont une matière.")
        if db.get(Subject, data.subject_id) is None:
            raise HTTPException(status_code=422, detail="Matière inconnue.")
        # dans chaque classe, la matière doit rester libre (un enseignant par matière)
        for ct in db.scalars(select(ClassTeacher).where(ClassTeacher.teacher_id == u.id)).all():
            if db.scalar(select(ClassTeacher.id).where(ClassTeacher.class_id == ct.class_id, ClassTeacher.subject_id == data.subject_id)):
                raise HTTPException(status_code=409, detail="Une des classes de cet enseignant a déjà un enseignant pour cette matière.")
            ct.subject_id = data.subject_id
        u.subject_id = data.subject_id
    db.commit()
    return {"id": u.id, "role": u.role, "is_active": u.is_active, "subject_id": u.subject_id}


@router.get("/stats")
def stats(_: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    cfg = get_ai_config(db)
    by_role = dict(db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all())
    start = datetime.combine(today(), time.min)
    ai_today = db.scalar(select(func.count(AIMessage.id)).where(AIMessage.role == "user", AIMessage.created_at >= start))
    return {
        "users_by_role": by_role,
        "courses": db.scalar(select(func.count(Course.id))),
        "courses_to_validate": db.scalar(select(func.count(Course.id)).where(Course.validated.is_(False))),
        "ai_messages_today": ai_today,
        "ai_provider": cfg.chat_provider,
        "ai_model": cfg.chat_model,
        "ai_daily_limit_per_student": cfg.daily_limit,
        "documents": db.scalar(select(func.count(Document.id))),
    }


@router.post("/reminders")
def reminders(_: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    return run_reminders(db)
