"""Autorisations parentales : plage horaire, durée quotidienne, résultats visibles par l'établissement.

Avec plusieurs parents associés, la règle la plus stricte s'applique (toutes les plages doivent être respectées,
la plus petite durée compte, un seul refus suffit à masquer les résultats). Seuls les liens acceptés comptent.
"""
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import ParentalControl, ParentStudentLink, StudentUsage, User

ACTIVE_GAP = timedelta(minutes=5)  # au-delà, l'élève était inactif : le temps écoulé ne compte pas
WRITE_EVERY = timedelta(seconds=30)  # une écriture au plus toutes les 30 secondes par élève


def controls(db: Session, student_id: int) -> list[ParentalControl]:
    return list(db.scalars(
        select(ParentalControl).join(ParentStudentLink, (ParentStudentLink.parent_id == ParentalControl.parent_id)
                                     & (ParentStudentLink.student_id == ParentalControl.student_id))
        .where(ParentalControl.student_id == student_id, ParentStudentLink.status == "accepted")
    ))


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_window(start: str, end: str, now: datetime) -> bool:
    """Plage [start, end[ ; si start > end, elle passe minuit (ex. 20:00 → 07:00)."""
    t, a, b = now.hour * 60 + now.minute, _minutes(start), _minutes(end)
    return a <= t < b if a <= b else (t >= a or t < b)


def effective(rules: list[ParentalControl]) -> dict:
    windows = [(r.start_time, r.end_time) for r in rules if r.start_time and r.end_time]
    limits = [r.daily_minutes for r in rules if r.daily_minutes]
    return {"windows": windows, "daily_minutes": min(limits) if limits else None,
            "share_results_with_school": all(r.share_results_with_school for r in rules)}


def usage_today(db: Session, student_id: int, now: datetime | None = None) -> StudentUsage | None:
    now = now or utcnow()
    return db.scalar(select(StudentUsage).where(StudentUsage.student_id == student_id, StudentUsage.day == now.date()))


def status(db: Session, student: User, now: datetime | None = None) -> dict:
    now = now or utcnow()
    rule = effective(controls(db, student.id))
    usage = usage_today(db, student.id, now)
    used = (usage.seconds if usage else 0) // 60
    reason = None
    for start, end in rule["windows"]:
        if not in_window(start, end, now):
            reason = f"Tes parents ont fixé une plage horaire : Edu-CI est accessible de {start} à {end}."
            break
    if reason is None and rule["daily_minutes"] is not None and used >= rule["daily_minutes"]:
        reason = f"Tu as atteint la durée fixée par tes parents pour aujourd'hui ({rule['daily_minutes']} min). À demain !"
    return {"allowed": reason is None, "reason": reason, "minutes_used": used, **rule}


def enforce(db: Session, student: User) -> None:
    """Appelé à chaque requête d'un élève : compte le temps actif, puis bloque hors des règles (code 423)."""
    rules = controls(db, student.id)
    if not rules:
        return
    now = utcnow()
    usage = usage_today(db, student.id, now)
    if usage is None:
        db.add(StudentUsage(student_id=student.id, day=now.date(), seconds=0, last_seen=now))
        db.commit()
    elif now - usage.last_seen >= WRITE_EVERY:
        gap = now - usage.last_seen
        if gap < ACTIVE_GAP:
            usage.seconds += int(gap.total_seconds())
        usage.last_seen = now
        db.commit()
    s = status(db, student, now)
    if not s["allowed"]:
        raise HTTPException(status_code=423, detail=s["reason"])


def hidden_from_school(db: Session, student_ids: list[int]) -> set[int]:
    """Élèves dont un parent associé a refusé que l'établissement voie les résultats."""
    if not student_ids:
        return set()
    return set(db.scalars(
        select(ParentalControl.student_id).join(ParentStudentLink, (ParentStudentLink.parent_id == ParentalControl.parent_id)
                                                & (ParentStudentLink.student_id == ParentalControl.student_id))
        .where(ParentalControl.student_id.in_(student_ids), ParentStudentLink.status == "accepted",
               ParentalControl.share_results_with_school.is_(False))
    ))
