"""Phase 1 : bibliothèque, leçons LaTeX (classe educi), versions, publication aux classes, compilation PDF."""
import base64
import io

import pytest

from app.core.config import settings
from app.tests.conftest import subject_id_for

LESSON = r"""\documentclass{educi}
\matiere{Mathématiques}
\niveau{3e}
\chapitre{Calcul littéral}
\lecon{Équations du premier degré}
\titresalternatifs{Résolution d'une équation à une inconnue}
\motscles{équation, inconnue}
\begin{document}
\section{Cours}
\begin{definition}
Une équation du premier degré s'écrit $ax + b = 0$ avec $a \neq 0$.
\end{definition}
\begin{methode}[Résoudre]
On isole le terme en $x$, puis on divise par $a$.
\end{methode}
\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}
\section{Exercices}
\begin{qcm}[fixe]{Résoudre $2x + 3 = 11$}
  \bonne{$x = 4$} \mauvaise{$x = 7$} \mauvaise{$x = 8$}
  \indice{Commence par soustraire 3 aux deux membres.}
  \correction{$2x = 8$ donc $x = 4$.}
\end{qcm}
\numerique{Résoudre $3x = 12$.}{4}{0}
\end{document}
"""
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


@pytest.fixture
def admin(make_admin):
    return make_admin()


def chapter(admin, level="3e", series=None, title="Calcul littéral", subject="maths"):
    r = admin.post("/chapters", {"subject_id": subject_id_for(subject), "level": level, "series": series, "title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def library_lesson(admin, source=LESSON, validate=True, **kw):
    cid = chapter(admin, **kw)
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Équations"}).json()["id"]
    assert admin.put(f"/lessons/{lid}/draft", {"source": source}).status_code == 200
    if validate:
        r = admin.post(f"/lessons/{lid}/validate", {})
        assert r.status_code == 200, r.text
    return lid


def teacher_with_class(make_user, subject="maths", level="3e"):
    teacher, student = make_user("teacher", subject=subject), make_user("student", level=level)
    k = teacher.post("/classes", {"name": "3ème B", "level": level}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    return teacher, student, k


# --- Lecture du LaTeX et aperçu instantané -----------------------------------------------------------


def test_preview_returns_blocks_and_line_numbered_warnings(seeded, admin):
    r = admin.post("/latex/preview", {"source": LESSON}).json()
    assert r["meta"]["lecon"] == "Équations du premier degré"
    assert r["meta"]["titres_alternatifs"] == ["Résolution d'une équation à une inconnue"]
    kinds = [b["type"] for b in r["blocks"]]
    assert kinds == ["heading", "bloc", "bloc", "tikz", "heading", "qcm", "numerique"]
    assert r["blocks"][2]["title"] == "Résoudre" and r["warnings"] == []
    broken = admin.post("/latex/preview", {"source": LESSON.replace(r"\end{definition}", "").replace("$a \\neq 0$", "\\includegraphics{x.png}")}).json()
    assert any(w["level"] == "error" and w["line"] for w in broken["warnings"])


def test_students_cannot_use_the_editor(seeded, make_user):
    assert make_user("student").post("/latex/preview", {"source": LESSON}).status_code == 403


# --- Bibliothèque, validation, versions ----------------------------------------------------------------


def test_validated_library_lesson_is_shown_with_answers_hidden(seeded, admin, make_user):
    lid = library_lesson(admin)
    student = make_user("student")
    view = student.get(f"/lessons/{lid}").json()
    assert view["format"] == "latex" and view["title"] == "Équations du premier degré"
    qcm = next(b for b in view["blocks"] if b["type"] == "qcm")
    assert all("correct" not in c for c in qcm["choices"]) and "correction" not in qcm and "hints" not in qcm
    assert "answer" not in next(b for b in view["blocks"] if b["type"] == "numerique")
    # le QCM devient un exercice corrigé automatiquement
    r = student.post(f"/exercises/{qcm['exercise_id']}/attempt", {"chosen_index": 0}).json()
    assert r["is_correct"] is True and "x = 4" in r["explanation"]
    # l'enseignant voit les réponses
    staff = make_user("teacher").get(f"/lessons/{lid}").json()
    assert next(b for b in staff["blocks"] if b["type"] == "qcm")["choices"][0]["correct"] is True


def test_draft_library_lesson_is_invisible_to_students_and_teachers(seeded, admin, make_user):
    lid = library_lesson(admin, validate=False)
    assert make_user("student").get(f"/lessons/{lid}").status_code == 404
    lessons = [l for c in make_user("teacher").get("/library").json()["chapters"] for l in c["lessons"]]
    assert lid not in [l["id"] for l in lessons]


def test_version_with_errors_is_refused(seeded, admin):
    lid = library_lesson(admin, validate=False)
    admin.put(f"/lessons/{lid}/draft", {"source": LESSON.replace(r"\end{document}", r"\includegraphics{absente.png}\end{document}")})
    r = admin.post(f"/lessons/{lid}/versions", {})
    assert r.status_code == 422 and "absente.png" in r.json()["detail"]


def test_search_metadata_follow_the_validated_version(seeded, admin, db):
    from app.models import Lesson

    lid = library_lesson(admin)
    lesson = db.get(Lesson, lid)
    db.refresh(lesson)
    assert lesson.title == "Équations du premier degré"
    assert lesson.alt_titles == ["Résolution d'une équation à une inconnue"] and "inconnue" in lesson.keywords


def test_removed_qcm_is_archived_not_deleted(seeded, admin, make_user, db):
    from app.models import Exercise

    lid = library_lesson(admin)
    student = make_user("student")
    ex_id = next(b for b in student.get(f"/lessons/{lid}").json()["blocks"] if b["type"] == "qcm")["exercise_id"]
    student.post(f"/exercises/{ex_id}/attempt", {"chosen_index": 1})
    without_qcm = LESSON.split(r"\begin{qcm}")[0] + r"\end{document}"
    admin.put(f"/lessons/{lid}/draft", {"source": without_qcm})
    admin.post(f"/lessons/{lid}/validate", {})
    db.expire_all()
    assert db.get(Exercise, ex_id).archived is True  # l'historique des tentatives reste
    assert student.post(f"/exercises/{ex_id}/attempt", {"chosen_index": 0}).status_code == 404


# --- Enseignants : copie et publication ------------------------------------------------------------------


def test_teacher_cannot_modify_library_lesson_but_can_copy_it(seeded, admin, make_user):
    lid = library_lesson(admin)
    teacher = make_user("teacher")
    assert teacher.put(f"/lessons/{lid}/draft", {"source": "piraté"}).status_code == 403
    assert teacher.get(f"/lessons/{lid}/edit").status_code == 403
    copy_id = teacher.post(f"/lessons/{lid}/copy").json()["id"]
    edited = LESSON.replace("Équations du premier degré", "Équations — version de M. Koné")
    assert teacher.put(f"/lessons/{copy_id}/draft", {"source": edited}).status_code == 200
    # l'original est intact
    assert admin.get(f"/lessons/{lid}/edit").json()["source"] == LESSON
    assert make_user("student").get(f"/lessons/{lid}").json()["title"] == "Équations du premier degré"
    # une autre enseignante ne voit pas la copie
    other = make_user("teacher")
    assert other.get(f"/lessons/{copy_id}/edit").status_code == 403


def test_teacher_copy_is_visible_only_to_the_class_it_is_published_to(seeded, admin, make_user):
    lid = library_lesson(admin)
    teacher, student, k = teacher_with_class(make_user)
    outsider = make_user("student")
    copy_id = teacher.post(f"/lessons/{lid}/copy").json()["id"]
    teacher.put(f"/lessons/{copy_id}/draft", {"source": LESSON.replace("Équations du premier degré", "Équations (ma version)")})
    assert student.get(f"/lessons/{copy_id}").status_code == 404  # pas encore publiée
    r = teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": copy_id})
    assert r.status_code == 201, r.text
    assert student.get(f"/lessons/{copy_id}").json()["title"] == "Équations (ma version)"
    assert outsider.get(f"/lessons/{copy_id}").status_code == 404
    mine = student.get("/my-lessons").json()
    assert mine[0]["lesson_id"] == copy_id and mine[0]["teacher_name"] == teacher.user["full_name"]


def test_published_version_does_not_change_when_the_draft_changes(seeded, admin, make_user):
    lid = library_lesson(admin)
    teacher, student, k = teacher_with_class(make_user)
    copy_id = teacher.post(f"/lessons/{lid}/copy").json()["id"]
    teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": copy_id})
    teacher.put(f"/lessons/{copy_id}/draft", {"source": LESSON.replace("isole le terme", "TEXTE MODIFIÉ")})
    teacher.post(f"/lessons/{copy_id}/versions", {"note": "brouillon"})
    blocks = student.get(f"/lessons/{copy_id}").json()["blocks"]
    assert "isole le terme" in str(blocks) and "TEXTE MODIFIÉ" not in str(blocks)


def test_teacher_publishes_only_in_own_subject(seeded, admin, make_user):
    lid = library_lesson(admin)  # maths
    french, _, k = teacher_with_class(make_user, subject="francais")
    assert french.post(f"/classes/{k['id']}/publications", {"lesson_id": lid}).status_code == 422
    assert french.post(f"/lessons/{lid}/copy").status_code == 403


def test_library_lesson_can_be_published_as_is(seeded, admin, make_user):
    lid = library_lesson(admin)
    teacher, student, k = teacher_with_class(make_user)
    r = teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": lid})
    assert r.status_code == 201 and r.json()["version_number"] == 1
    assert student.get("/my-lessons").json()[0]["lesson_id"] == lid


def test_legacy_text_lesson_is_converted_to_latex_when_copied(seeded, make_user):
    teacher = make_user("teacher")
    thales = next(l for c in teacher.get("/library").json()["chapters"] if c["title"] == "Le théorème de Thalès" for l in c["lessons"])
    _, _, k = teacher_with_class(make_user)
    assert teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": thales["id"]}).status_code in (404, 422)
    copy_id = teacher.post(f"/lessons/{thales['id']}/copy").json()["id"]
    src = teacher.get(f"/lessons/{copy_id}/edit").json()["source"]
    assert src.startswith(r"\documentclass{educi}") and r"\begin{qcm}" in src and r"\bonne{" in src
    preview = teacher.post("/latex/preview", {"source": src}).json()
    assert not [w for w in preview["warnings"] if w["level"] == "error"]


# --- Séries --------------------------------------------------------------------------------------------


def test_lycee_student_must_choose_a_series(client, seeded):
    base = {"email": "tle@example.com", "password": "motdepasse-solide-1", "full_name": "Awa Traoré", "role": "student", "level": "Tle"}
    assert client.post("/api/v1/auth/register", json=base).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "serie": "B"}).status_code == 422  # série inexistante
    ok = client.post("/api/v1/auth/register", json={**base, "email": "tle2@example.com", "serie": "A1"})
    assert ok.status_code == 201 and ok.json()["user"]["serie"] == "A1"


def test_catalog_shows_chapters_of_the_student_series(seeded, admin, make_user):
    chapter(admin, level="Tle", series=["C", "D"], title="Nombres complexes")
    chapter(admin, level="Tle", series=["A1", "A2"], title="Statistiques (A)")
    titles_d = {c["title"] for c in make_user("student", level="Tle", serie="D").get("/courses?level=Tle").json()}
    titles_a1 = {c["title"] for c in make_user("student", level="Tle", serie="A1").get("/courses?level=Tle").json()}
    assert "Nombres complexes" in titles_d and "Statistiques (A)" not in titles_d
    assert "Statistiques (A)" in titles_a1 and "Nombres complexes" not in titles_a1
    assert admin.post("/chapters", {"subject_id": subject_id_for("maths"), "level": "3e", "series": ["C"], "title": "X"}).status_code == 422


# --- Images -------------------------------------------------------------------------------------------


def upload_image(actor, lid, path="images/triangle.png", content=PNG):
    return actor.client.post(f"/api/v1/lessons/{lid}/assets", data={"path": path}, files={"file": ("f", io.BytesIO(content))}, headers=actor.headers)


def test_images_are_attached_versioned_and_protected(seeded, admin, make_user):
    lid = library_lesson(admin, validate=False)
    r = upload_image(admin, lid)
    assert r.status_code == 201 and r.json()["latex"].endswith("{images/triangle.png}")
    assert upload_image(admin, lid, path="../../etc/passwd.png").status_code == 422
    assert upload_image(admin, lid, path="images/x.png", content=b"pas une image").status_code == 422
    assert upload_image(admin, lid, path="images/x.svg", content=b"<svg><script>alert(1)</script></svg>").status_code == 422
    src = LESSON.replace(r"\end{document}", "\\includegraphics[width=4cm]{images/triangle.png}\n\\end{document}")
    admin.put(f"/lessons/{lid}/draft", {"source": src})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    student = make_user("student")
    img = next(b for b in student.get(f"/lessons/{lid}").json()["blocks"] if b["type"] == "image")
    assert img["width"] == "4cm" and student.get(f"/lesson-assets/{img['asset_id']}").content == PNG
    # remplacée ensuite : la version validée garde l'ancienne image
    upload_image(admin, lid, content=PNG + b"v2")
    assert student.get(f"/lesson-assets/{img['asset_id']}").content == PNG
    # brouillon d'une autre leçon : image invisible pour un élève
    other = library_lesson(admin, validate=False, title="Autre")
    hidden = upload_image(admin, other).json()["id"]
    assert student.get(f"/lesson-assets/{hidden}").status_code == 404


# --- Compilation PDF -------------------------------------------------------------------------------------


def test_compile_without_service_reports_a_clear_error(seeded, admin, monkeypatch):
    monkeypatch.setattr(settings, "compiler_url", None)
    lid = library_lesson(admin, validate=False)
    r = admin.post(f"/lessons/{lid}/compile").json()
    assert r["status"] == "error" and "non configuré" in r["errors"][0]["message"]


def test_compiled_pdf_and_figures_are_served_to_students_of_the_published_version(seeded, admin, make_user, monkeypatch):
    import httpx

    import app.services.latex_build as build_module

    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    def fake_post(url, json, headers, timeout):
        calls.append((url, json, headers))
        return FakeResponse({"ok": True, "pdf_b64": base64.b64encode(b"%PDF-1.5 test").decode(), "errors": [], "log": "", "figures": ["<svg>fig</svg>"], "seconds": 1.2})

    monkeypatch.setattr(settings, "compiler_url", "http://compiler.test")
    monkeypatch.setattr(settings, "compiler_token", "jeton")
    monkeypatch.setattr(build_module.httpx, "post", fake_post)
    assert httpx  # (import utilisé par le monkeypatch ci-dessus)

    lid = library_lesson(admin, validate=False)
    build = admin.post(f"/lessons/{lid}/compile").json()  # la tâche de fond s'exécute à la fin de la requête
    assert calls and calls[0][2]["X-Compiler-Token"] == "jeton" and len(calls[0][1]["figures"]) == 1
    assert admin.get(f"/builds/{build['id']}").json()["status"] == "ready"
    assert admin.post(f"/lessons/{lid}/compile").json()["id"] == build["id"] and len(calls) == 1  # même contenu : pas de recompilation

    admin.post(f"/lessons/{lid}/validate", {})
    student = make_user("student")
    view = student.get(f"/lessons/{lid}").json()
    assert view["build"]["status"] == "ready" and view["build"]["figures"] == [True]
    assert student.get(f"/builds/{view['build']['id']}/pdf").content.startswith(b"%PDF")
    fig = student.get(f"/builds/{view['build']['id']}/figures/0")
    assert fig.text == "<svg>fig</svg>" and "default-src 'none'" in fig.headers["content-security-policy"]


def test_compiler_service_rejects_dangerous_paths():
    """Le service de compilation refuse les chemins hors du dossier de travail."""
    import importlib.util
    import pathlib

    from fastapi import HTTPException

    path = pathlib.Path(__file__).resolve().parents[3] / "services" / "latex-compiler" / "app.py"
    spec = importlib.util.spec_from_file_location("latex_compiler_app", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for bad in ("../secret.png", "/etc/passwd", "images/../../x.png", "main.tex", "a;rm -rf.png", ""):
        with pytest.raises(HTTPException):
            mod._safe(bad)
    assert str(mod._safe("images/triangle.png")) == "images/triangle.png"
