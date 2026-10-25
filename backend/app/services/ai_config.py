"""Configuration de l'IA modifiable à chaud par l'administrateur.

Les réglages (fournisseur, modèle, limite quotidienne) et les clés API sont stockés en base, les
clés chiffrées avec une clé dérivée de SECRET_KEY. Une valeur en base est prioritaire sur `.env` ;
`.env` ne sert que de valeur initiale. Changer de fournisseur prend effet au message suivant.
"""
import base64
import hashlib
import json
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AppSetting


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    label: str
    kind: str  # local | anthropic | openai (API compatible OpenAI)
    base_url: str = ""
    chat_model: str = ""
    embedding_model: str = ""
    embeddings: bool = False
    needs_key: bool = True
    env_key: str = ""


PROVIDERS: dict[str, ProviderInfo] = {
    p.id: p
    for p in (
        ProviderInfo("local", "Local (indices du cours, sans IA générative)", "local", needs_key=False),
        ProviderInfo("anthropic", "Anthropic (Claude)", "anthropic", chat_model="claude-opus-5-5", env_key="anthropic_api_key"),
        ProviderInfo("openai", "OpenAI", "openai", "https://api.openai.com/v1", embedding_model="text-embedding-3-small", embeddings=True, env_key="openai_api_key"),
        ProviderInfo("mistral", "Mistral AI", "openai", "https://api.mistral.ai/v1", "mistral-small-latest", "mistral-embed", True, env_key="mistral_api_key"),
        ProviderInfo("gemini", "Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-flash-latest", "gemini-embedding-001", True, env_key="gemini_api_key"),
        ProviderInfo("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", "deepseek-chat", env_key="deepseek_api_key"),
        ProviderInfo("groq", "Groq", "openai", "https://api.groq.com/openai/v1", env_key="groq_api_key"),
        # Toute API compatible OpenAI : OpenRouter, Ollama (http://localhost:11434/v1), LM Studio…
        ProviderInfo("custom", "Autre (API compatible OpenAI)", "openai", embeddings=True, needs_key=False, env_key="custom_api_key"),
    )
}

KEY_PREFIX = "ai.key."


def _fernet() -> Fernet:
    digest = hashlib.sha256(f"edu-ci-ai-keys:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str | None:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:  # SECRET_KEY changé : la clé doit être ressaisie
        return None


def _rows(db: Session) -> dict[str, str]:
    return {r.key: r.value for r in db.scalars(select(AppSetting).where(AppSetting.key.like("ai.%")))}


def set_value(db: Session, key: str, value: str | None, user_id: int | None) -> None:
    row = db.get(AppSetting, key)
    if value is None:
        if row:
            db.delete(row)
        return
    if row is None:
        db.add(AppSetting(key=key, value=value, updated_by=user_id))
    else:
        row.value, row.updated_by = value, user_id


@dataclass
class AIConfig:
    chat_provider: str
    chat_model: str
    embedding_provider: str  # "none" = recherche lexicale seule
    embedding_model: str
    daily_limit: int
    custom_base_url: str
    keys: dict[str, str]
    key_sources: dict[str, str]  # provider -> "interface" | ".env"
    global_daily_limit: int = 0  # messages du tuteur par jour, tous élèves confondus (0 = illimité)
    monthly_budget_usd: float = 0.0  # 0 = pas de budget
    prices: dict | None = None  # modèle -> [prix entrée, prix sortie] en dollars par million de jetons

    def key(self, provider: str) -> str | None:
        return self.keys.get(provider)

    def base_url(self, provider: str) -> str:
        if provider == "custom":
            return self.custom_base_url.rstrip("/")
        return PROVIDERS[provider].base_url

    def usable(self, provider: str) -> bool:
        info = PROVIDERS.get(provider)
        if info is None:
            return False
        if info.kind == "local":
            return True
        if provider == "custom" and not self.custom_base_url:
            return False
        return not info.needs_key or bool(self.key(provider))

    @property
    def embedding_id(self) -> str | None:
        """Identifiant stocké avec chaque vecteur : on ne compare jamais des vecteurs de modèles différents."""
        if self.embedding_provider == "none" or not self.embedding_model:
            return None
        return f"{self.embedding_provider}:{self.embedding_model}"

    @property
    def embeddings_active(self) -> bool:
        return self.embedding_id is not None and self.usable(self.embedding_provider)


def get_ai_config(db: Session) -> AIConfig:
    rows = _rows(db)
    keys: dict[str, str] = {}
    sources: dict[str, str] = {}
    for pid, info in PROVIDERS.items():
        stored = rows.get(KEY_PREFIX + pid)
        value = decrypt(stored) if stored else None
        if value:
            keys[pid], sources[pid] = value, "interface"
        elif info.env_key and getattr(settings, info.env_key, None):
            keys[pid], sources[pid] = getattr(settings, info.env_key), ".env"

    provider = rows.get("ai.chat_provider") or settings.ai_provider
    if provider not in PROVIDERS:
        provider = "local"
    model = rows.get("ai.chat_model")
    if model is None:
        model = (settings.ai_model if provider == settings.ai_provider else "") or PROVIDERS[provider].chat_model
    emb_provider = rows.get("ai.embedding_provider") or "none"
    if emb_provider != "none" and (emb_provider not in PROVIDERS or not PROVIDERS[emb_provider].embeddings):
        emb_provider = "none"
    try:
        limit = int(rows["ai.daily_limit"]) if "ai.daily_limit" in rows else settings.ai_daily_limit
    except ValueError:
        limit = settings.ai_daily_limit
    def _num(key: str, cast, default):
        try:
            return cast(rows[key]) if key in rows else default
        except ValueError:
            return default

    try:
        prices = json.loads(rows.get("ai.prices", "{}"))
    except ValueError:
        prices = {}
    return AIConfig(
        global_daily_limit=_num("ai.global_daily_limit", int, 0),
        monthly_budget_usd=_num("ai.monthly_budget_usd", float, 0.0),
        prices=prices if isinstance(prices, dict) else {},
        chat_provider=provider,
        chat_model=model,
        embedding_provider=emb_provider,
        embedding_model=rows.get("ai.embedding_model", ""),
        daily_limit=limit,
        custom_base_url=rows.get("ai.custom_base_url") or settings.custom_base_url or "",
        keys=keys,
        key_sources=sources,
    )


def key_hint(key: str | None) -> str | None:
    if not key:
        return None
    return f"…{key[-4:]}" if len(key) > 8 else "…"
