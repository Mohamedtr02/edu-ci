"""Limitation simple du nombre de demandes (mémoire du processus).

Suffisant avec une seule instance de l'API ; avec plusieurs, la déplacer vers Redis ou le reverse proxy.
"""
import time
from collections import defaultdict

from fastapi import HTTPException, Request

_hits: dict[str, list[float]] = defaultdict(list)


def reset() -> None:
    _hits.clear()


def hit(key: str, limit: int, window_seconds: int, message: str = "Trop de demandes. Réessaie dans quelques minutes.") -> None:
    """Compte une demande pour `key` ; refuse (429) au-delà de `limit` demandes dans la fenêtre."""
    now = time.time()
    recent = [t for t in _hits.get(key, []) if now - t < window_seconds]
    if len(recent) >= limit:
        _hits[key] = recent
        raise HTTPException(status_code=429, detail=message)
    recent.append(now)
    _hits[key] = recent


def client_ip(request: Request) -> str:
    # Derrière le proxy de Render, l'adresse réelle est la première de X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "inconnue")
