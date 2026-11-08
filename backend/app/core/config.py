from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET = "dev-only-change-me-please-use-a-long-random-value"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+psycopg://edu_user:edu_dev_password@localhost:5433/edu_ci"

    secret_key: str = DEFAULT_SECRET
    access_token_minutes: int = 60 * 8
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:3000"

    # Tuteur IA. Valeurs initiales seulement : l'administrateur change le fournisseur, le modèle
    # et les clés à tout moment depuis l'interface (stockés chiffrés en base, prioritaires sur .env).
    ai_provider: str = "local"
    ai_model: str = ""
    ai_daily_limit: int = 30
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    mistral_api_key: str | None = None
    gemini_api_key: str | None = None
    deepseek_api_key: str | None = None
    groq_api_key: str | None = None
    custom_api_key: str | None = None
    custom_base_url: str | None = None

    # Documents pédagogiques déposés par l'administrateur
    storage_dir: str = str(Path(__file__).resolve().parents[2] / "storage")
    max_upload_mb: int = 25

    # Mot de passe des comptes de démonstration créés par `python -m app.cli seed`.
    # À définir sur un hébergement public : sinon le mot de passe documenté (Demo12345!) serait utilisé.
    seed_password: str | None = None

    # Service de compilation LaTeX (services/latex-compiler). Sans URL, la compilation PDF est désactivée
    # mais l'éditeur, l'aperçu instantané et la publication fonctionnent.
    compiler_url: str | None = None
    compiler_token: str | None = None

    # Stockage des fichiers (images, documents) : « db » (PostgreSQL) ou « s3 » (Cloudflare R2, Supabase Storage…)
    storage_backend: str = "db"
    s3_endpoint: str | None = None
    s3_bucket: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str | None = None

    # E-mails (vérification, mot de passe oublié, alertes, assistance).
    # email_backend : « console » (défaut : les e-mails s'affichent dans le journal), « smtp » ou « brevo » (API web,
    # utile si l'hébergeur bloque les ports SMTP). Le mot de passe SMTP et la clé Brevo ne vont que dans l'environnement.
    email_backend: str = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    brevo_api_key: str | None = None
    # État des sauvegardes dans l'administration : dépôt « propriétaire/nom » et jeton GitHub en lecture seule (Actions: read).
    backup_repo: str | None = None
    backup_status_token: str | None = None
    support_email: str | None = None  # boîte qui reçoit les demandes d'assistance (défaut : smtp_from)
    # Adresse publique du site : sert à construire les liens envoyés par e-mail.
    app_url: str = "http://localhost:3000"
    # Double authentification obligatoire pour les administrateurs (désactivable en développement).
    require_admin_mfa: bool = True
    email_verify_hours: int = 48
    password_reset_minutes: int = 60

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        # Les hébergeurs (Neon, Render…) donnent « postgres:// » ou « postgresql:// » : on force le pilote psycopg 3.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.environment == "production" and s.secret_key == DEFAULT_SECRET:
        raise RuntimeError("SECRET_KEY doit être défini en production.")
    return s


settings = get_settings()
