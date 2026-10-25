"""Figures TikZ dans l'aperçu de l'éditeur, sans compiler toute la leçon.

Chaque figure est identifiée par l'empreinte de son code et du préambule utile : une figure déjà compilée est
servie depuis le cache, seules les figures nouvelles ou modifiées partent au service de compilation (en tâche
de fond, quelques secondes). Une figure fautive reçoit son propre message d'erreur.
"""
import base64
import hashlib
import logging
import threading
import time
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models import FigureRender, LessonAsset
from app.services import blob_storage
from app.services.latex_build import UNAVAILABLE, compiler_enabled, figure_preamble

log = logging.getLogger(__name__)
# Sur l'offre gratuite, une compilation peut attendre son tour (une seule à la fois) puis prendre plusieurs
# minutes : on ne la relance qu'au-delà de ce délai.
STALE_AFTER = timedelta(minutes=10)
# Une seule compilation d'aperçu à la fois (le service n'en fait qu'une), et seulement pour des figures que
# l'éditeur réclame encore : pendant la frappe, les versions intermédiaires d'une figure sont abandonnées.
_job_lock = threading.Lock()
_last_poll: dict[str, float] = {}
STILL_WANTED = 45  # secondes depuis la dernière demande de l'éditeur (qui redemande toutes les 3 à 6 s)
CACHE_VERSION = "1"  # à changer si la classe ou l'en-tête des figures change (force la recompilation)


def figure_key(preamble: str, source: str) -> str:
    return hashlib.sha256(f"{CACHE_VERSION}\0{preamble}\0{source}".encode()).hexdigest()


def request_figures(db: Session, src: str, sources: list[str]) -> tuple[list[dict], list[tuple[str, str]]]:
    """État de chaque figure de l'aperçu, et liste (clé, code) des figures à compiler maintenant."""
    if not sources:
        return [], []
    if not compiler_enabled():
        return [{"key": None, "status": "disabled", "error": None} for _ in sources], []
    preamble = figure_preamble(src)
    keys = [figure_key(preamble, s) for s in sources]
    polled = time.monotonic()
    for key in keys:
        _last_poll[key] = polled
    if len(_last_poll) > 5000:  # mémoire bornée
        for key in [k for k, t in _last_poll.items() if polled - t > STILL_WANTED]:
            del _last_poll[key]
    rows = {r.key: r for r in db.scalars(select(FigureRender).where(FigureRender.key.in_(set(keys))))}
    todo: list[tuple[str, str]] = []
    now = utcnow()
    for key, source in zip(keys, sources):
        row = rows.get(key)
        if row is None:
            row = rows[key] = FigureRender(key=key, status="pending", created_at=now)
            db.add(row)
            todo.append((key, source))
        elif row.status == "pending" and now - row.created_at > STALE_AFTER:  # compilation perdue : on relance
            row.created_at = now
            todo.append((key, source))
    try:
        db.commit()
    except IntegrityError:  # même figure demandée en même temps par un autre onglet : elle est déjà en route
        db.rollback()
        rows = {r.key: r for r in db.scalars(select(FigureRender).where(FigureRender.key.in_(set(keys))))}
        todo = []
    todo = list(dict.fromkeys(todo))  # une figure présente deux fois n'est compilée qu'une fois
    now = utcnow()
    return [{"key": k, "status": rows[k].status, "error": rows[k].error,
             "waiting": int((now - rows[k].created_at).total_seconds()) if rows[k].status == "pending" else 0} for k in keys], todo


def run_figures(todo: list[tuple[str, str]], preamble: str, asset_ids: list[int]) -> None:
    """Tâche de fond : compile les figures demandées et enregistre leur SVG ou leur erreur."""
    if not todo:
        return
    with _job_lock:
        _run_figures(todo, preamble, asset_ids)


def _run_figures(todo: list[tuple[str, str]], preamble: str, asset_ids: list[int]) -> None:
    with SessionLocal() as db:
        now = time.monotonic()
        dropped = [key for key, _ in todo if now - _last_poll.get(key, 0) > STILL_WANTED]
        for key in dropped:  # plus réclamée : on l'oublie (elle sera recompilée si on la redemande)
            row = db.get(FigureRender, key)
            if row is not None and row.status == "pending":
                db.delete(row)
        db.commit()
        todo = [(k, s) for k, s in todo if k not in dropped]
        if not todo:
            return
        files = []
        if any("includegraphics" in source for _, source in todo):  # image insérée dans une figure
            for a in db.scalars(select(LessonAsset).where(LessonAsset.id.in_(asset_ids or [0]))):
                files.append({"path": a.path, "data_b64": base64.b64encode(blob_storage.load(a) or b"").decode()})
        try:
            r = httpx.post(f"{settings.compiler_url.rstrip('/')}/figures", headers={"X-Compiler-Token": settings.compiler_token}, timeout=300,
                           json={"figures": [s for _, s in todo], "figure_preamble": preamble, "files": files})
            if r.status_code in UNAVAILABLE:
                raise RuntimeError("Service de compilation en démarrage : la figure s'affichera dans un instant.")
            if r.status_code != 200:
                raise RuntimeError(f"Service de compilation : erreur {r.status_code}.")
            out = r.json()
            figures, errors = out.get("figures") or [], out.get("errors") or []
            results = list(zip(figures, errors, out.get("retry") or [False] * len(figures)))
        except (httpx.HTTPError, RuntimeError, ValueError) as e:
            log.warning("Aperçu des figures impossible : %s", e)
            # Erreur passagère : la ligne est supprimée, la prochaine demande relancera la compilation.
            for key, _ in todo:
                row = db.get(FigureRender, key)
                if row is not None:
                    db.delete(row)
            db.commit()
            return
        for (key, _), (svg, error, retry) in zip(todo, results):
            row = db.get(FigureRender, key)
            if row is None:
                continue
            if not svg and retry:  # temps dépassé : pas une erreur de la figure, elle sera redemandée par l'éditeur
                db.delete(row)
                continue
            row.status, row.svg, row.error, row.finished_at = ("ready", svg, None, utcnow()) if svg else ("error", None, error or "Erreur de compilation.", utcnow())
        db.commit()
