"""Bibliothèque de documents pédagogiques (administrateur) : dépôt, indexation, recherche de test."""
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import LEVELS, OFFICIAL_EXAMS
from app.core.deps import require_roles
from app.db.session import get_db
from app.models import Document, DocumentChunk, Subject, User
from app.services import blob_storage
from app.services.documents import ALLOWED, DOC_KINDS, KIND_LABELS, file_bytes, process_document, real_document_type, reembed_all, storage_path
from app.services.retrieval import search

router = APIRouter(prefix="/documents", tags=["documents pédagogiques"])
admin_only = require_roles("admin")


def _out(db: Session, d: Document) -> dict:
    subject = db.get(Subject, d.subject_id) if d.subject_id else None
    related = db.get(Document, d.related_id) if d.related_id else None
    return {
        "id": d.id,
        "title": d.title,
        "kind": d.kind,
        "kind_label": KIND_LABELS.get(d.kind, d.kind),
        "subject_id": d.subject_id,
        "subject_name": subject.name if subject else None,
        "level": d.level,
        "level_label": LEVELS.get(d.level, d.level) if d.level else None,
        "exam": d.exam,
        "year": d.year,
        "description": d.description,
        "related_id": d.related_id,
        "related_title": related.title if related else None,
        "filename": d.filename,
        "size": d.size,
        "page_count": d.page_count,
        "status": d.status,
        "error": d.error,
        "chunk_count": d.chunk_count,
        "embedding_model": d.embedding_model,
        "created_at": d.created_at.isoformat(),
    }


def _check_meta(db: Session, *, kind: str, subject_id: int | None, level: str | None, exam: str | None, related_id: int | None, self_id: int | None = None) -> None:
    if kind not in DOC_KINDS:
        raise HTTPException(status_code=422, detail="Type de document inconnu.")
    if subject_id is not None and db.get(Subject, subject_id) is None:
        raise HTTPException(status_code=422, detail="Matière inconnue.")
    if level is not None and level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    if exam is not None and exam not in OFFICIAL_EXAMS:
        raise HTTPException(status_code=422, detail="Examen inconnu.")
    if related_id is not None and (related_id == self_id or db.get(Document, related_id) is None):
        raise HTTPException(status_code=422, detail="Document associé introuvable.")


def _link(db: Session, doc: Document, related_id: int | None) -> None:
    """Lien sujet <-> corrigé, maintenu dans les deux sens."""
    if doc.related_id and doc.related_id != related_id:
        old = db.get(Document, doc.related_id)
        if old and old.related_id == doc.id:
            old.related_id = None
    doc.related_id = related_id
    if related_id:
        db.get(Document, related_id).related_id = doc.id


def _blank(v: str | None) -> str | None:
    return v.strip() or None if isinstance(v, str) else v


@router.get("")
def list_documents(
    kind: str | None = None, subject_id: int | None = None, level: str | None = None, q: str | None = None,
    _: User = Depends(admin_only), db: Session = Depends(get_db),
):
    query = select(Document).order_by(Document.id.desc())
    if kind:
        query = query.where(Document.kind == kind)
    if subject_id:
        query = query.where(Document.subject_id == subject_id)
    if level:
        query = query.where(Document.level == level)
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(Document.title).like(like) | func.lower(Document.filename).like(like))
    return [_out(db, d) for d in db.scalars(query.limit(500))]


@router.get("/meta")
def documents_meta(_: User = Depends(admin_only)):
    return {
        "kinds": [{"code": k, "label": KIND_LABELS[k]} for k in DOC_KINDS],
        "extensions": sorted(ALLOWED),
        "max_upload_mb": settings.max_upload_mb,
        "exams": list(OFFICIAL_EXAMS),
    }


@router.post("", status_code=201)
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=2, max_length=200),
    kind: str = Form(...),
    subject_id: int | None = Form(None),
    level: str | None = Form(None),
    exam: str | None = Form(None),
    year: int | None = Form(None, ge=1950, le=2100),
    description: str = Form(""),
    related_id: int | None = Form(None),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    level, exam = _blank(level), _blank(exam)
    _check_meta(db, kind=kind, subject_id=subject_id, level=level, exam=exam, related_id=related_id)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(status_code=422, detail=f"Format non pris en charge. Formats acceptés : {', '.join(sorted(ALLOWED))}.")
    limit = settings.max_upload_mb * 1024 * 1024
    buffer = bytearray()
    while chunk := await file.read(1024 * 1024):  # lecture par blocs, en refusant les fichiers trop gros
        buffer += chunk
        if len(buffer) > limit:
            raise HTTPException(status_code=413, detail=f"Fichier trop volumineux (maximum {settings.max_upload_mb} Mo).")
    size = len(buffer)
    if size == 0:
        raise HTTPException(status_code=422, detail="Fichier vide.")
    if problem := real_document_type(ext, bytes(buffer)):
        raise HTTPException(status_code=422, detail=f"Fichier refusé : {problem}.")
    storage_name = f"{uuid.uuid4().hex}{ext}"
    doc = Document(
        title=title.strip(), kind=kind, subject_id=subject_id, level=level, exam=exam, year=year, description=description.strip(),
        filename=Path(file.filename).name[:255], storage_name=storage_name, mime=ALLOWED[ext], size=size, uploaded_by=admin.id,
    )
    blob_storage.save(doc, bytes(buffer), ALLOWED[ext], "documents")
    db.add(doc)
    db.flush()
    _link(db, doc, related_id)
    db.commit()
    background.add_task(process_document, doc.id)
    return _out(db, doc)


class DocumentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    kind: str | None = None
    subject_id: int | None = None
    level: str | None = None
    exam: str | None = None
    year: int | None = Field(default=None, ge=1950, le=2100)
    description: str | None = None
    related_id: int | None = None


@router.patch("/{document_id}")
def patch_document(document_id: int, data: DocumentPatch, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    fields = data.model_dump(exclude_unset=True)
    for k in ("level", "exam"):
        if k in fields:
            fields[k] = _blank(fields[k])
    merged = {k: fields.get(k, getattr(doc, k)) for k in ("kind", "subject_id", "level", "exam", "related_id")}
    _check_meta(db, **merged, self_id=doc.id)
    if "related_id" in fields:
        _link(db, doc, fields.pop("related_id"))
    for k, v in fields.items():
        setattr(doc, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return _out(db, doc)


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    path = storage_path(doc)
    blob_storage.delete(doc)
    _link(db, doc, None)
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)


@router.post("/{document_id}/reprocess")
def reprocess(document_id: int, background: BackgroundTasks, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    doc.status, doc.error = "processing", None
    db.commit()
    background.add_task(process_document, doc.id)
    return _out(db, doc)


@router.get("/{document_id}/file")
def download(document_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    try:
        content = file_bytes(doc) if doc else None
    except OSError:
        content = None
    if content is None:
        raise HTTPException(status_code=404, detail="Fichier introuvable.")
    return Response(content, media_type=doc.mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}"})


@router.get("/{document_id}/chunks")
def chunks(document_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    rows = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.position).limit(200))
    return [{"position": c.position, "page": c.page, "content": c.content, "embedded": c.embedding is not None} for c in rows]


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    subject_id: int | None = None
    level: str | None = None
    kind: str | None = None


@router.post("/search")
def search_documents(data: SearchIn, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Pour vérifier ce que le tuteur retrouvera sur une question donnée."""
    hits = search(db, data.query, subject_id=data.subject_id, level=data.level, kinds=[data.kind] if data.kind else None, k=8)
    return [{**h.source(), "score": h.score, "content": h.content} for h in hits]


@router.post("/reindex", status_code=202)
def reindex(background: BackgroundTasks, _: User = Depends(admin_only)):
    """Recalcule les embeddings de tous les documents (après un changement de modèle d'embeddings)."""
    background.add_task(reembed_all)
    return {"detail": "Réindexation lancée. Les documents restent consultables pendant l'opération."}
