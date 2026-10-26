"""Appels aux fournisseurs d'IA, toujours côté serveur.

- Anthropic : SDK officiel `anthropic`.
- Les autres (OpenAI, Mistral, Gemini, DeepSeek, Groq, Ollama, OpenRouter…) exposent une API
  compatible OpenAI : un seul client HTTP suffit, seule l'URL de base change.
"""
import logging
import time

import httpx

from app.services.ai_config import PROVIDERS, AIConfig

log = logging.getLogger(__name__)

TIMEOUT = 120.0
RETRY_DELAY = 2.0  # secondes avant la nouvelle tentative
# Modèles qui acceptent le repli automatique côté serveur en cas de refus de sécurité.
ANTHROPIC_FALLBACK_MODELS = {"claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class ChatText(str):
    """Texte de la réponse, avec la consommation de l'appel (jetons d'entrée et de sortie)."""

    input_tokens: int = 0
    output_tokens: int = 0

    @classmethod
    def of(cls, text: str, input_tokens: int | None, output_tokens: int | None) -> "ChatText":
        out = cls(text)
        out.input_tokens, out.output_tokens = int(input_tokens or 0), int(output_tokens or 0)
        return out


class ProviderError(Exception):
    """Erreur présentable à l'administrateur (jamais la clé API)."""


def _anthropic_client(key: str):
    try:
        import anthropic
    except ImportError as e:  # dépendance facultative
        raise ProviderError("Le paquet « anthropic » n'est pas installé (pip install -e \".[ai]\").") from e
    return anthropic, anthropic.Anthropic(api_key=key, timeout=TIMEOUT, max_retries=2)


def _anthropic_errors(anthropic, e: Exception) -> ProviderError:
    if isinstance(e, anthropic.AuthenticationError):
        return ProviderError("Clé API Anthropic refusée.")
    if isinstance(e, anthropic.PermissionDeniedError):
        return ProviderError("Cette clé Anthropic n'a pas accès à ce modèle.")
    if isinstance(e, anthropic.NotFoundError):
        return ProviderError("Modèle Anthropic introuvable : vérifie son identifiant.")
    if isinstance(e, anthropic.RateLimitError):
        return ProviderError("Limite de débit ou quota Anthropic atteint.")
    if isinstance(e, anthropic.APIStatusError):
        return ProviderError(f"Erreur Anthropic ({e.status_code}) : {e.message}")
    if isinstance(e, anthropic.APIConnectionError):
        return ProviderError("Impossible de joindre l'API Anthropic.")
    return ProviderError(f"Erreur Anthropic : {e}")


def _openai_error(provider: str, r: httpx.Response) -> ProviderError:
    label = PROVIDERS[provider].label
    msg = None
    try:
        body = r.json()
        if isinstance(body, list) and body:  # Gemini renvoie [{"error": {...}}]
            body = body[0]
        if isinstance(body, dict):
            err = body.get("error")
            msg = err.get("message") if isinstance(err, dict) else err or body.get("message") or body.get("detail")
    except ValueError:
        pass
    msg = str(msg)[:300] if msg else r.text[:200]
    if r.status_code in (401, 403):
        return ProviderError(f"Clé API {label} refusée.")
    if r.status_code == 404:
        return ProviderError(f"Modèle ou adresse introuvable chez {label}. {msg or ''}".strip())
    if r.status_code == 503 or "high demand" in msg.lower() or "overloaded" in msg.lower():
        return ProviderError(f"{label} est surchargé en ce moment (forte demande) : réessaie dans quelques minutes, ou choisis un autre modèle ou fournisseur.")
    if r.status_code == 429:
        if any(w in msg.lower() for w in ("credit", "quota", "billing")):
            return ProviderError(f"Plus de crédit chez {label} : recharge le compte ou change de fournisseur. ({msg})")
        return ProviderError(f"Trop de requêtes chez {label} (limite de débit), réessaie dans un instant. ({msg})")
    return ProviderError(f"Erreur {label} ({r.status_code}) : {msg or 'réponse inattendue'}")


def _headers(cfg: AIConfig, provider: str) -> dict[str, str]:
    key = cfg.key(provider)
    return {"Authorization": f"Bearer {key}"} if key else {}


def _base(cfg: AIConfig, provider: str) -> str:
    base = cfg.base_url(provider)
    if not base:
        raise ProviderError("Indique l'URL de base de l'API compatible OpenAI.")
    return base


def chat(cfg: AIConfig, *, provider: str, model: str, system: str, messages: list[dict], max_tokens: int = 16000) -> str:
    """Envoie une conversation et renvoie le texte de la réponse."""
    if not model:
        raise ProviderError("Aucun modèle choisi pour ce fournisseur.")
    if not cfg.usable(provider):
        raise ProviderError("Fournisseur non configuré (clé API manquante).")
    kind = PROVIDERS[provider].kind

    if kind == "anthropic":
        anthropic, client = _anthropic_client(cfg.key(provider))
        params = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
        try:
            if model in ANTHROPIC_FALLBACK_MODELS:
                response = client.beta.messages.create(**params, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
            else:
                response = client.messages.create(**params)
        except Exception as e:
            raise _anthropic_errors(anthropic, e) from e
        usage = getattr(response, "usage", None)
        tokens = (getattr(usage, "input_tokens", 0), getattr(usage, "output_tokens", 0))
        if response.stop_reason == "refusal":
            return ChatText.of("Je ne peux pas répondre à cette demande. Reformule ta question en restant sur le travail scolaire.", *tokens)
        return ChatText.of("".join(b.text for b in response.content if b.type == "text").strip(), *tokens)

    payload = {"model": model, "messages": [{"role": "system", "content": system}, *messages]}
    r = _post(cfg, provider, "/chat/completions", payload)
    try:
        body = r.json()
        choice = body["choices"][0]
        text = ((choice.get("message") or {}).get("content") or "").strip()
    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as e:
        raise ProviderError("Réponse du fournisseur illisible.") from e
    if not text and choice.get("finish_reason") == "length":
        # Modèles qui « réfléchissent » (Gemini 2.5/3…) : la limite de jetons a été atteinte avant la réponse.
        raise ProviderError(f"{PROVIDERS[provider].label} n'a pas eu le temps de répondre (limite de longueur atteinte) : réessaie, ou choisis un modèle plus rapide.")
    usage = body.get("usage") or {}
    return ChatText.of(text, usage.get("prompt_tokens"), usage.get("completion_tokens"))


RETRY_STATUSES = (429, 500, 502, 503, 504)  # surcharge passagère du fournisseur (« high demand »…)


def _post(cfg: AIConfig, provider: str, path: str, payload: dict) -> httpx.Response:
    """Appel à une API compatible OpenAI, avec une nouvelle tentative après une surcharge passagère."""
    for attempt in range(2):
        try:
            r = httpx.post(f"{_base(cfg, provider)}{path}", json=payload, headers=_headers(cfg, provider), timeout=TIMEOUT)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{PROVIDERS[provider].label} met trop de temps à répondre : réessaie dans un instant.") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"Impossible de joindre {PROVIDERS[provider].label}.") from e
        if r.status_code in RETRY_STATUSES and attempt == 0:
            time.sleep(RETRY_DELAY)
            continue
        if r.status_code >= 400:
            raise _openai_error(provider, r)
        return r
    raise _openai_error(provider, r)


def embed(cfg: AIConfig, texts: list[str], *, provider: str | None = None, model: str | None = None) -> list[list[float]]:
    """Vecteurs d'embeddings, par lots."""
    provider = provider or cfg.embedding_provider
    model = model or cfg.embedding_model
    if provider == "none" or not PROVIDERS.get(provider) or not PROVIDERS[provider].embeddings:
        raise ProviderError("Ce fournisseur ne propose pas d'embeddings.")
    if not cfg.usable(provider):
        raise ProviderError("Fournisseur d'embeddings non configuré (clé API manquante).")
    out: list[list[float]] = []
    for i in range(0, len(texts), 64):
        batch = texts[i : i + 64]
        r = _post(cfg, provider, "/embeddings", {"model": model, "input": batch})
        try:
            data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
            out.extend(d["embedding"] for d in data)
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            raise ProviderError(f"Réponse d'embeddings illisible ({PROVIDERS[provider].label}).") from e
    return out


def list_models(cfg: AIConfig, provider: str) -> list[str]:
    if not cfg.usable(provider) or PROVIDERS[provider].kind == "local":
        raise ProviderError("Enregistre d'abord la clé API de ce fournisseur.")
    if PROVIDERS[provider].kind == "anthropic":
        anthropic, client = _anthropic_client(cfg.key(provider))
        try:
            return [m.id for m in client.models.list()]
        except Exception as e:
            raise _anthropic_errors(anthropic, e) from e
    try:
        r = httpx.get(f"{_base(cfg, provider)}/models", headers=_headers(cfg, provider), timeout=30)
    except httpx.HTTPError as e:
        raise ProviderError(f"Impossible de joindre {PROVIDERS[provider].label}.") from e
    if r.status_code >= 400:
        raise _openai_error(provider, r)
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    return sorted(i.removeprefix("models/") for i in ids if i)
