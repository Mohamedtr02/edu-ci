"""Compilation PDF des leçons, déléguée au service isolé services/latex-compiler.

Une compilation est identifiée par l'empreinte du source et des fichiers : compiler deux fois le
même contenu réutilise le résultat. Elle s'exécute en tâche de fond (1 à 2 minutes sur l'offre
gratuite de Render) ; l'éditeur interroge son état.
"""
import base64
import logging
import re
import time
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models import LatexBuild, LessonAsset
from app.services import blob_storage
from app.services.latex_lesson import parse_lesson, shuffle_qcm_source, source_hash
from app.services.lesson_files import text_includes

log = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=10)
UNAVAILABLE = (502, 503, 504)
RETRIES, RETRY_DELAY = 2, 20  # secondes ; le réveil d'un service gratuit prend environ une minute
# Lignes du préambule reprises pour compiler les figures TikZ seules (couleurs, macros, bibliothèques).
PREAMBLE_KEEP = re.compile(r"^\s*\\(usepackage|usetikzlibrary|newcommand|renewcommand|definecolor|DeclareMathOperator|tikzset|pgfplotsset)\b")


def compiler_enabled() -> bool:
    return bool(settings.compiler_url and settings.compiler_token)


def figure_preamble(src: str) -> str:
    head = src.split("\\begin{document}")[0]
    return "\n".join(line for line in head.splitlines() if PREAMBLE_KEEP.match(line) and "babel" not in line)


def request_build(db: Session, lesson_id: int | None, src: str, assets: dict[str, int], *, exam_id: int | None = None) -> LatexBuild:
    """Renvoie la compilation de ce contenu (existante, en cours, ou nouvellement demandée), pour une leçon ou une évaluation."""
    digest = source_hash(src, assets)
    owner = LatexBuild.exam_id == exam_id if exam_id is not None else LatexBuild.lesson_id == lesson_id
    build = db.scalar(select(LatexBuild).where(owner, LatexBuild.source_hash == digest))
    if build is not None:
        stale = build.status == "pending" and utcnow() - build.created_at > STALE_AFTER
        if build.status == "ready" or (build.status == "pending" and not stale):
            return build
        build.status, build.errors, build.log, build.created_at, build.finished_at = "pending", [], "", utcnow(), None
    else:
        build = LatexBuild(lesson_id=None if exam_id is not None else lesson_id, exam_id=exam_id, source_hash=digest)
        db.add(build)
    if not compiler_enabled():
        build.status = "error"
        build.errors = [{"line": None, "message": "Service de compilation PDF non configuré (COMPILER_URL). L'aperçu reste disponible."}]
        build.finished_at = utcnow()
    db.flush()
    return build


def run_build(build_id: int, src: str, assets: dict[str, int]) -> None:
    """Tâche de fond : envoie le source au service de compilation et enregistre le résultat."""
    with SessionLocal() as db:
        build = db.get(LatexBuild, build_id)
        if build is None or build.status != "pending":
            return
        rows = db.scalars(select(LessonAsset).where(LessonAsset.id.in_(list(assets.values()) or [0]))).all()
        files = [{"path": a.path, "data_b64": base64.b64encode(blob_storage.load(a) or b"").decode()} for a in rows]
        payload = {
            "main": shuffle_qcm_source(src, text_includes(db, build.lesson_id, assets) if build.lesson_id else {}),
            "files": files,
            "figures": parse_lesson(src, includes=text_includes(db, build.lesson_id, assets) if build.lesson_id else {}).figure_sources,
            "figure_preamble": figure_preamble(src),
        }
        try:
            for attempt in range(RETRIES + 1):
                r = httpx.post(
                    f"{settings.compiler_url.rstrip('/')}/compile", json=payload,
                    headers={"X-Compiler-Token": settings.compiler_token}, timeout=420,
                )
                # 502/503/504 : page d'erreur de l'hébergeur (service en démarrage ou redémarré), pas du compilateur.
                if r.status_code not in UNAVAILABLE or attempt == RETRIES:
                    break
                time.sleep(RETRY_DELAY)
            if r.status_code in UNAVAILABLE:
                raise RuntimeError(
                    f"Service de compilation momentanément indisponible (erreur {r.status_code} de l'hébergeur) : il démarre "
                    "ou vient de redémarrer, par exemple faute de mémoire sur l'offre gratuite. Réessaie dans une minute."
                )
            if r.status_code != 200:
                detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else "réponse inattendue"
                raise RuntimeError(f"Service de compilation : erreur {r.status_code} ({detail})")
            out = r.json()
            build.status = "ready" if out.get("ok") else "error"
            build.errors = out.get("errors") or []
            build.log = out.get("log") or ""
            build.pdf = base64.b64decode(out["pdf_b64"]) if out.get("pdf_b64") else None
            build.figures = out.get("figures") or []
            build.seconds = out.get("seconds")
        except (httpx.HTTPError, RuntimeError, ValueError) as e:
            log.warning("Compilation %s impossible : %s", build_id, e)
            build.status = "error"
            msg = str(e) if isinstance(e, RuntimeError) else "Service de compilation injoignable (il se réveille peut-être : réessaie dans une minute)."
            build.errors = [{"line": None, "message": msg}]
        build.finished_at = utcnow()
        db.commit()


def build_out(build: LatexBuild | None) -> dict | None:
    if build is None:
        return None
    return {
        "id": build.id,
        "status": build.status,
        "errors": build.errors,
        "figures": [f is not None for f in (build.figures or [])],
        "seconds": build.seconds,
        "created_at": build.created_at.isoformat(),
        "log_tail": (build.log or "")[-3000:] if build.status == "error" else "",
    }
