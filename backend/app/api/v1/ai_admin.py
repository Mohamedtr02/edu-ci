"""Réglages de l'IA par l'administrateur : fournisseur et modèle modifiables à tout moment, clés API chiffrées."""
import json
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.db.session import get_db
from app.models import AIResponseCache, Document, DocumentChunk, User
from app.services import ai_costs
from app.services.ai_config import KEY_PREFIX, PROVIDERS, encrypt, get_ai_config, key_hint, set_value
from app.services.ai_providers import ProviderError, chat, embed, list_models

router = APIRouter(prefix="/admin/ai", tags=["administration"])
admin_only = require_roles("admin")


def _overview(db: Session) -> dict:
    cfg = get_ai_config(db)
    ready = db.scalar(select(func.count(Document.id)).where(Document.status == "ready"))
    # documents dont les vecteurs ne correspondent pas au modèle d'embeddings actuel
    if cfg.embedding_id:
        mismatch = Document.embedding_model.is_(None) | (Document.embedding_model != cfg.embedding_id)
    else:
        mismatch = Document.embedding_model.is_not(None)
    stale = db.scalar(select(func.count(Document.id)).where(Document.status == "ready", mismatch))
    return {
        "chat_provider": cfg.chat_provider,
        "chat_model": cfg.chat_model,
        "embedding_provider": cfg.embedding_provider,
        "embedding_model": cfg.embedding_model,
        "daily_limit": cfg.daily_limit,
        "global_daily_limit": cfg.global_daily_limit,
        "monthly_budget_usd": cfg.monthly_budget_usd,
        "prices": cfg.prices or {},
        "builtin_prices": {m: list(p) for m, p in ai_costs.BUILTIN_PRICES.items()},
        "custom_base_url": cfg.custom_base_url,
        "active": cfg.usable(cfg.chat_provider) and (cfg.chat_provider == "local" or bool(cfg.chat_model)),
        "providers": [
            {
                "id": p.id,
                "label": p.label,
                "chat": True,
                "embeddings": p.embeddings,
                "needs_key": p.needs_key,
                "configured": cfg.usable(p.id),
                "key_hint": key_hint(cfg.key(p.id)),
                "key_source": cfg.key_sources.get(p.id),
                "default_chat_model": p.chat_model,
                "default_embedding_model": p.embedding_model,
            }
            for p in PROVIDERS.values()
        ],
        "index": {
            "documents_ready": ready,
            "chunks": db.scalar(select(func.count(DocumentChunk.id))),
            "documents_to_reindex": stale,
        },
    }


@router.get("")
def get_settings(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return _overview(db)


class AISettingsIn(BaseModel):
    chat_provider: str
    chat_model: str = Field(default="", max_length=120)
    embedding_provider: str = "none"
    embedding_model: str = Field(default="", max_length=120)
    daily_limit: int = Field(ge=1, le=1000)
    custom_base_url: str = Field(default="", max_length=300)


@router.put("")
def save_settings(data: AISettingsIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if data.chat_provider not in PROVIDERS:
        raise HTTPException(status_code=422, detail="Fournisseur inconnu.")
    if data.embedding_provider != "none" and (data.embedding_provider not in PROVIDERS or not PROVIDERS[data.embedding_provider].embeddings):
        raise HTTPException(status_code=422, detail="Ce fournisseur ne propose pas d'embeddings.")
    if data.custom_base_url and not data.custom_base_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="L'URL de base doit commencer par http:// ou https://.")
    before = get_ai_config(db)
    set_value(db, "ai.custom_base_url", data.custom_base_url.strip() or None, admin.id)
    db.flush()
    cfg = get_ai_config(db)
    if data.chat_provider != "local":
        if not cfg.usable(data.chat_provider):
            raise HTTPException(status_code=422, detail="Enregistre d'abord la clé API (ou l'URL) de ce fournisseur.")
        if not data.chat_model.strip():
            raise HTTPException(status_code=422, detail="Choisis un modèle.")
    if data.embedding_provider != "none":
        if not cfg.usable(data.embedding_provider):
            raise HTTPException(status_code=422, detail="Enregistre d'abord la clé API du fournisseur d'embeddings.")
        if not data.embedding_model.strip():
            raise HTTPException(status_code=422, detail="Choisis un modèle d'embeddings.")
    set_value(db, "ai.chat_provider", data.chat_provider, admin.id)
    set_value(db, "ai.chat_model", data.chat_model.strip() if data.chat_provider != "local" else "", admin.id)
    set_value(db, "ai.embedding_provider", data.embedding_provider, admin.id)
    set_value(db, "ai.embedding_model", data.embedding_model.strip() if data.embedding_provider != "none" else "", admin.id)
    set_value(db, "ai.daily_limit", str(data.daily_limit), admin.id)
    db.commit()
    out = _overview(db)
    after = get_ai_config(db)
    out["reindex_needed"] = before.embedding_id != after.embedding_id and out["index"]["documents_ready"] > 0
    return out


class KeyIn(BaseModel):
    api_key: str = Field(min_length=8, max_length=500)


@router.put("/keys/{provider}")
def save_key(provider: str, data: KeyIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if provider not in PROVIDERS or PROVIDERS[provider].kind == "local":
        raise HTTPException(status_code=404, detail="Fournisseur inconnu.")
    set_value(db, KEY_PREFIX + provider, encrypt(data.api_key.strip()), admin.id)
    db.commit()
    return _overview(db)


@router.delete("/keys/{provider}")
def delete_key(provider: str, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Fournisseur inconnu.")
    set_value(db, KEY_PREFIX + provider, None, admin.id)
    db.flush()
    cfg = get_ai_config(db)
    if cfg.chat_provider == provider and not cfg.usable(provider):  # plus de clé : retour au mode local
        set_value(db, "ai.chat_provider", "local", admin.id)
    if cfg.embedding_provider == provider and not cfg.usable(provider):
        set_value(db, "ai.embedding_provider", "none", admin.id)
    db.commit()
    return _overview(db)


@router.get("/models/{provider}")
def models(provider: str, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Fournisseur inconnu.")
    try:
        return {"models": list_models(get_ai_config(db), provider)}
    except ProviderError as e:
        raise HTTPException(status_code=502, detail=str(e))


class TestIn(BaseModel):
    provider: str
    model: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="chat", pattern="^(chat|embeddings)$")


@router.post("/test")
def test_provider(data: TestIn, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Appel minimal pour vérifier une clé et un modèle avant de les activer."""
    if data.provider not in PROVIDERS or PROVIDERS[data.provider].kind == "local":
        raise HTTPException(status_code=422, detail="Fournisseur inconnu.")
    cfg = get_ai_config(db)
    started = time.monotonic()
    try:
        if data.kind == "embeddings":
            vec = embed(cfg, ["Théorème de Thalès"], provider=data.provider, model=data.model)[0]
            sample = f"vecteur de dimension {len(vec)}"
        else:
            full = chat(
                cfg, provider=data.provider, model=data.model, max_tokens=2000,
                system="Tu réponds en français, en une phrase.", messages=[{"role": "user", "content": "Dis bonjour à un élève de 3ème."}],
            )
            sample = full[:300]
        if data.kind == "chat":
            from app.services.ai_tutor import usage_of

            tokens_in, tokens_out = usage_of(full)
            ai_costs.record(db, cfg, user_id=None, purpose="test", provider=data.provider, model=data.model, input_tokens=tokens_in, output_tokens=tokens_out)
            db.commit()
    except ProviderError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # réponse inattendue du fournisseur : on l'affiche au lieu d'une erreur 500
        return {"ok": False, "error": f"Réponse inattendue du fournisseur ({type(e).__name__})."}
    return {"ok": True, "sample": sample, "seconds": round(time.monotonic() - started, 1)}


# --- Consommation, quotas et budget -------------------------------------------------------------------


@router.get("/usage")
def usage(days: int = 30, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    return ai_costs.summary(db, get_ai_config(db), max(1, min(days, 365)))


class LimitsIn(BaseModel):
    global_daily_limit: int = Field(default=0, ge=0, le=1_000_000)  # 0 = illimité
    monthly_budget_usd: float = Field(default=0, ge=0, le=100_000)  # 0 = pas de budget
    # modèle -> [prix entrée, prix sortie] en dollars par million de jetons (pour les fournisseurs sans prix intégré)
    prices: dict[str, list[float]] = Field(default_factory=dict)


@router.put("/limits")
def save_limits(data: LimitsIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    prices = {}
    for model, pair in data.prices.items():
        if len(pair) != 2 or any(p < 0 for p in pair) or not model.strip():
            raise HTTPException(status_code=422, detail=f"Prix invalide pour « {model} » : deux nombres positifs (entrée, sortie).")
        prices[model.strip()] = [float(pair[0]), float(pair[1])]
    set_value(db, "ai.global_daily_limit", str(data.global_daily_limit), admin.id)
    set_value(db, "ai.monthly_budget_usd", str(data.monthly_budget_usd), admin.id)
    set_value(db, "ai.prices", json.dumps(prices), admin.id)
    db.commit()
    return ai_costs.summary(db, get_ai_config(db))


@router.post("/cache/clear")
def clear_cache(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    n = db.query(AIResponseCache).delete()
    db.commit()
    return {"deleted": n}
