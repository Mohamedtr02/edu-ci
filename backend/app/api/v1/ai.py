from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.time import today
from app.db.session import get_db
from app.models import AIConversation, AIMessage, Attempt, Course, Exercise, Lesson, Subject, User
from app.services.access import exercise_in_open_exam
from app.services.ai_config import PROVIDERS, get_ai_config
from app.services.ai_tutor import MODES, TutorRequest, get_tutor, safe_reply
from app.services.retrieval import search

router = APIRouter(prefix="/ai", tags=["tuteur IA"])

MODE_KINDS = {"correction": ["corrige", "examen"], "exercices": ["examen", "exercices", "corrige"]}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    lesson_id: int | None = None
    exercise_id: int | None = None
    subject_id: int | None = None
    mode: str = Field(default="aide", pattern="^(" + "|".join(MODES) + ")$")


def _used_today(db: Session, user_id: int) -> int:
    start = datetime.combine(today(), time.min)
    return db.scalar(
        select(func.count(AIMessage.id))
        .join(AIConversation, AIConversation.id == AIMessage.conversation_id)
        .where(AIConversation.user_id == user_id, AIMessage.role == "user", AIMessage.created_at >= start)
    )


def _published(db: Session, course_id: int) -> Course | None:
    course = db.get(Course, course_id)
    return course if course and course.published else None


@router.get("/status")
def status(student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    cfg = get_ai_config(db)
    tutor = get_tutor(cfg)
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


@router.post("/chat")
def chat(data: ChatIn, student: User = Depends(require_roles("student")), db: Session = Depends(get_db)):
    cfg = get_ai_config(db)
    used = _used_today(db, student.id)
    if used >= cfg.daily_limit:
        raise HTTPException(status_code=429, detail=f"Tu as atteint la limite de {cfg.daily_limit} messages aujourd'hui. Reviens demain !")

    # Contexte demandé : vérifié avant toute écriture (identifiants inexistants ou cours non publié = 404)
    exercise = lesson = None
    if data.exercise_id is not None:
        exercise = db.get(Exercise, data.exercise_id)
        if exercise is None or _published(db, exercise.course_id) is None:
            raise HTTPException(status_code=404, detail="Exercice introuvable.")
    if data.lesson_id is not None:
        lesson = db.get(Lesson, data.lesson_id)
        if lesson is None or _published(db, lesson.course_id) is None:
            raise HTTPException(status_code=404, detail="Leçon introuvable.")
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
    # RAG : passages des documents pédagogiques les plus proches de la question
    query = " ".join(filter(None, [data.message, exercise.question if exercise else None, lesson.title if lesson else None]))
    passages = search(db, query, subject_id=subject_id, level=student.level, kinds=MODE_KINDS.get(data.mode), k=6)
    if not passages and data.mode in MODE_KINDS:  # rien dans les corrigés : on élargit à tous les documents
        passages = search(db, query, subject_id=subject_id, level=student.level, k=6)

    attempted = bool(
        exercise and db.scalar(select(Attempt.id).where(Attempt.student_id == student.id, Attempt.exercise_id == exercise.id).limit(1))
    )
    req = TutorRequest(
        history=history, message=data.message, lesson=lesson, exercise=exercise, exercise_attempted=attempted,
        level=student.level, passages=passages, mode=data.mode,
    )
    text, provider_name = safe_reply(get_tutor(cfg), req)
    sources = [p.source() for p in passages] if passages else None
    db.add(AIMessage(conversation_id=conv.id, role="user", content=data.message))
    db.add(AIMessage(conversation_id=conv.id, role="assistant", content=text, sources=sources, provider=provider_name))
    db.commit()
    return {
        "conversation_id": conv.id,
        "reply": text,
        "provider": provider_name,
        "sources": sources or [],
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
            {"role": m.role, "content": m.content, "sources": m.sources or [], "created_at": m.created_at.isoformat()} for m in msgs
        ],
    }
