"""Moteur de règles du planning : détection de conflits et planning automatique.

Principe : le moteur propose, mais vérifie toujours que les séances sont réalisables
(pas de chevauchement, plages occupées respectées, charge quotidienne raisonnable,
pauses entre séances). Les séances qu'il ne peut pas placer sont signalées avec une raison.
"""
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import BUSY_KINDS
from app.models import (
    Assignment,
    AssignmentPreparation,
    Attempt,
    Course,
    Exercise,
    PlanningConstraint,
    StudySession,
    Subject,
    User,
    WeeklyGoal,
)

BREAK_MINUTES = 10
MAX_DAILY_MINUTES = 180


@dataclass
class Interval:
    start: datetime
    end: datetime

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60


def _overlap(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and a_end > b_start


def find_conflicts(
    db: Session, student_id: int, start: datetime, end: datetime, exclude_session_id: int | None = None
) -> list[dict]:
    conflicts: list[dict] = []
    sessions = db.scalars(
        select(StudySession).where(
            StudySession.student_id == student_id,
            StudySession.status == "planned",
            StudySession.start_at < end,
            StudySession.end_at > start,
        )
    ).all()
    for s in sessions:
        if s.id != exclude_session_id:
            conflicts.append(
                {"type": "session", "label": s.title, "start": s.start_at.isoformat(), "end": s.end_at.isoformat()}
            )
    constraints = db.scalars(
        select(PlanningConstraint).where(
            PlanningConstraint.student_id == student_id,
            PlanningConstraint.weekday == start.weekday(),
            PlanningConstraint.kind.in_(BUSY_KINDS),
        )
    ).all()
    for c in constraints:
        c_start = datetime.combine(start.date(), c.start_time)
        c_end = datetime.combine(start.date(), c.end_time)
        if _overlap(start, end, c_start, c_end):
            conflicts.append(
                {"type": "constraint", "label": c.label or c.kind, "start": c_start.isoformat(), "end": c_end.isoformat()}
            )
    return conflicts


def _subtract(free: list[Interval], busy: Interval) -> list[Interval]:
    out: list[Interval] = []
    for iv in free:
        if not _overlap(iv.start, iv.end, busy.start, busy.end):
            out.append(iv)
            continue
        if iv.start < busy.start:
            out.append(Interval(iv.start, busy.start))
        if iv.end > busy.end:
            out.append(Interval(busy.end, iv.end))
    return out


def _round_up(dt: datetime, step: int = 15) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    extra = (-dt.minute) % step
    return dt + timedelta(minutes=extra)


def _weak_subjects(db: Session, student: User) -> list[Subject]:
    """Matières classées de la plus faible à la plus solide (taux de réussite sur la dernière tentative)."""
    subjects = {s.id: s for s in db.scalars(select(Subject))}
    q = select(Course.subject_id).where(Course.published.is_(True))
    if student.level:
        q = q.where(Course.level == student.level)
    available = set(db.scalars(q))
    last_ids = (
        select(Attempt.exercise_id, Attempt.id)
        .where(Attempt.student_id == student.id)
        .order_by(Attempt.exercise_id, Attempt.id.desc())
    )
    seen: set[int] = set()
    stats: dict[int, list[int]] = {}
    for exercise_id, attempt_id in db.execute(last_ids):
        if exercise_id in seen:
            continue
        seen.add(exercise_id)
        attempt = db.get(Attempt, attempt_id)
        exercise = db.get(Exercise, exercise_id)
        course = db.get(Course, exercise.course_id)
        s = stats.setdefault(course.subject_id, [0, 0])
        s[0] += 1 if attempt.is_correct else 0
        s[1] += 1

    def rate(subject_id: int) -> float:
        if subject_id not in stats:
            return 0.5  # pas encore de données : priorité moyenne
        ok, total = stats[subject_id]
        return ok / total

    ordered = sorted(available, key=lambda sid: (rate(sid), sid))
    return [subjects[sid] for sid in ordered if sid in subjects]


def propose_plan(
    db: Session,
    student: User,
    *,
    start: datetime,
    horizon_days: int = 7,
    session_minutes: int = 45,
    max_daily_minutes: int = MAX_DAILY_MINUTES,
    weekly_goal: int | None = None,
) -> dict:
    first_day = start.date()
    days: list[date] = [first_day + timedelta(days=i) for i in range(horizon_days)]
    last_day = days[-1]

    availability = db.scalars(
        select(PlanningConstraint).where(
            PlanningConstraint.student_id == student.id, PlanningConstraint.kind == "available"
        )
    ).all()
    if not availability:
        return {"error": "no_availability", "sessions": [], "unplaced": []}
    busy_constraints = db.scalars(
        select(PlanningConstraint).where(
            PlanningConstraint.student_id == student.id, PlanningConstraint.kind.in_(BUSY_KINDS)
        )
    ).all()
    existing = db.scalars(
        select(StudySession).where(
            StudySession.student_id == student.id,
            StudySession.status == "planned",
            StudySession.end_at > datetime.combine(first_day, time.min),
            StudySession.start_at < datetime.combine(last_day + timedelta(days=1), time.min),
        )
    ).all()

    free: dict[date, list[Interval]] = {}
    minutes_used: dict[date, float] = {d: 0 for d in days}
    for d in days:
        windows = [
            Interval(datetime.combine(d, a.start_time), datetime.combine(d, a.end_time))
            for a in availability
            if a.weekday == d.weekday()
        ]
        if d == first_day:
            cutoff = _round_up(start)
            windows = [Interval(max(w.start, cutoff), w.end) for w in windows if w.end > cutoff]
        for c in busy_constraints:
            if c.weekday == d.weekday():
                busy = Interval(datetime.combine(d, c.start_time), datetime.combine(d, c.end_time))
                windows = _subtract(windows, busy)
        for s in existing:
            if s.start_at.date() == d:
                windows = _subtract(
                    windows,
                    Interval(s.start_at - timedelta(minutes=BREAK_MINUTES), s.end_at + timedelta(minutes=BREAK_MINUTES)),
                )
                minutes_used[d] += (s.end_at - s.start_at).total_seconds() / 60
        free[d] = sorted([w for w in windows if w.minutes > 0], key=lambda w: w.start)

    def place(d: date, minutes: int, not_after: datetime | None = None) -> tuple[datetime, datetime] | None:
        if minutes_used[d] + minutes > max_daily_minutes:
            return None
        for i, iv in enumerate(free[d]):
            if iv.minutes >= minutes:
                s = iv.start
                e = s + timedelta(minutes=minutes)
                if not_after is not None and e > not_after:  # la séance doit finir avant la remise du devoir
                    continue
                rest = Interval(e + timedelta(minutes=BREAK_MINUTES), iv.end)
                free[d][i : i + 1] = [rest] if rest.minutes > 0 else []
                minutes_used[d] += minutes
                return s, e
        return None

    proposals: list[dict] = []
    unplaced: list[dict] = []

    # 1) Étapes de préparation des devoirs (obligatoires d'abord, puis par date)
    already_linked = set(
        db.scalars(select(StudySession.prep_id).where(StudySession.student_id == student.id, StudySession.prep_id.is_not(None)))
    )
    preps = db.scalars(
        select(AssignmentPreparation)
        .where(AssignmentPreparation.student_id == student.id, AssignmentPreparation.status == "pending")
        .order_by(AssignmentPreparation.mandatory.desc(), AssignmentPreparation.scheduled_date)
    ).all()
    for p in preps:
        if p.id in already_linked or p.scheduled_date > last_day:
            continue
        assignment = db.get(Assignment, p.assignment_id)
        deadline = min(assignment.due_at.date(), last_day)
        if p.scheduled_date >= first_day:
            candidates = [p.scheduled_date - timedelta(days=i) for i in range((p.scheduled_date - first_day).days + 1)]
        else:  # en retard : le plus tôt possible, avant l'échéance
            candidates = [d for d in days if d <= deadline]
        slot = None
        chosen = None
        for d in candidates:
            slot = place(d, p.minutes, not_after=assignment.due_at)
            if slot:
                chosen = d
                break
        if slot:
            proposals.append(
                {
                    "title": p.title,
                    "subject_id": assignment.subject_id,
                    "prep_id": p.id,
                    "start_at": slot[0].isoformat(),
                    "end_at": slot[1].isoformat(),
                    "mandatory": p.mandatory,
                    "source": "assignment",
                    "reason": f"Préparation du devoir « {assignment.title} » (échéance le {assignment.due_at.date().isoformat()}).",
                }
            )
        else:
            unplaced.append(
                {
                    "title": p.title,
                    "reason": "Aucun créneau libre avant la date prévue (et avant l'heure de remise) : ajoute des disponibilités ou déplace une séance.",
                }
            )

    # 2) Révisions complémentaires vers l'objectif hebdomadaire
    goal = weekly_goal
    if goal is None:
        wg = db.scalar(select(WeeklyGoal).where(WeeklyGoal.student_id == student.id))
        goal = wg.sessions_per_week if wg else None
    if goal:
        target = goal * math.ceil(horizon_days / 7)
        have = len(existing) + len(proposals)
        weak = _weak_subjects(db, student)
        i = 0
        while have < target and weak:
            subject = weak[i % len(weak)]
            i += 1
            if i > target * 3:
                break
            # jour le moins chargé qui a encore une plage assez longue
            order = sorted(days, key=lambda d: (minutes_used[d], d))
            slot = None
            for d in order:
                slot = place(d, session_minutes)
                if slot:
                    break
            if not slot:
                unplaced.append({"title": f"Révision de {subject.name}", "reason": "Plus de créneau libre sur la période."})
                break
            have += 1
            proposals.append(
                {
                    "title": f"Révision de {subject.name}",
                    "subject_id": subject.id,
                    "prep_id": None,
                    "start_at": slot[0].isoformat(),
                    "end_at": slot[1].isoformat(),
                    "mandatory": False,
                    "source": "auto",
                    "reason": f"{subject.name} est la matière où tes résultats sont les plus fragiles (ou pas encore évalués).",
                }
            )

    proposals.sort(key=lambda x: x["start_at"])
    return {"error": None, "sessions": proposals, "unplaced": unplaced}
