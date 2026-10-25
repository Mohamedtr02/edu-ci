"""Phase 5 : images et figures (import de projet LaTeX, fichiers inclus, stockage, illustrations du tuteur)."""
import io
import struct
import zipfile
import zlib

import pytest

from app.core.config import settings
from app.services import blob_storage
from app.services.images import dimensions
from app.tests.test_library import chapter


def png(w=120, h=80) -> bytes:
    raw = b"".join(b"\x00" + b"\x80\x40\x20" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


MAIN = r"""\documentclass{educi}
\matiere{Physique}\niveau{3e}\chapitre{Électricité}
\lecon{Le circuit électrique simple}
\motscles{circuit, pile, lampe}
\begin{document}
\section{Cours}
\begin{definition}
Un circuit électrique simple comporte une pile, une lampe et des fils de connexion.
\end{definition}
\begin{center}
\includegraphics[width=5cm]{images/schemas/circuit.png}
\end{center}
\input{chapitres/partie2}
\end{document}
"""
PART2 = r"""\begin{methode}[Réaliser un circuit]
On relie la borne + de la pile à la lampe, puis la lampe à la borne -.
\end{methode}
"""


def make_zip(files: dict[str, bytes], symlink: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (0o120777 << 16)
            z.writestr(info, "/etc/passwd")
    return buf.getvalue()


def new_lesson(admin, subject="maths"):
    cid = chapter(admin, title="Électricité", subject=subject)
    return admin.post(f"/chapters/{cid}/lessons", {"title": "Circuit"}).json()["id"]


def import_zip(actor, lid, data, name="projet.zip"):
    return actor.client.post(f"/api/v1/lessons/{lid}/import", files={"file": (name, io.BytesIO(data))}, headers=actor.headers)


# --- Import d'un projet LaTeX ---------------------------------------------------------------------------


def test_zip_project_with_subfolders_is_imported(seeded, make_admin):
    admin = make_admin()
    lid = new_lesson(admin)
    data = make_zip({
        "main.tex": MAIN.encode(), "images/schemas/circuit.png": png(), "chapitres/partie2.tex": PART2.encode(),
        "notes.docx": b"PK...", "__MACOSX/._main.tex": b"x",
    })
    r = import_zip(admin, lid, data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["main"] == "main.tex" and sorted(body["imported"]) == ["chapitres/partie2.tex", "images/schemas/circuit.png"]
    assert any("notes.docx" in i for i in body["ignored"]) and body["warnings"] == []
    img = next(a for a in body["assets"] if a["path"] == "images/schemas/circuit.png")
    assert (img["width"], img["height"]) == (120, 80) and img["kind"] == "image"
    # l'aperçu lit le fichier inclus
    preview = admin.post("/latex/preview", {"source": body["source"], "lesson_id": lid}).json()
    assert [b["type"] for b in preview["blocks"]] == ["heading", "bloc", "image", "bloc"]
    assert preview["blocks"][3]["title"] == "Réaliser un circuit"


def test_single_root_folder_is_removed_from_paths(seeded, make_admin):
    admin = make_admin()
    lid = new_lesson(admin)
    data = make_zip({"mon-projet/main.tex": MAIN.encode(), "mon-projet/images/schemas/circuit.png": png(), "mon-projet/chapitres/partie2.tex": PART2.encode()})
    assert sorted(import_zip(admin, lid, data).json()["imported"]) == ["chapitres/partie2.tex", "images/schemas/circuit.png"]


def test_missing_image_and_include_are_reported(seeded, make_admin):
    admin = make_admin()
    lid = new_lesson(admin)
    warnings = import_zip(admin, lid, make_zip({"main.tex": MAIN.encode()})).json()["warnings"]
    messages = " ".join(w["message"] for w in warnings)
    assert "images/schemas/circuit.png" in messages and "chapitres/partie2" in messages
    assert all(w["level"] == "error" for w in warnings)


def test_dangerous_archives_are_refused(seeded, make_admin):
    admin = make_admin()
    lid = new_lesson(admin)
    data = make_zip({"main.tex": MAIN.encode(), "../evil.png": png(), "images/ok.png": png()}, symlink="images/lien.png")
    body = import_zip(admin, lid, data).json()
    assert body["imported"] == ["images/ok.png"]
    assert any("evil.png" in i for i in body["ignored"]) and any("lien symbolique" in i for i in body["ignored"])
    bomb = make_zip({"main.tex": MAIN.encode(), "images/bombe.tex": b"0" * (3 * 1024 * 1024)})
    r = import_zip(admin, lid, bomb)
    assert r.status_code == 422 and "anormalement compressé" in r.json()["detail"]
    assert import_zip(admin, lid, make_zip({"lisezmoi.txt": b"x"})).status_code == 422  # pas de fichier principal
    assert import_zip(admin, lid, b"pas un zip").status_code == 422
    assert import_zip(admin, lid, b"x", name="cours.docx").status_code == 422


def test_teacher_cannot_import_into_a_library_lesson(seeded, make_admin, make_user):
    lid = new_lesson(make_admin())
    assert import_zip(make_user("teacher"), lid, make_zip({"main.tex": MAIN.encode()})).status_code == 403


def test_single_tex_file_import(seeded, make_admin):
    admin = make_admin()
    lid = new_lesson(admin)
    r = import_zip(admin, lid, MAIN.encode(), name="circuit.tex")
    assert r.status_code == 200 and r.json()["source"] == MAIN


# --- Versions, compilation, descriptions ---------------------------------------------------------------


def test_included_files_are_frozen_with_the_version_and_sent_to_the_compiler(seeded, make_admin, make_user, monkeypatch):
    import base64

    import app.services.latex_build as build_module

    sent = []

    class Ok:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            return {"ok": True, "pdf_b64": base64.b64encode(b"%PDF").decode(), "errors": [], "log": "", "figures": [], "seconds": 1}

    monkeypatch.setattr(settings, "compiler_url", "http://compiler.test")
    monkeypatch.setattr(settings, "compiler_token", "t")
    monkeypatch.setattr(build_module.httpx, "post", lambda url, json, headers, timeout: sent.append(json) or Ok())
    admin = make_admin()
    lid = new_lesson(admin)
    import_zip(admin, lid, make_zip({"main.tex": MAIN.encode(), "images/schemas/circuit.png": png(), "chapitres/partie2.tex": PART2.encode(), "macros.sty": b"\\newcommand{\\R}{x}"}))
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    paths = sorted(f["path"] for f in sent[-1]["files"])
    assert paths == ["chapitres/partie2.tex", "images/schemas/circuit.png", "macros.sty"]
    view = make_user("student").get(f"/lessons/{lid}").json()
    assert [b["type"] for b in view["blocks"]] == ["heading", "bloc", "image", "bloc"]  # le contenu inclus est figé


def test_image_description_is_used_as_alternative_text(seeded, make_admin, make_user):
    admin = make_admin()
    lid = new_lesson(admin)
    body = import_zip(admin, lid, make_zip({"main.tex": MAIN.encode(), "images/schemas/circuit.png": png(), "chapitres/partie2.tex": PART2.encode()})).json()
    asset = next(a for a in body["assets"] if a["kind"] == "image")
    r = admin.patch(f"/lesson-assets/{asset['id']}", {"description": "Schéma : pile reliée à une lampe par deux fils."})
    assert r.status_code == 200 and r.json()["description"].startswith("Schéma")
    admin.post(f"/lessons/{lid}/validate", {})
    img = next(b for b in make_user("student").get(f"/lessons/{lid}").json()["blocks"] if b["type"] == "image")
    assert img["alt"] == "Schéma : pile reliée à une lampe par deux fils."
    assert make_user("teacher").patch(f"/lesson-assets/{asset['id']}", {"description": "x"}).status_code == 403


def test_dimensions_of_png_and_svg():
    assert dimensions(".png", png(300, 200)) == (300, 200)
    assert dimensions(".svg", b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 480"></svg>') == (640, 480)
    assert dimensions(".svg", b'<svg width="50" height="20"></svg>') == (50, 20)


# --- Tuteur : illustrations de la leçon ------------------------------------------------------------------


def test_tutor_shows_lesson_illustrations_with_their_description(seeded, make_admin, make_user, monkeypatch):
    import app.services.ai_tutor as tutor_module
    from app.services.ai_providers import ChatText

    admin = make_admin()
    lid = new_lesson(admin, subject="maths")
    body = import_zip(admin, lid, make_zip({"main.tex": MAIN.replace("Physique", "Mathématiques").encode(), "images/schemas/circuit.png": png(), "chapitres/partie2.tex": PART2.encode()})).json()
    asset = next(a for a in body["assets"] if a["kind"] == "image")
    admin.patch(f"/lesson-assets/{asset['id']}", {"description": "Schéma d'un circuit : pile, lampe, deux fils."})
    admin.post(f"/lessons/{lid}/validate", {})
    admin.put("/admin/ai/keys/openai", {"api_key": "sk-test-0123456789abcdef"})
    admin.put("/admin/ai", {"chat_provider": "openai", "chat_model": "m", "daily_limit": 30})
    systems = []
    monkeypatch.setattr(tutor_module, "chat", lambda cfg, **k: systems.append(k["system"]) or ChatText.of("Regarde la Figure A.", 10, 5))

    student = make_user("student")
    r = student.post("/ai/chat", {"message": "C'est quoi un circuit électrique simple ?", "mode": "comprendre"}).json()
    assert r["illustrations"] and r["illustrations"][0]["label"] == "Figure A" and r["illustrations"][0]["type"] == "image"
    assert "Schéma d'un circuit" in systems[-1] and "tu ne vois pas leur contenu" in systems[-1]
    assert student.get(r["illustrations"][0]["url"].removeprefix("/api/v1")).content.startswith(b"\x89PNG")
    conv = student.get(f"/ai/conversations/{r['conversation_id']}").json()
    assert conv["messages"][1]["illustrations"][0]["label"] == "Figure A"


# --- Stockage S3 (simulé) -----------------------------------------------------------------------------------


class FakeS3:
    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def put(self, key, data, mime):
        self.objects[key] = data

    def get(self, key):
        return self.objects[key]

    def delete(self, key):
        self.objects.pop(key, None)


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(settings, "storage_backend", "s3")
    blob_storage.set_backend(fake)
    yield fake
    blob_storage.set_backend(None)


def test_files_go_to_object_storage_not_postgres(seeded, make_admin, make_user, s3, db):
    from app.models import Document, LessonAsset

    admin = make_admin()
    lid = new_lesson(admin)
    import_zip(admin, lid, make_zip({"main.tex": MAIN.encode(), "images/schemas/circuit.png": png(), "chapitres/partie2.tex": PART2.encode()}))
    stored = db.query(LessonAsset).filter_by(lesson_id=lid).all()
    assert stored and all(a.data is None and a.storage_key in s3.objects for a in stored)
    admin.post(f"/lessons/{lid}/validate", {})  # lecture des fichiers inclus depuis le stockage
    img = next(b for b in make_user("student").get(f"/lessons/{lid}").json()["blocks"] if b["type"] == "image")
    assert make_user("student").get(f"/lesson-assets/{img['asset_id']}").content.startswith(b"\x89PNG")

    from app.tests.conftest import subject_id_for

    r = admin.client.post("/api/v1/documents", data={"title": "Cours", "kind": "cours", "subject_id": str(subject_id_for("maths"))},
                          files={"file": ("c.txt", io.BytesIO(b"Le circuit electrique simple comporte une pile."))}, headers=admin.headers)
    doc = db.get(Document, r.json()["id"])
    assert doc.data is None and s3.objects[doc.storage_key].startswith(b"Le circuit")
    assert admin.get(f"/documents/{doc.id}/file").content.startswith(b"Le circuit")
    key = doc.storage_key
    admin.delete(f"/documents/{doc.id}")
    assert key not in s3.objects
