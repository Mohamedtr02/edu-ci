"""Documents pédagogiques : stockage, extraction du texte, découpage et indexation pour le RAG."""
import io
import logging
import re
import zipfile
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import Document, DocumentChunk
from app.services import blob_storage
from app.services.ai_config import get_ai_config
from app.services.ai_providers import ProviderError, embed

log = logging.getLogger(__name__)

ALLOWED = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".txt": "text/plain", ".md": "text/markdown"}
DOC_KINDS = ("cours", "examen", "corrige", "exercices", "autre")
KIND_LABELS = {"cours": "Cours", "examen": "Sujet d'examen", "corrige": "Corrigé", "exercices": "Exercices", "autre": "Autre"}
CHUNK_CHARS = 1200
OVERLAP_CHARS = 200


class ExtractionError(Exception):
    pass


BINARY_SIGNATURES = (b"%PDF", b"PK\x03\x04", b"MZ", b"\x7fELF", b"\xff\xd8", b"\x89PNG", b"GIF8", b"Rar!", b"7z\xbc\xaf")
MAX_DOCX_XML = 60 * 1024 * 1024  # texte décompressé d'un Word : au-delà, archive suspecte (bombe de décompression)


def real_document_type(ext: str, data: bytes) -> str | None:
    """Vérifie le contenu réel (pas seulement l'extension). Renvoie la raison du refus, ou None."""
    if ext == ".pdf":
        return None if b"%PDF-" in data[:1024] else "ce fichier n'est pas un vrai PDF"
    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
                if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                    return "ce fichier n'est pas un vrai document Word (.docx)"
                if sum(i.file_size for i in z.infolist()) > MAX_DOCX_XML:
                    return "document Word anormalement volumineux une fois décompressé"
        except zipfile.BadZipFile:
            return "ce fichier n'est pas un vrai document Word (.docx)"
        return None
    if ext in (".txt", ".md"):
        if data.startswith(BINARY_SIGNATURES) or b"\x00" in data[:8192]:
            return "ce fichier n'est pas un fichier texte"
        return None
    return "format non pris en charge"


def storage_path(doc: Document) -> Path:
    """Emplacement sur disque des documents déposés avant le stockage en base (ancienne version)."""
    return Path(settings.storage_dir) / "documents" / doc.storage_name


def file_bytes(doc: Document) -> bytes:
    if doc.storage_key or doc.data is not None:
        return blob_storage.load(doc)
    return storage_path(doc).read_bytes()  # documents déposés avant le stockage en base


def extract_pages(data: bytes, ext: str) -> list[tuple[int | None, str]]:
    """Renvoie [(numéro de page ou None, texte)]."""
    if ext == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                reader.decrypt("")
            pages = [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
        except (PdfReadError, ValueError, KeyError) as e:
            raise ExtractionError("PDF illisible ou protégé par mot de passe.") from e
    elif ext == ".docx":
        import docx

        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as e:
            raise ExtractionError("Fichier Word illisible.") from e
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        pages = [(None, "\n\n".join(parts))]
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        pages = [(None, text)]
    if sum(len(t.strip()) for _, t in pages) < 40:
        raise ExtractionError(
            "Aucun texte exploitable. S'il s'agit d'un PDF scanné (image), dépose une version texte : la reconnaissance de caractères n'est pas prise en charge."
        )
    return pages


def _clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def chunk_pages(pages: list[tuple[int | None, str]]) -> list[tuple[int | None, str]]:
    """Découpe en morceaux d'environ CHUNK_CHARS caractères, sans couper au milieu d'un paragraphe si possible."""
    chunks: list[tuple[int | None, str]] = []
    for page, raw in pages:
        text = _clean(raw)
        if not text:
            continue
        paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\s*(?:\d+[.)]|[-•*]|Exercice|EXERCICE|Partie|PARTIE))", text) if p.strip()]
        pieces: list[str] = []
        for p in paras:  # paragraphes trop longs : découpe par phrases
            while len(p) > CHUNK_CHARS:
                cut = max(p.rfind(". ", 0, CHUNK_CHARS), p.rfind("\n", 0, CHUNK_CHARS))
                cut = cut + 1 if cut > CHUNK_CHARS // 2 else CHUNK_CHARS
                pieces.append(p[:cut].strip())
                p = p[cut:].strip()
            if p:
                pieces.append(p)
        current = ""
        for piece in pieces:
            if current and len(current) + len(piece) + 2 > CHUNK_CHARS:
                chunks.append((page, current))
                tail = current[-OVERLAP_CHARS:]
                current = (tail[tail.find(" ") + 1 :] if " " in tail else tail) + "\n\n" + piece
            else:
                current = f"{current}\n\n{piece}" if current else piece
        if current:
            chunks.append((page, current))
    return chunks


def embed_document_chunks(db: Session, doc: Document) -> str | None:
    """(Re)calcule les embeddings d'un document selon la configuration courante. Renvoie un avertissement éventuel."""
    cfg = get_ai_config(db)
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.position)).all()
    if not cfg.embeddings_active:
        for c in chunks:
            c.embedding = None
        doc.embedding_model = None
        return None
    try:
        vectors = embed(cfg, [c.content for c in chunks])
    except ProviderError as e:
        for c in chunks:
            c.embedding = None
        doc.embedding_model = None
        return f"Indexé en recherche par mots-clés uniquement (embeddings indisponibles : {e})."
    for c, v in zip(chunks, vectors):
        c.embedding = v
    doc.embedding_model = cfg.embedding_id
    return None


def process_document(document_id: int) -> None:
    """Extraction + découpage + embeddings. Lancé en tâche de fond après le dépôt."""
    with SessionLocal() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            return
        try:
            data = file_bytes(doc)
            pages = extract_pages(data, Path(doc.filename).suffix.lower())
            pieces = chunk_pages(pages)
            db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
            for i, (page, text) in enumerate(pieces):
                db.add(DocumentChunk(document_id=doc.id, position=i, page=page, content=text))
            db.flush()
            doc.page_count = sum(1 for p, _ in pages if p is not None) or None
            doc.chunk_count = len(pieces)
            doc.error = embed_document_chunks(db, doc)
            doc.status = "ready"
        except (ExtractionError, OSError) as e:
            db.rollback()
            doc = db.get(Document, document_id)
            doc.status, doc.error, doc.chunk_count = "error", str(e), 0
        except Exception:
            log.exception("Indexation du document %s impossible", document_id)
            db.rollback()
            doc = db.get(Document, document_id)
            doc.status, doc.error = "error", "Erreur inattendue pendant l'indexation."
        db.commit()


def reembed_all() -> dict:
    """Après un changement de modèle d'embeddings : recalcule les vecteurs de tous les documents prêts."""
    done = warnings = 0
    with SessionLocal() as db:
        for doc in db.scalars(select(Document).where(Document.status == "ready")).all():
            warning = embed_document_chunks(db, doc)
            doc.error = warning
            warnings += 1 if warning else 0
            done += 1
            db.commit()
    return {"documents": done, "warnings": warnings}
