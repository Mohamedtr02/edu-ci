from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(80))


class Course(Base):
    """Chapitre : regroupe les leçons d'une matière pour un niveau (et des séries au lycée)."""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    level: Mapped[str] = mapped_column(String(10), index=True)
    # Séries concernées au lycée (None = toutes les séries du niveau)
    series: Mapped[list | None] = mapped_column(JSON, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    # Contenu de démonstration à faire valider par un enseignant avant usage réel.
    validated: Mapped[bool] = mapped_column(Boolean, default=False)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    # Texte brut : leçons d'avant LaTeX, et texte de recherche de la version courante.
    content: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # --- Leçons LaTeX (classe educi) ---
    # owner_id None = bibliothèque Edu-CI ; sinon copie ou création personnelle d'un enseignant.
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    origin_lesson_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="validated")  # draft | validated | archived
    draft_latex: Mapped[str | None] = mapped_column(Text, nullable=True)  # brouillon en cours (enregistré automatiquement)
    current_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("lesson_versions.id", ondelete="SET NULL", use_alter=True), nullable=True
    )
    alt_titles: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LessonVersion(Base):
    """Version figée d'une leçon LaTeX : ce qui est validé ou publié ne change plus."""

    __tablename__ = "lesson_versions"
    __table_args__ = (UniqueConstraint("lesson_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    source_latex: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str] = mapped_column(String(64), index=True)
    blocks: Mapped[list] = mapped_column(JSON)  # blocs lus par la plateforme (voir services/latex_lesson.py)
    meta: Mapped[dict] = mapped_column(JSON)
    assets: Mapped[dict] = mapped_column(JSON, default=dict)  # chemin LaTeX -> id du fichier, figé
    search_text: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LessonAsset(Base):
    """Fichier d'une leçon (image utilisée par \\includegraphics). Jamais modifié : un remplacement crée une ligne."""

    __tablename__ = "lesson_assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(200))  # tel qu'écrit dans le LaTeX, ex. images/triangle.png
    mime: Mapped[str] = mapped_column(String(80))
    size: Mapped[int] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")  # texte alternatif, aussi lu par le tuteur
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)  # stockage « db »
    storage_key: Mapped[str | None] = mapped_column(String(300), nullable=True)  # stockage « s3 »
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = remplacé ou retiré (gardé pour les anciennes versions)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LatexBuild(Base):
    """Compilation PDF d'un source LaTeX (dédupliquée par empreinte du source et des fichiers)."""

    __tablename__ = "latex_builds"
    __table_args__ = (UniqueConstraint("lesson_id", "source_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Leçon compilée, ou évaluation imprimée (sujet ou corrigé) : l'un des deux.
    lesson_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), nullable=True, index=True)
    exam_id: Mapped[int | None] = mapped_column(ForeignKey("mock_exams.id", ondelete="CASCADE"), nullable=True, index=True)
    source_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | ready | error
    errors: Mapped[list] = mapped_column(JSON, default=list)  # [{line, message}]
    log: Mapped[str] = mapped_column(Text, default="")
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    figures: Mapped[list] = mapped_column(JSON, default=list)  # SVG des figures TikZ, dans l'ordre (None si échec)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SelfAssessment(Base):
    """Auto-évaluation d'une démonstration (sous-question type=demonstration) : l'élève rédige sur son cahier, révèle la
    réponse attendue et les critères, puis coche ceux qu'il a atteints. Suivi pédagogique, pas une note."""

    __tablename__ = "self_assessments"
    __table_args__ = (UniqueConstraint("student_id", "lesson_id", "uid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(64))  # identifiant de la sous-question (ex1.b)
    total: Mapped[int] = mapped_column(Integer, default=0)  # nombre de critères
    checked: Mapped[list | None] = mapped_column(JSON, nullable=True)  # critères cochés (indices)
    revealed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FigureRender(Base):
    """Figure TikZ compilée seule pour l'aperçu de l'éditeur, identifiée par l'empreinte de son code (et du préambule) :
    une figure inchangée n'est jamais recompilée."""

    __tablename__ = "figure_renders"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | ready | error
    svg: Mapped[str | None] = mapped_column(Text, nullable=True, deferred=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Publication(Base):
    """Leçon publiée par un enseignant à une classe, dans une version précise."""

    __tablename__ = "publications"

    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teacher_classes.id", ondelete="CASCADE"), index=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("lesson_versions.id", ondelete="CASCADE"))
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    published_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    # qcm | qcm_multi | vrai_faux | numerique | courte (voir services/grading.py)
    kind: Mapped[str] = mapped_column(String(12), default="qcm")
    question: Mapped[str] = mapped_column(Text)
    choices: Mapped[list] = mapped_column(JSON)
    correct_index: Mapped[int | None] = mapped_column(Integer, nullable=True)  # qcm et vrai_faux
    answer: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # autres types : bonnes réponses, tolérance, barème
    explanation: Mapped[str] = mapped_column(Text, default="")
    # Indices validés, servis aux élèves sans appel à l'IA (1 = orientation, 2 = méthode, 3 = déblocage).
    hints: Mapped[list] = mapped_column(JSON, default=list)
    # none | latex (écrits dans la leçon) | draft (proposés par l'IA, à relire) | validated | to_review (énoncé modifié depuis)
    hints_status: Mapped[str] = mapped_column(String(10), default="none")
    hint_drafts: Mapped[list | None] = mapped_column(JSON, nullable=True)
    hints_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    difficulty: Mapped[int] = mapped_column(Integer, default=1)  # 1 à 3
    # Question issue d'une leçon LaTeX : son identifiant stable (ex1.a dans un exercice, q1, q2… pour une question libre).
    # Retirée d'une version = archivée, jamais supprimée (les réponses des élèves y restent rattachées).
    latex_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    group_uid: Mapped[str | None] = mapped_column(String(64), nullable=True)  # exercice (environnement « exercice », option id) qui la contient
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), index=True)
    chosen_index: Mapped[int | None] = mapped_column(Integer, nullable=True)  # qcm, vrai_faux
    response: Mapped[dict | list | str | float | None] = mapped_column(JSON, nullable=True)  # réponse brute, tous types
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0 à 1 (notation partielle possible)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HintUse(Base):
    """Indice consulté par un élève (suivi de l'aide reçue et de son effet sur la réussite)."""

    __tablename__ = "hint_uses"
    __table_args__ = (UniqueConstraint("student_id", "exercise_id", "level"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), index=True)
    level: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
