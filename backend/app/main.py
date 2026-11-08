import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1 import (
    admin,
    admin_accounts,
    admin_support,
    admin_schools,
    ai,
    ai_admin,
    assignments,
    auth,
    authoring,
    bank,
    catalog,
    classes,
    dashboard,
    documents,
    library,
    links,
    mfa,
    mock_exams,
    notifications,
    official,
    parental,
    planning,
    schools,
    support,
)
from app.core.config import settings
from app.core.constants import LEVELS, OFFICIAL_EXAMS, SERIES
from app.db.session import SessionLocal, check_database, get_db
from app.models import Subject

@asynccontextmanager
async def lifespan(_app: FastAPI):
    purge_deleted_accounts()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Edu-CI API",
    description="API de la plateforme éducative Edu-CI",
    version="0.3.0",
)

@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Erreur imprévue : message lisible avec une référence (au lieu d'un « Internal Server Error » brut), détail
    complet dans le journal du serveur (Render → Logs) pour retrouver la cause avec cette référence."""
    ref = uuid.uuid4().hex[:8]
    logging.getLogger("edu-ci").exception("Erreur imprévue %s sur %s %s", ref, request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": f"Erreur interne du serveur (référence {ref}). Réessaie ; si cela recommence, "
                                                             f"transmets cette référence à l'administrateur."})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """En-têtes par défaut (une route peut les préciser) : pas d'interprétation du type, pas d'affichage dans un site tiers,
    et pas de mise en cache des réponses personnelles par un intermédiaire."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Le frontend appelle l'API via un proxy same-origin (/api/*), le CORS ne sert
# qu'aux outils externes ou à l'accès direct pendant le développement.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)

api = APIRouter(prefix="/api/v1")


@api.get("/health", tags=["santé"])
def health():
    return {"status": "ok", "service": "edu-ci-backend"}


@api.get("/health/db", tags=["santé"])
def database_health():
    try:
        check_database()
        return {"status": "ok", "database": "connected"}
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="La base de données est indisponible.")


@api.get("/meta", tags=["santé"])
def meta(db: Session = Depends(get_db)):
    # Public : utilisé par le formulaire d'inscription (niveau de l'élève, matière de l'enseignant).
    subjects = [{"id": s.id, "code": s.code, "name": s.name} for s in db.scalars(select(Subject).order_by(Subject.name))]
    return {
        "levels": [{"code": k, "label": v, "series": list(SERIES.get(k, ()))} for k, v in LEVELS.items()],
        "exams": list(OFFICIAL_EXAMS),
        "subjects": subjects,
    }


for module in (auth, mfa, links, catalog, classes, assignments, planning, official, mock_exams, ai, notifications, dashboard, admin, admin_accounts, admin_schools, schools, ai_admin, documents, library, bank, authoring, support, parental, admin_support):
    api.include_router(module.router)

app.include_router(api)


def purge_deleted_accounts() -> None:
    """Comptes arrivés à la fin du délai de récupération (aussi vérifié à l'ouverture de l'administration)."""
    from app.services.lifecycle import purge_due

    try:
        with SessionLocal() as db:
            purge_due(db)
    except SQLAlchemyError:
        logging.getLogger("edu-ci").exception("Purge des comptes supprimés impossible au démarrage")


@app.get("/")
def root():
    return {"message": "Bienvenue sur Edu-CI API", "docs": "/docs"}
