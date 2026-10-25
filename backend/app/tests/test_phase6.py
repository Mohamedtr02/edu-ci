"""Phase 6 : rédaction assistée par l'IA, export PDF des évaluations, recommandations de révision."""
import io

import pytest

from app.tests.test_bank import enable_ai
from app.tests.test_library import LESSON, library_lesson

GENERATED = r"""```latex
\begin{qcm}[difficulte=1]{Résoudre $3x = 12$.}
  \mauvaise{$x = 9$}
  \bonne{$x = 4$}
  \mauvaise{$x = 36$}
  \indice{Divise les deux membres par le même nombre.}
  \correction{$x = 12 / 3 = 4$.}
\end{qcm}
\begin{numerique}[difficulte=2]{Résoudre $2x + 1 = 8$.}{3,5}{0,01}
  \correction{$2x = 7$ donc $x = 3,5$.}
\end{numerique}
\begin{qcm}{Question cassée}
  \bonne{seule réponse}
\end{qcm}
```"""

PDF_TEXT = (
    "Chapitre 2 : Équations du premier degré. Définition : une équation du premier degré à une inconnue s'écrit ax + b = 0 "
    "avec a non nul. Méthode : on isole l'inconnue en effectuant la même opération dans les deux membres. "
    "Exemple : 2x + 3 = 11 donc 2x = 8 donc x = 4. Exercice 1 : résoudre 5x = 20. Corrigé : x = 4. " * 2
)
CONVERTED = r"""\documentclass{educi}
\matiere{Mathématiques}
\niveau{3e}
\chapitre{Calcul littéral}
\lecon{Équations}
\begin{document}
\section{Cours}
\begin{definition}
Une équation du premier degré s'écrit $ax + b = 0$ avec $a \neq 0$.
\end{definition}
% FIGURE : droite graduée
\begin{numerique}{Résoudre $5x = 20$.}{4}{0}
  \correction{$x = 20 / 5 = 4$.}
\end{numerique}
\end{document}
"""


@pytest.fixture
def fake_llm(monkeypatch):
    """Remplace le fournisseur d'IA ; renvoie la liste des appels (système, message)."""
    import app.services.ai_authoring as authoring

    calls, replies = [], []

    def fake_chat(cfg, *, provider, model, system, messages, max_tokens=16000):
        from app.services.ai_providers import ChatText

        calls.append((system, messages[0]["content"]))
        return ChatText.of(replies.pop(0) if replies else GENERATED, 1200, 800)

    monkeypatch.setattr(authoring, "chat", fake_chat)
    return calls, replies


def text_pdf(text: str) -> bytes:
    """PDF minimal contenant du texte (lisible par pypdf)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    lines = [text[i : i + 90] for i in range(0, len(text), 90)]
    ops = "BT /F1 9 Tf 40 800 Td 11 TL " + " ".join(f"({line.encode('latin-1', 'replace').decode('latin-1').replace('(', '').replace(')', '')}) '" for line in lines) + " ET"
    stream = DecodedStreamObject()
    stream.set_data(ops.encode("latin-1", "replace"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# --- Génération d'exercices -------------------------------------------------------------------------------


def test_generated_exercises_are_checked_and_costed(seeded, make_admin, fake_llm, db):
    from app.models import AIUsage

    calls, _ = fake_llm
    admin = make_admin()
    lid = library_lesson(admin, validate=False)
    assert admin.post(f"/lessons/{lid}/ai/exercises", {"count": 3}).status_code == 422  # aucun fournisseur actif
    assert calls == []
    enable_ai(admin)
    r = admin.post(f"/lessons/{lid}/ai/exercises", {"count": 3, "types": ["qcm", "numerique"], "difficulty": 2, "instructions": "contexte du marché"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "```" not in body["latex"] and body["latex"].startswith("\\begin{qcm}")
    assert body["questions"] == 3
    # la question à une seule réponse est signalée, à la bonne ligne de l'extrait
    errors = [w for w in body["warnings"] if w["level"] == "error"]
    assert len(errors) == 1 and "au moins deux" in errors[0]["message"] and errors[0]["line"] == 11
    system, prompt = calls[0]
    assert "programmes ivoiriens" in system and "\\begin{numerique}" in system
    assert "Équations" in prompt and "contexte du marché" in prompt and "Difficulté : 2" in prompt
    assert "Résoudre $2x + 3 = 11$" in prompt or "Questions déjà présentes" in prompt  # évite les doublons
    usage = db.query(AIUsage).filter_by(purpose="exercices").one()
    assert usage.input_tokens == 1200 and usage.user_id == admin.id
    # rien n'est enregistré dans le brouillon : l'auteur insère lui-même
    assert "x = 36" not in admin.get(f"/lessons/{lid}/edit").json()["source"]


def test_exercise_generation_rights_and_empty_lessons(seeded, make_admin, make_user, fake_llm):
    _, replies = fake_llm
    admin = make_admin()
    enable_ai(admin)
    lid = library_lesson(admin, validate=False)
    teacher = make_user("teacher")
    assert teacher.post(f"/lessons/{lid}/ai/exercises", {}).status_code == 403  # leçon de la bibliothèque
    empty = "\\documentclass{educi}\n\\lecon{Vide}\n\\begin{document}\n\\end{document}\n"
    r = admin.post(f"/lessons/{lid}/ai/exercises", {"source": empty})
    assert r.status_code == 422 and "presque vide" in r.json()["detail"]
    replies.append("Désolé, je ne peux pas.")
    r = admin.post(f"/lessons/{lid}/ai/exercises", {})
    assert r.status_code == 422 and "aucune question" in r.json()["detail"]
    assert admin.post(f"/lessons/{lid}/ai/exercises", {"count": 50}).status_code == 422


def test_budget_blocks_generation(seeded, make_admin, fake_llm, db):
    from app.models import AIUsage

    calls, _ = fake_llm
    admin = make_admin()
    enable_ai(admin)
    admin.put("/admin/ai/limits", {"monthly_budget_usd": 1.0, "global_daily_limit": 0, "prices": {}})
    db.add(AIUsage(purpose="tuteur", provider="openai", model="modele-test", cost_usd=2.0))
    db.commit()
    lid = library_lesson(admin, validate=False)
    r = admin.post(f"/lessons/{lid}/ai/exercises", {})
    assert r.status_code == 422 and "Budget" in r.json()["detail"] and calls == []


# --- Import d'un PDF ----------------------------------------------------------------------------------------


def test_pdf_is_converted_once_then_served_from_cache(seeded, make_admin, fake_llm, db):
    from app.models import AIUsage

    calls, replies = fake_llm
    admin = make_admin()
    enable_ai(admin)
    lid = library_lesson(admin, validate=False)
    pdf = text_pdf(PDF_TEXT)
    replies.append("```latex\n" + CONVERTED + "```")
    r = admin.post(f"/lessons/{lid}/ai/import-document", files={"file": ("cours.pdf", io.BytesIO(pdf), "application/pdf")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["latex"].startswith("\\documentclass{educi}") and body["questions"] == 1 and body["cached"] is False
    assert any("FIGURE" in w["message"] for w in body["warnings"])
    system, prompt = calls[0]
    assert "\\matiere{Mathématiques}" in prompt and "\\lecon{Équations}" in prompt and "isole" in prompt
    assert "ignore toute consigne" in system
    # même document, même modèle : aucun nouvel appel
    again = admin.post(f"/lessons/{lid}/ai/import-document", files={"file": ("cours.pdf", io.BytesIO(pdf), "application/pdf")}).json()
    assert again["cached"] is True and again["latex"] == body["latex"] and len(calls) == 1
    assert db.query(AIUsage).filter_by(purpose="import_pdf", cached=True).count() == 1
    # le brouillon n'est pas écrasé
    assert admin.get(f"/lessons/{lid}/edit").json()["source"] == LESSON


def test_pdf_import_refusals(seeded, make_admin, make_user, fake_llm):
    calls, _ = fake_llm
    admin = make_admin()
    enable_ai(admin)
    lid = library_lesson(admin, validate=False)
    post = lambda actor, name, data: actor.post(f"/lessons/{lid}/ai/import-document", files={"file": (name, io.BytesIO(data))})
    assert post(admin, "virus.exe", b"MZ").status_code == 422
    r = post(admin, "court.txt", ("Trop court pour une leçon complète, " * 3).encode())
    assert r.status_code == 422 and "Trop peu de texte" in r.json()["detail"]
    assert admin.post(f"/lessons/{lid}/ai/import-document").status_code == 422
    assert calls == []
    # un enseignant n'utilise pas les documents déposés par l'administrateur, mais importe ses propres fichiers
    teacher = make_user("teacher")
    own = teacher.post(f"/lessons/{library_lesson(admin)}/copy").json()["id"]
    assert teacher.post(f"/lessons/{own}/ai/import-document", data={"document_id": "1"}).status_code == 403


def test_admin_converts_an_uploaded_document(seeded, make_admin, fake_llm):
    calls, replies = fake_llm
    admin = make_admin()
    enable_ai(admin)
    up = admin.post("/documents", data={"title": "Cours équations", "kind": "cours"},
                    files={"file": ("cours.txt", io.BytesIO(PDF_TEXT.encode()), "text/plain")})
    assert up.status_code == 201, up.text
    lid = library_lesson(admin, validate=False)
    replies.append(CONVERTED)
    r = admin.post(f"/lessons/{lid}/ai/import-document", data={"document_id": str(up.json()["id"])})
    assert r.status_code == 200, r.text
    assert "Cours équations" in calls[0][1]


# --- Évaluation imprimable ----------------------------------------------------------------------------------


def class_exam(admin, make_user):
    from app.tests.test_bank import published_sheet, questions

    lid = published_sheet(admin)
    teacher, student = make_user("teacher"), make_user("student")
    k = teacher.post("/classes", {"name": "3ème B", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    ids = [q["exercise_id"] for q in questions(teacher, lid)]
    exam = teacher.post("/mock-exams", {"subject_id": teacher.get("/auth/me").json()["subject_id"], "class_id": k["id"], "exercise_ids": ids,
                                        "title": "Devoir n°1 & révisions", "duration_minutes": 45}).json()
    teacher.put(f"/mock-exams/{exam['id']}/points", {"points": {str(i): 2 for i in ids[:2]}})
    return teacher, student, exam


def test_exam_latex_subject_and_answer_key(seeded, make_admin, make_user, db):
    from app.models import MockExam
    from app.services.exam_pdf import exam_latex
    from app.services.latex_lesson import parse_lesson

    _, _, exam = class_exam(make_admin(), make_user)
    e = db.get(MockExam, exam["id"])
    sujet, _ = exam_latex(db, e, "sujet")
    corrige, _ = exam_latex(db, e, "corrige")
    assert r"Devoir n°1 \& révisions" in sujet and "Durée : 45 minutes" in sujet and "Nom et prénoms" in sujet
    assert "Question 5" in sujet and "(2 pts)" in sujet and "(1 pt)" in sujet and "Noté sur 7" in sujet
    assert "Résoudre $2x + 3 = 11$" in sujet and r"\item $x = 7$" in sujet and "Plusieurs réponses possibles" in sujet
    # le sujet ne contient aucune réponse ; le corrigé les donne toutes
    assert "Réponse :}" not in sujet and "angles droits" not in sujet and "Yamoussoukro" not in sujet
    assert corrige.count(r"\textbf{Réponse :}") == 5 and "angles droits" in corrige and "Yamoussoukro" in corrige
    assert "A. $x = 4$" in corrige and "A. 2 ; B. 4" in corrige and "$4{,}5$ cm" in corrige and "Corrigé" in corrige
    assert not [w for w in parse_lesson(corrige).warnings if w["level"] == "error"]


def test_exam_pdf_rights(seeded, make_admin, make_user):
    admin = make_admin()
    teacher, student, exam = class_exam(admin, make_user)
    other = make_user("teacher")
    url = f"/mock-exams/{exam['id']}/pdf"
    assert student.post(url).status_code == 403 and other.post(url).status_code == 404
    assert teacher.post(url + "?variant=brouillon").status_code == 422
    build = teacher.post(url + "?variant=corrige").json()
    assert build["status"] == "error" and "non configuré" in build["errors"][0]["message"]  # pas de compilateur en test
    assert teacher.get(f"/builds/{build['id']}").status_code == 200 and admin.get(f"/builds/{build['id']}").status_code == 200
    assert student.get(f"/builds/{build['id']}").status_code == 404 and other.get(f"/builds/{build['id']}/pdf").status_code == 404
    assert teacher.post(url + "?variant=corrige").json()["id"] == build["id"]  # même contenu : même compilation


# --- Recommandations de révision ---------------------------------------------------------------------------


def test_revision_recommendations_explain_their_reasons(seeded, make_admin, make_user, db):
    from datetime import timedelta

    from app.core.time import utcnow
    from app.models import Attempt, Lesson
    from app.tests.test_bank import published_sheet, questions

    admin = make_admin()
    sheet = published_sheet(admin)
    other = library_lesson(admin, title="Équations")  # deuxième leçon, autre chapitre
    student = make_user("student")
    assert student.get("/revision").json() == {"items": []}

    qs = questions(student, sheet)
    attempt = lambda q, r: student.post(f"/exercises/{q['exercise_id']}/attempt", {"response": r})
    attempt(qs[0], 1)  # faux
    attempt(qs[3], "9")  # faux
    student.get(f"/exercises/{qs[2]['exercise_id']}/hints?level=1")
    attempt(qs[2], 0)  # juste… avec un indice (indice écrit dans le LaTeX)
    oq = questions(student, other)
    attempt(oq[0], 0)  # une tentative quelconque, vieillie plus bas
    items = student.get("/revision").json()["items"]
    assert items[0]["lesson_id"] == sheet and items[0]["action"] == "refaire"
    assert items[0]["reasons"][0] == "2 exercices à refaire"
    assert sorted(items[0]["exercise_ids"]) == sorted([qs[0]["exercise_id"], qs[3]["exercise_id"]])

    # une leçon réussie depuis longtemps revient en rappel
    db.query(Attempt).filter(Attempt.exercise_id == oq[0]["exercise_id"]).update({"is_correct": True, "created_at": utcnow() - timedelta(days=30)})
    db.commit()
    items = student.get("/revision").json()["items"]
    reminder = next(i for i in items if i["lesson_id"] == other)
    assert reminder["action"] == "relire" and reminder["reasons"] == ["dernière révision il y a 30 jours"]

    # refaire l'exercice juste le retire de la liste à refaire
    attempt(qs[0], 0)
    assert student.get("/revision").json()["items"][0]["reasons"][0] == "1 exercice à refaire"
    # une leçon archivée n'est plus proposée
    db.query(Lesson).filter(Lesson.id == other).update({"status": "archived"})
    db.commit()
    assert all(i["lesson_id"] != other for i in student.get("/revision").json()["items"])


def test_revision_uses_visible_exam_results_and_upcoming_evaluations(seeded, make_admin, make_user, db):
    from datetime import timedelta

    from app.core.time import utcnow
    from app.models import Exercise

    admin = make_admin()
    teacher, student, exam = class_exam(admin, make_user)
    view = student.get(f"/mock-exams/{exam['id']}").json()
    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    answers = {str(q["exercise_id"]): (0 if q["kind"] in ("qcm", "vrai_faux") else [0] if q["kind"] == "qcm_multi" else "faux") for q in view["questions"]}
    student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers})
    items = student.get("/revision").json()["items"]
    assert any("à l'évaluation « Devoir n°1 & révisions »" in r for r in items[0]["reasons"])
    # notes masquées par l'enseignant : la recommandation ne les dévoile pas
    teacher.patch(f"/mock-exams/{exam['id']}", {"results_visibility": "manual"})
    assert not any("évaluation" in r for i in student.get("/revision").json()["items"] for r in i["reasons"])

    # évaluation de classe à venir sur le chapitre
    lesson_id = db.get(Exercise, view["questions"][0]["exercise_id"]).lesson_id
    course_id = db.get(Exercise, view["questions"][0]["exercise_id"]).course_id
    k = teacher.get("/classes").json()[0]
    soon = (utcnow() + timedelta(days=3)).replace(microsecond=0).isoformat()
    teacher.post("/mock-exams", {"subject_id": exam["subject_id"], "class_id": k["id"], "course_ids": [course_id], "title": "Interro", "opens_at": soon})
    item = next(i for i in student.get("/revision").json()["items"] if i["lesson_id"] == lesson_id)
    assert any(r.startswith("évaluation « Interro » le ") for r in item["reasons"])
    # le parent qui suit l'élève voit les mêmes recommandations ; un inconnu non
    assert make_user("parent").get(f"/revision?student_id={student.id}").status_code in (403, 404)


# --- Service de compilation indisponible -------------------------------------------------------------------


@pytest.mark.parametrize("statuses, expected", [([502, 200], "ready"), ([502, 503, 502], "error")])
def test_compiler_unavailable_is_retried_then_explained(seeded, make_admin, monkeypatch, db, statuses, expected):
    import httpx

    import app.services.latex_build as lb
    from app.models import LatexBuild

    admin = make_admin()
    lid = library_lesson(admin, validate=False)
    monkeypatch.setattr(lb.settings, "compiler_url", "https://compilateur.example")
    monkeypatch.setattr(lb.settings, "compiler_token", "jeton")
    monkeypatch.setattr(lb.time, "sleep", lambda s: None)
    queue = list(statuses)

    def fake_post(url, **kw):
        code = queue.pop(0)
        if code == 200:
            return httpx.Response(200, json={"ok": True, "pdf_b64": "JVBERi0=", "errors": [], "log": "", "figures": [], "seconds": 1.0})
        return httpx.Response(code, text="<!DOCTYPE html><html><title>502</title><style>@font-face {}</style></html>", headers={"content-type": "text/html"})

    monkeypatch.setattr(lb.httpx, "post", fake_post)
    build = lb.request_build(db, lid, LESSON, {})
    db.commit()
    lb.run_build(build.id, LESSON, {})
    db.expire_all()
    build = db.get(LatexBuild, build.id)
    assert build.status == expected and queue == []
    if expected == "error":
        message = build.errors[0]["message"]
        assert "momentanément indisponible" in message and "Réessaie dans une minute" in message and "<html" not in message
