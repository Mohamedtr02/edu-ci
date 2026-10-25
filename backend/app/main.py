from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1 import (
    admin,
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
    mock_exams,
    notifications,
    official,
    planning,
)
from app.core.config import settings
from app.core.constants import LEVELS, OFFICIAL_EXAMS, SERIES
from app.db.session import check_database, get_db
from app.models import Subject

app = FastAPI(
    title="Edu-CI API",
    description="API de la plateforme éducative Edu-CI",
    version="0.3.0",
)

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


for module in (auth, links, catalog, classes, assignments, planning, official, mock_exams, ai, notifications, dashboard, admin, ai_admin, documents, library, bank, authoring):
    api.include_router(module.router)

app.include_router(api)


@app.get("/")
def root():
    return {"message": "Bienvenue sur Edu-CI API", "docs": "/docs"}
