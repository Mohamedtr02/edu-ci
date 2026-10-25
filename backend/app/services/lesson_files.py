"""Fichiers d'une leçon : images (\\includegraphics), fichiers inclus (\\input) et packages (.sty).

Import d'un projet LaTeX (.zip ou .tex) avec les protections nécessaires : chemins dangereux, liens
symboliques, bombes de décompression, tailles, types réels.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Lesson, LessonAsset, User
from app.services import blob_storage
from app.services.images import dimensions, real_type_matches

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".pdf": "application/pdf"}
TEXT_TYPES = {".tex": "text/x-tex", ".sty": "text/x-tex", ".bib": "text/x-bibtex"}
FILE_TYPES = {**IMAGE_TYPES, **TEXT_TYPES}
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ZIP_FILES = 200
MAX_ZIP_TOTAL = 40 * 1024 * 1024
MAX_RATIO = 100  # taux de compression maximal d'un fichier (protection contre les bombes zip)
SAFE_PART = re.compile(r"^[A-Za-z0-9_\-.]+$")


def is_text(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in TEXT_TYPES


def check_path(name: str) -> PurePosixPath:
    p = PurePosixPath(name.strip().replace("\\", "/"))
    if (
        not name.strip() or p.is_absolute() or ".." in p.parts or len(str(p)) > 200 or ":" in str(p)
        or not all(SAFE_PART.match(part) and part not in (".",) for part in p.parts)
        or p.suffix.lower() not in FILE_TYPES or p.name in ("educi.cls", "main.pdf")
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Nom de fichier refusé : « {name} » (lettres, chiffres, - _ . et sous-dossiers ; formats PNG, JPG, SVG, PDF, TEX, STY).",
        )
    return p


def store_asset(db: Session, lesson: Lesson, path: str, data: bytes, user: User) -> LessonAsset:
    p = check_path(path)
    ext = p.suffix.lower()
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"« {p} » est trop volumineux (5 Mo maximum).")
    if not data:
        raise HTTPException(status_code=422, detail=f"« {p} » est vide.")
    if ext in TEXT_TYPES:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail=f"« {p} » doit être un fichier texte en UTF-8.")
    elif not real_type_matches(ext, data):
        raise HTTPException(status_code=422, detail=f"« {p} » : le contenu ne correspond pas à l'extension (ou SVG avec contenu actif).")
    for old in db.scalars(select(LessonAsset).where(LessonAsset.lesson_id == lesson.id, LessonAsset.path == str(p), LessonAsset.active.is_(True))):
        old.active = False  # remplacé, mais conservé pour les versions existantes
    width, height = dimensions(ext, data)
    asset = LessonAsset(lesson_id=lesson.id, path=str(p), mime=FILE_TYPES[ext], size=len(data), width=width, height=height, created_by=user.id)
    blob_storage.save(asset, data, asset.mime, f"lessons/{lesson.id}")
    db.add(asset)
    db.flush()
    return asset


def copy_asset(db: Session, source: LessonAsset, lesson: Lesson, user: User) -> LessonAsset:
    copy = LessonAsset(lesson_id=lesson.id, path=source.path, mime=source.mime, size=source.size, width=source.width,
                       height=source.height, description=source.description, created_by=user.id)
    blob_storage.save(copy, blob_storage.load(source), source.mime, f"lessons/{lesson.id}")
    db.add(copy)
    return copy


def text_includes(db: Session, lesson_id: int, asset_ids: dict[str, int] | None = None) -> dict[str, str]:
    """Contenu des fichiers .tex inclus (\\input) : ceux d'une version figée, ou les fichiers actifs de la leçon."""
    q = select(LessonAsset).where(LessonAsset.lesson_id == lesson_id)
    q = q.where(LessonAsset.id.in_(list(asset_ids.values()) or [0])) if asset_ids is not None else q.where(LessonAsset.active.is_(True))
    out = {}
    for a in db.scalars(q):
        if a.path.lower().endswith(".tex"):
            out[a.path] = (blob_storage.load(a) or b"").decode("utf-8", "replace")
    return out


@dataclass
class ImportReport:
    main: str
    source: str
    files: dict[str, bytes] = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)


def read_project(filename: str, data: bytes) -> ImportReport:
    """Lit un .tex seul ou un .zip (export Overleaf ou dossier compressé) et trouve le fichier principal."""
    if filename.lower().endswith(".tex"):
        try:
            return ImportReport(main=PurePosixPath(filename).name, source=data.decode("utf-8"))
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail="Le fichier .tex doit être encodé en UTF-8.")
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=422, detail="Importe un fichier .tex ou une archive .zip.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir()]
    except zipfile.BadZipFile:
        raise HTTPException(status_code=422, detail="Archive .zip illisible.")
    if len(infos) > MAX_ZIP_FILES:
        raise HTTPException(status_code=413, detail=f"Archive trop grande : {MAX_ZIP_FILES} fichiers au plus.")
    if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL:
        raise HTTPException(status_code=413, detail="Archive trop volumineuse une fois décompressée (40 Mo au plus).")
    names = [i.filename.replace("\\", "/") for i in infos]
    # Dossier racine unique (« mon-projet/main.tex ») : retiré des chemins.
    tops = {n.split("/")[0] for n in names}
    strip = f"{tops.pop()}/" if len(tops) == 1 and all("/" in n for n in names) else ""
    report = ImportReport(main="", source="")
    texts: dict[str, str] = {}
    for info, raw_name in zip(infos, names):
        name = raw_name[len(strip):]
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            report.ignored.append(f"{name} (lien symbolique)")
            continue
        parts = PurePosixPath(name).parts
        if ".." in parts or name.startswith("/") or ":" in name:
            report.ignored.append(f"{name} (chemin dangereux)")
            continue
        if name.startswith("__MACOSX/") or any(part.startswith(".") for part in parts):
            continue  # fichiers système ou cachés
        if info.file_size > MAX_FILE_BYTES:
            report.ignored.append(f"{name} (plus de 5 Mo)")
            continue
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO and info.file_size > 1024 * 1024:
            raise HTTPException(status_code=422, detail=f"Archive refusée : « {name} » est anormalement compressé.")
        try:
            check_path(name)
        except HTTPException:
            if PurePosixPath(name).name != "educi.cls":
                report.ignored.append(f"{name} (nom ou format non pris en charge)")
            continue
        content = z.read(info)
        if name.lower().endswith(".tex"):
            try:
                texts[name] = content.decode("utf-8")
            except UnicodeDecodeError:
                report.ignored.append(f"{name} (pas en UTF-8)")
                continue
        report.files[name] = content
    mains = [n for n, t in texts.items() if re.search(r"\\documentclass", t)]
    if not mains:
        raise HTTPException(status_code=422, detail="Aucun fichier .tex principal (avec \\documentclass) dans l'archive.")
    report.main = next((n for n in mains if PurePosixPath(n).name == "main.tex"), sorted(mains, key=len)[0])
    report.source = texts[report.main]
    report.files.pop(report.main)
    for other in mains:
        if other != report.main:
            report.ignored.append(f"{other} (autre fichier principal : une leçon par fichier)")
            report.files.pop(other, None)
    return report
