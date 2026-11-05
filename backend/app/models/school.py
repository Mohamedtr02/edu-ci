from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base


class School(Base):
    """Établissement. Créé sur demande, actif après vérification par l'administration Edu-CI.
    Supprimé = mis à la corbeille (deleted_at) : récupérable 30 jours ; ses classes et les comptes ne sont jamais effacés."""

    __tablename__ = "schools"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(80))
    region: Mapped[str] = mapped_column(String(80), default="")
    contact_phone: Mapped[str] = mapped_column(String(40), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | active | refused | suspended
    # Code à donner aux enseignants de l'établissement (attribué à l'activation).
    teacher_code: Mapped[str | None] = mapped_column(String(12), unique=True, index=True, nullable=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SchoolMember(Base):
    """Enseignant ou administrateur d'un établissement. L'enseignant demande, un administrateur de l'établissement valide."""

    __tablename__ = "school_members"
    __table_args__ = (UniqueConstraint("school_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10), default="teacher")  # teacher | admin
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | active
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SchoolClass(Base):
    __tablename__ = "teacher_classes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    level: Mapped[str] = mapped_column(String(10))
    serie: Mapped[str | None] = mapped_column(String(4), nullable=True)
    # Créateur de la classe (professeur principal) : il gère les élèves et les collègues.
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    join_code: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    # Code distinct, à donner aux collègues enseignants des autres matières.
    teacher_code: Mapped[str | None] = mapped_column(String(12), unique=True, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Établissement de rattachement (facultatif) : « pending » tant que son administrateur n'a pas accepté.
    school_id: Mapped[int | None] = mapped_column(ForeignKey("schools.id", ondelete="SET NULL"), nullable=True, index=True)
    school_status: Mapped[str | None] = mapped_column(String(10), nullable=True)  # pending | approved
    # Corbeille : classe invisible partout, restaurable 30 jours, puis effacée.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ClassMembership(Base):
    __tablename__ = "class_memberships"
    __table_args__ = (UniqueConstraint("class_id", "student_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teacher_classes.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ClassTeacher(Base):
    """Un enseignant par matière dans une classe."""

    __tablename__ = "class_teachers"
    __table_args__ = (UniqueConstraint("class_id", "subject_id"), UniqueConstraint("class_id", "teacher_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teacher_classes.id", ondelete="CASCADE"), index=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ParentInvite(Base):
    """Code parent remis par l'établissement à la famille d'un élève : usage unique, 30 jours. Seule l'empreinte est gardée."""

    __tablename__ = "parent_invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
