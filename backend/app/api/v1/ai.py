import hashlib
from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.time import today
from app.db.session import get_db
from app.models import AIConversation, AIMessage, AIResponseCache, Attempt, Course, Exercise, Lesson, Subject, User
from app.services import ai_costs
from app.services.access import exercise_in_open_exam
from app.services.ai_config import PROVIDERS, get_ai_config
from app.services.ai_tutor import ALIASES, MODES, TutorRequest, get_tutor, normalize_mode, safe_reply, usage_of
from app.services.lessons import visible_version
from app.services.retrieval import normalize
from app.services.tutor_retrieval import retrieve

router = APIRouter(prefix="/ai", tags=["tuteur IA"])
MODE_PATTERN = "^(" + "|".join([*MODES, *ALIASES]) + ")$"


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    lesson_id: int | None = None
    exercise_id: int | None = None
    subject_id: int | None = None
    mode: str = Field(default="exercice", pattern=MODE_PATTERN)


def _today_start() -> datetime:
    return datetime.combine(today(), time.min)


def _used_today(db: Session, user_id: int | None = None) -> int:
    """Messages envoyés au tuteur aujourd'hui (par un élève, ou par tous si user_id est vide)."""
    q = (
        select(func.count(AIMessage.id))
        .join(AIConversation, AIConversation.id == AIMessage.conversation_id)
        .where(AIMessage.role == "user", AIMessage.created_at >= _today_start())
    )
    if user_id is not None:
        q = q.where(AIConversation.user_id == user_id)
    return db.scalar(q)


@router.get("/status")
def status(student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    cfg = get_ai_config(db)
    tutor = get_tutor(cfg, budget_exceeded=ai_costs.budget_exceeded(db, cfg))
    used = _used_today(db, student.id)
    return {
        "provider": tutor.name,
        "provider_label": PROVIDERS[tutor.name].label,
        "generative": tutor.name != "local",
        "daily_limit": cfg.daily_limit,
        "used_today": used,
        "remaining": max(0, cfg.daily_limit - used),
        "modes": list(MODES),
    }


def _cache_key(mode: str, message: str, subject_id: int | None, refs: list[str], exercise: Exercise | None, attempted: bool, tutor,
               illustration_keys: list[str] = ()) -> str:
    parts = [mode, " ".join(normalize(message)), str(subject_id or ""), ",".join(refs), ",".join(illustration_keys),
             f"e{exercise.id}:{int(attempted)}" if exercise else "", tutor.name, tutor.model]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


@router.post("/chat")
def chat(data: ChatIn, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    cfg = get_ai_config(db)
    used = _used_today(db, student.id)
    if used >= cfg.daily_limit:
        raise HTTPException(status_code=429, detail=f"Tu as atteint la limite de {cfg.daily_limit} messages aujourd'hui. Reviens demain !")
    if cfg.global_daily_limit and _used_today(db) >= cfg.global_daily_limit:
        raise HTTPException(status_code=429, detail="Le tuteur a atteint sa limite du jour pour toute la plateforme. Reviens demain !")
    mode = normalize_mode(data.mode)

    # Contexte demandé : droits vérifiés avant toute écriture (introuvable ou non accessible = 404)
    exercise = lesson = None
    if data.exercise_id is not None:
        exercise = db.get(Exercise, data.exercise_id)
        if exercise is None or exercise.archived:
            raise HTTPException(status_code=404, detail="Exercice introuvable.")
        visible_version(db, student, db.get(Lesson, exercise.lesson_id))
    if data.lesson_id is not None:
        lesson = db.get(Lesson, data.lesson_id)
        if lesson is None:
            raise HTTPException(status_code=404, detail="Leçon introuvable.")
        visible_version(db, student, lesson)
    if data.subject_id is not None and db.get(Subject, data.subject_id) is None:
        raise HTTPException(status_code=404, detail="Matière introuvable.")

    if data.conversation_id:
        conv = db.get(AIConversation, data.conversation_id)
        if conv is None or conv.user_id != student.id:
            raise HTTPException(status_code=404, detail="Conversation introuvable.")
        if exercise is None and conv.exercise_id:
            exercise = db.get(Exercise, conv.exercise_id)
        if lesson is None and conv.lesson_id:
            lesson = db.get(Lesson, conv.lesson_id)
    else:
        conv = AIConversation(
            user_id=student.id, title=data.message[:60], lesson_id=data.lesson_id, exercise_id=data.exercise_id, subject_id=data.subject_id
        )
        db.add(conv)
        db.flush()
    if lesson is None and exercise is not None:
        lesson = db.get(Lesson, exercise.lesson_id)

    if exercise is not None and exercise_in_open_exam(db, student.id, exercise.id):
        raise HTTPException(status_code=409, detail="Le tuteur n'aide pas sur une question de ton examen blanc en cours.")

    subject_id = data.subject_id or conv.subject_id
    if subject_id is None and lesson is not None:
        subject_id = db.get(Course, lesson.course_id).subject_id

    history = [
        {"role": m.role, "content": m.content}
        for m in db.scalars(select(AIMessage).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.id))
    ]
    # Recherche en cascade (sans IA) : leçon ouverte, titre de leçon, blocs utiles, puis documents.
    query = " ".join(filter(None, [data.message, exercise.question if exercise else None]))
    found = retrieve(db, student, query, subject_id=subject_id, lesson_id=lesson.id if lesson else None, mode=mode)

    attempted = bool(
        exercise and db.scalar(select(Attempt.id).where(Attempt.student_id == student.id, Attempt.exercise_id == exercise.id).limit(1))
    )
    req = TutorRequest(
        history=history, message=data.message, lesson=lesson, exercise=exercise, exercise_attempted=attempted,
        level=student.level, passages=found.sources, mode=mode, illustrations=found.illustrations,
    )
    tutor = get_tutor(cfg, budget_exceeded=ai_costs.budget_exceeded(db, cfg))
    sources = [p.public() for p in found.sources] or None

    # Cache : première question d'une conversation, même contexte de cours -> réponse réutilisée, aucun appel.
    cache = None
    key = None
    if not history and tutor.name != "local":
        key = _cache_key(mode, data.message, subject_id, found.refs, exercise, attempted, tutor, [i["url"] for i in found.illustrations])
        cache = db.get(AIResponseCache, key)
    if cache is not None:
        text, provider_name, general = cache.reply, cache.provider, cache.general
        cache.hits += 1
        ai_costs.record(db, cfg, user_id=student.id, purpose="tuteur", provider=cache.provider, model=cache.model, cached=True)
    else:
        text, provider_name = safe_reply(tutor, req)
        general = req.general
        if provider_name != "local":
            tokens_in, tokens_out = usage_of(text)
            ai_costs.record(db, cfg, user_id=student.id, purpose="tuteur", provider=provider_name, model=tutor.model,
                            input_tokens=tokens_in, output_tokens=tokens_out)
            if key is not None:
                db.merge(AIResponseCache(key=key, reply=str(text), sources=sources, general=general, provider=provider_name, model=tutor.model, hits=0))
    db.add(AIMessage(conversation_id=conv.id, role="user", content=data.message))
    db.add(AIMessage(conversation_id=conv.id, role="assistant", content=str(text), sources=sources, provider=provider_name, general=general,
                     illustrations=found.illustrations or None))
    db.commit()
    return {
        "conversation_id": conv.id,
        "reply": str(text),
        "provider": provider_name,
        "sources": sources or [],
        "general": general,
        "illustrations": found.illustrations,
        "strategy": found.strategy,
        "cached": cache is not None,
        "remaining": max(0, cfg.daily_limit - used - 1),
    }


@router.get("/conversations")
def conversations(student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AIConversation).where(AIConversation.user_id == student.id).order_by(AIConversation.id.desc()).limit(30))
    return [{"id": c.id, "title": c.title, "subject_id": c.subject_id, "created_at": c.created_at.isoformat()} for c in rows]


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: int, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    conv = db.get(AIConversation, conversation_id)
    if conv is None or conv.user_id != student.id:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    msgs = db.scalars(select(AIMessage).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.id))
    return {
        "id": conv.id,
        "title": conv.title,
        "lesson_id": conv.lesson_id,
        "exercise_id": conv.exercise_id,
        "subject_id": conv.subject_id,
        "messages": [
            {"role": m.role, "content": m.content, "sources": m.sources or [], "general": m.general, "illustrations": m.illustrations or [], "created_at": m.created_at.isoformat()} for m in msgs
        ],
    }
