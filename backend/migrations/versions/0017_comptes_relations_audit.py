"""comptes enfants, suspension et suppression différée, demandes de retrait d'un parent, journal d'audit

Ajouts uniquement (aucune donnée supprimée) ; l'adresse e-mail devient facultative pour les comptes enfants
créés par un parent, qui se connectent avec un identifiant.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.alter_column("email", existing_type=sa.String(255), nullable=True)
        batch.add_column(sa.Column("username", sa.String(40), nullable=True))
        batch.add_column(sa.Column("managed_by_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status_reason", sa.String(500), nullable=True))
        batch.add_column(sa.Column("deletion_scheduled_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key("fk_users_managed_by_id", "users", ["managed_by_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "link_removal_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("link_id", sa.Integer(), sa.ForeignKey("parent_student_links.id", ondelete="SET NULL"), nullable=True),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("confidential", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_link_removal_requests_link_id", "link_removal_requests", ["link_id"])
    op.create_index("ix_link_removal_requests_requested_by", "link_removal_requests", ["requested_by"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_label", sa.String(300), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_target_user_id", "audit_logs", ["target_user_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    for name in ("created_at", "target_user_id", "action", "actor_id"):
        op.drop_index(f"ix_audit_logs_{name}", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index("ix_link_removal_requests_requested_by", table_name="link_removal_requests")
    op.drop_index("ix_link_removal_requests_link_id", table_name="link_removal_requests")
    op.drop_table("link_removal_requests")
    op.drop_index("ix_users_username", table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_managed_by_id", type_="foreignkey")
        for col in ("deleted_at", "deletion_scheduled_at", "status_reason", "managed_by_id", "username"):
            batch.drop_column(col)
        # Échoue s'il existe des comptes sans adresse (comptes enfants) : à traiter avant tout retour en arrière.
        batch.alter_column("email", existing_type=sa.String(255), nullable=False)
