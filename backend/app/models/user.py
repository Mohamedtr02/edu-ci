from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Vide pour un compte enfant créé par un parent (connexion par identifiant) ou un compte supprimé.
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    username: Mapped[str | None] = mapped_column(String(40), unique=True, index=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(120))
    # Un seul rôle par compte : student, parent, teacher, school_admin (administrateur d'établissement), admin (Edu-CI).
    role: Mapped[str] = mapped_column(String(20), index=True)
    level: Mapped[str | None] = mapped_column(String(10), nullable=True)
    serie: Mapped[str | None] = mapped_column(String(4), nullable=True)  # lycée : A, C, A1, A2, D
    # Enseignant : une seule discipline enseignée (un enseignant par matière dans une classe).
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Incrémenté à chaque changement de mot de passe : les jetons de session émis avant deviennent invalides.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Parent qui a créé le compte enfant : il peut en changer le mot de passe tant que l'enfant n'a pas d'adresse e-mail.
    managed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Établissement qui a créé le compte élève : son administrateur en change le mot de passe tant que l'élève n'a pas d'adresse.
    # use_alter : users et schools se référencent mutuellement (cycle résolu à la création des tables).
    managed_by_school_id: Mapped[int | None] = mapped_column(
        ForeignKey("schools.id", ondelete="SET NULL", use_alter=True, name="fk_users_managed_by_school_id"), nullable=True)
    # Motif de la dernière suspension (affiché à l'administrateur).
    status_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Suppression différée : le compte est bloqué, puis effacé à cette date (récupérable jusque-là).
    deletion_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Double authentification (TOTP) : secret chiffré, date d'activation, dernier pas utilisé (anti-rejeu),
    # empreintes SHA-256 des codes de secours restants.
    totp_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    totp_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    totp_recovery: Mapped[list | None] = mapped_column(JSON, nullable=True)

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None

    @property
    def mfa_enabled(self) -> bool:
        return self.totp_enabled_at is not None


class AccountToken(Base):
    """Lien envoyé par e-mail (vérification, mot de passe oublié, changement d'adresse).
    Seule l'empreinte SHA-256 est enregistrée ; le lien est à usage unique et expire."""

    __tablename__ = "account_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # verify_email | reset_password | change_email
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    new_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ParentStudentLink(Base):
    """Le parent demande l'association ; l'élève doit l'accepter."""

    __tablename__ = "parent_student_links"
    __table_args__ = (UniqueConstraint("parent_id", "student_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | accepted
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LinkRemovalRequest(Base):
    """L'élève ne retire pas un parent lui-même : il le demande, l'assistance vérifie puis décide.
    « confidential » : situation de danger, le parent n'est pas contacté ni prévenu."""

    __tablename__ = "link_removal_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Vidé quand le lien est retiré : la demande et la décision restent dans l'historique.
    link_id: Mapped[int | None] = mapped_column(ForeignKey("parent_student_links.id", ondelete="SET NULL"), nullable=True, index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    confidential: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | refused
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditLog(Base):
    """Journal des opérations sensibles (suspension, suppression, retrait d'un parent…). Jamais modifié.
    target_label garde le nom et l'adresse au moment de l'action : la trace reste lisible après suppression du compte."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    target_label: Mapped[str] = mapped_column(String(300), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
