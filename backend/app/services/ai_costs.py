"""Consommation et coûts de l'IA : enregistrement, synthèse, budget mensuel.

Les prix intégrés sont ceux de l'API Claude (dollars par million de jetons). Pour les autres fournisseurs,
l'administrateur renseigne les prix de ses modèles : sans prix, les jetons sont comptés mais le coût reste inconnu.
"""
from datetime import datetime, time, timedelta

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from app.core.time import today, utcnow
from app.models import AIUsage, User
from app.services.ai_config import AIConfig
from app.services.notifications import notify

BUILTIN_PRICES = {
    "claude-fable-5-1": (10.0, 50.0), "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
}


def price_for(cfg: AIConfig, model: str) -> tuple[float, float] | None:
    custom = (cfg.prices or {}).get(model)
    if isinstance(custom, (list, tuple)) and len(custom) == 2:
        try:
            return float(custom[0]), float(custom[1])
        except (TypeError, ValueError):
            return None
    return BUILTIN_PRICES.get(model)


def month_start() -> datetime:
    d = today()
    return datetime(d.year, d.month, 1)


def month_cost(db: Session) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(AIUsage.cost_usd), 0.0)).where(AIUsage.created_at >= month_start())) or 0.0)


def budget_exceeded(db: Session, cfg: AIConfig) -> bool:
    return cfg.monthly_budget_usd > 0 and month_cost(db) >= cfg.monthly_budget_usd


def record(db: Session, cfg: AIConfig, *, user_id: int | None, purpose: str, provider: str, model: str,
           input_tokens: int = 0, output_tokens: int = 0, cached: bool = False) -> AIUsage:
    price = price_for(cfg, model)
    cost = None if price is None else round((input_tokens * price[0] + output_tokens * price[1]) / 1_000_000, 6)
    usage = AIUsage(user_id=user_id, purpose=purpose, provider=provider, model=model, input_tokens=input_tokens,
                    output_tokens=output_tokens, cost_usd=0.0 if cached else cost, cached=cached)
    db.add(usage)
    db.flush()
    if cfg.monthly_budget_usd > 0 and not cached:
        spent = month_cost(db)
        month = month_start().strftime("%Y-%m")
        admins = list(db.scalars(select(User.id).where(User.role == "admin", User.is_active.is_(True))))
        for share, label in ((1.0, "100"), (0.8, "80")):
            if spent >= share * cfg.monthly_budget_usd:
                detail = "Le tuteur passe en mode local (gratuit) jusqu'au mois prochain ou jusqu'à une hausse du budget." if share == 1.0 else "Pense à ajuster le budget ou le modèle."
                notify(db, admins, f"Budget IA : {label} % atteint", f"{spent:.2f} $ dépensés sur {cfg.monthly_budget_usd:.2f} $ ce mois-ci. {detail}",
                       link="/admin/ai", dedup_key=f"budget{label}:{month}")
                break
    return usage


def summary(db: Session, cfg: AIConfig, days: int = 30) -> dict:
    since = datetime.combine(today() - timedelta(days=days - 1), time.min)
    rows = db.execute(
        select(AIUsage.purpose, AIUsage.provider, AIUsage.model, func.count(AIUsage.id), func.sum(AIUsage.input_tokens),
               func.sum(AIUsage.output_tokens), func.sum(AIUsage.cost_usd), func.sum(cast(AIUsage.cached, Integer)))
        .where(AIUsage.created_at >= since)
        .group_by(AIUsage.purpose, AIUsage.provider, AIUsage.model)
    ).all()
    by_model = [
        {"purpose": p, "provider": pr, "model": m, "calls": int(n), "input_tokens": int(i or 0), "output_tokens": int(o or 0),
         "cost_usd": None if price_for(cfg, m) is None and not c else round(float(c or 0), 4), "cached": int(cached or 0)}
        for p, pr, m, n, i, o, c, cached in rows
    ]
    start_today = datetime.combine(today(), time.min)
    return {
        "days": days,
        "by_model": by_model,
        "today_calls": db.scalar(select(func.count(AIUsage.id)).where(AIUsage.created_at >= start_today, AIUsage.cached.is_(False))),
        "month_cost_usd": round(month_cost(db), 4),
        "monthly_budget_usd": cfg.monthly_budget_usd,
        "budget_exceeded": budget_exceeded(db, cfg),
        "global_daily_limit": cfg.global_daily_limit,
        "unknown_prices": sorted({r["model"] for r in by_model if r["cost_usd"] is None}),
        "since": since.isoformat(),
        "generated_at": utcnow().isoformat(),
    }
