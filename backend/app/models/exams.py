from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base


class OfficialExamDate(Base):
    __tablename__ = "official_exam_dates"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam: Mapped[str] = mapped_column(String(20), index=True)  # BEPC, BAC, CEPE
    label: Mapped[str] = mapped_column(String(160))  # ex. « BEPC — épreuves écrites »
    session_year: Mapped[int] = mapped_column(Integer)
    date_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # confirmed = confirmée par une source officielle ; unconfirmed = à confirmer
    status: Mapped[str] = mapped_column(String(12), default="unconfirmed")
    source_name: Mapped[str] = mapped_column(String(160), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MockExam(Base):
    """Évaluation : examen blanc, interrogation, devoir, évaluation de chapitre ou entraînement."""

    __tablename__ = "mock_exams"

    id: Mapped[int] = mapped_column(primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    class_id: Mapped[int | None] = mapped_column(ForeignKey("teacher_classes.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(160))
    level: Mapped[str] = mapped_column(String(10))
    duration_minutes: Mapped[int] = mapped_column(Integer)
    # interrogation | devoir | examen_blanc | evaluation | entrainement (voir services/evaluations.py)
    kind: Mapped[str] = mapped_column(String(20), default="examen_blanc")
    opens_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)  # 0 = illimité
    results_visibility: Mapped[str] = mapped_column(String(12), default="immediate")  # immediate | after_close | manual
    corrections_visibility: Mapped[str] = mapped_column(String(12), default="immediate")  # immediate | after_close | never
    results_released: Mapped[bool] = mapped_column(Boolean, default=False)  # « manual » : notes publiées par l'enseignant
    hints_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    course_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)  # chapitres évalués
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MockExamQuestion(Base):
    __tablename__ = "mock_exam_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("mock_exams.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    points: Mapped[float] = mapped_column(Float, default=1.0)
    # Question figée à la création (énoncé, choix, réponse, correction) : modifier ensuite l'exercice
    # ne change ni l'évaluation ni les notes déjà obtenues.
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class MockExamAttempt(Base):
    __tablename__ = "mock_exam_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("mock_exams.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # notation partielle possible
    max_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    overtime: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    answers: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {exercise_id: index choisi}
