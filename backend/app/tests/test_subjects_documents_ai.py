"""Corrections (rappels, séances orphelines, heure de remise, examen en cours…), un enseignant par matière,
bibliothèque de documents (RAG) et fournisseur d'IA modifiable à chaud."""
import io
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.time import utcnow
from app.models import AppSetting, Assignment, AssignmentPreparation, StudySession
from app.services.documents import chunk_pages
from app.tests.conftest import subject_id_for


@pytest.fixture
def klass(seeded, make_user):
    """Classe de 3e : professeur principal de maths, un élève, un parent associé."""
    teacher, student, parent = make_user("teacher"), make_user("student"), make_user("parent")
    k = teacher.post("/classes", {"name": "3ème B", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    parent.post("/links", {"student_email": student.user["email"]})
    student.post(f"/links/{student.get('/links').json()[0]['id']}/accept")
    return {"teacher": teacher, "student": student, "parent": parent, "klass": k}


def new_assignment(w, due: datetime, **extra):
    r = w["teacher"].post("/assignments", {"class_id": w["klass"]["id"], "title": "Devoir de Thalès", "due_at": due.isoformat(), "mandatory_prep": True, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def available_every_day(student, start="17:00", end="20:00"):
    for wd in range(7):
        student.post("/planning/constraints", {"weekday": wd, "start_time": start, "end_time": end, "kind": "available"})


# --- Corrections ---------------------------------------------------------------------------------


def test_no_endless_reminders_for_a_past_assignment(klass, make_admin, db):
    a = new_assignment(klass, utcnow() + timedelta(days=3))
    admin = make_admin()
    db.get(Assignment, a["id"]).due_at = utcnow() - timedelta(days=2)  # devoir rendu, étapes jamais faites
    db.commit()
    assert admin.post("/admin/reminders").json() == {"preparations": 0, "assignments": 0, "parents": 0}


def test_removed_student_loses_pending_steps_and_reminders(klass, make_admin, db):
    new_assignment(klass, utcnow() + timedelta(days=1))
    s, t = klass["student"], klass["teacher"]
    assert s.get("/preparations").json()
    assert t.delete(f"/classes/{klass['klass']['id']}/members/{s.id}").status_code == 204
    assert s.get("/preparations").json() == []
    assert make_admin().post("/admin/reminders").json()["preparations"] == 0


def test_changing_due_date_removes_sessions_of_deleted_steps(klass, db):
    a = new_assignment(klass, utcnow() + timedelta(days=6))
    s = klass["student"]
    available_every_day(s)
    saved = s.post("/planning/auto", {"dry_run": False}).json()["sessions"]
    assert any(x["prep_id"] for x in saved)
    klass["teacher"].patch(f"/assignments/{a['id']}", {"due_at": (utcnow() + timedelta(days=10)).isoformat()})
    prep_ids = {p["id"] for p in s.get("/preparations").json()}
    sessions = s.get("/planning/sessions").json()
    # aucune séance « préparation » ne reste sans étape (ni aux anciennes heures)
    assert all(x["prep_id"] in prep_ids for x in sessions if x["source"] == "assignment")
    assert not db.scalar(select(StudySession).where(StudySession.source == "assignment", StudySession.prep_id.is_(None)))
    replanned = s.post("/planning/auto", {"dry_run": False}).json()["sessions"]
    linked = [x["prep_id"] for x in s.get("/planning/sessions").json() if x["prep_id"]]
    assert len(linked) == len(set(linked)) and replanned  # pas de doublon


def test_prep_session_never_ends_after_the_hand_in_time(klass):
    due = (utcnow() + timedelta(days=2)).replace(hour=8, minute=0, second=0, microsecond=0)
    new_assignment(klass, due)
    s = klass["student"]
    available_every_day(s)  # 17h-20h : jamais avant 8h le jour J
    res = s.post("/planning/auto", {"dry_run": True}).json()
    for x in res["sessions"]:
        if x["prep_id"]:
            assert datetime.fromisoformat(x["end_at"]) <= due
    # L'étape du jour J (« rappel des consignes ») ne peut pas avoir lieu le jour J avant 8h :
    # elle est avancée à un jour précédent, ou signalée comme non placée — jamais placée après la remise.
    final = next(p for p in s.get("/preparations").json() if p["step_key"] == "final")
    placed = [x for x in res["sessions"] if x["prep_id"] == final["id"]]
    assert (placed and datetime.fromisoformat(placed[0]["start_at"]).date() < due.date()) or any(
        "remise" in u["reason"] and final["title"] == u["title"] for u in res["unplaced"]
    )


def test_exam_answers_cannot_be_obtained_during_an_open_attempt(seeded, make_user):
    student = make_user("student")
    maths = next(x["id"] for x in student.get("/subjects").json() if x["name"] == "Mathématiques")
    exam = student.post("/mock-exams", {"subject_id": maths, "n_questions": 3, "duration_minutes": 20}).json()
    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    ex_id = exam["questions"][0]["exercise_id"]
    r = student.post(f"/exercises/{ex_id}/attempt", {"chosen_index": 0})
    assert r.status_code == 409 and "correct_index" not in r.json()
    assert student.post("/ai/chat", {"message": "La réponse ?", "exercise_id": ex_id}).status_code == 409
    student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": {}})
    assert student.post(f"/exercises/{ex_id}/attempt", {"chosen_index": 0}).status_code == 200


def test_unknown_ids_are_rejected_cleanly(klass):
    a = new_assignment(klass, utcnow() + timedelta(days=4))
    assert klass["teacher"].patch(f"/assignments/{a['id']}", {"course_id": 999999}).status_code == 422
    s = klass["student"]
    assert s.post("/ai/chat", {"message": "Aide", "lesson_id": 999999}).status_code == 404
    assert s.post("/ai/chat", {"message": "Aide", "exercise_id": 999999}).status_code == 404


# --- Un enseignant par matière --------------------------------------------------------------------


def test_teacher_must_choose_one_subject(client, seeded):
    base = {"email": "t@example.com", "password": "motdepasse-solide-1", "full_name": "Kouamé", "role": "teacher"}
    assert client.post("/api/v1/auth/register", json=base).status_code == 422


def test_one_teacher_per_subject_in_a_class(klass, make_user):
    k, owner = klass["klass"], klass["teacher"]
    french = make_user("teacher", subject="francais")
    other_maths = make_user("teacher", subject="maths")
    assert "teacher_code" in k and k["teachers"][0]["subject_name"] == "Mathématiques"
    assert french.post("/classes/join-as-teacher", {"code": k["join_code"]}).status_code == 404  # code élève ≠ code enseignant
    joined = french.post("/classes/join-as-teacher", {"code": k["teacher_code"]})
    assert joined.status_code == 200 and {t["subject_name"] for t in joined.json()["teachers"]} == {"Mathématiques", "Français"}
    r = other_maths.post("/classes/join-as-teacher", {"code": k["teacher_code"]})
    assert r.status_code == 409 and "Un seul enseignant par matière" in r.json()["detail"]
    # le code enseignant n'est jamais montré à l'élève
    assert "teacher_code" not in klass["student"].get("/classes").json()[0]
    # seul le professeur principal gère les élèves ; un collègue peut quitter la classe
    assert french.delete(f"/classes/{k['id']}/members/{klass['student'].id}").status_code == 403
    assert french.delete(f"/classes/{k['id']}/teachers/{french.id}").status_code == 204
    assert owner.delete(f"/classes/{k['id']}/teachers/{owner.id}").status_code == 400


def test_teacher_works_only_in_own_subject(klass, make_user):
    k = klass["klass"]
    french = make_user("teacher", subject="francais")
    french.post("/classes/join-as-teacher", {"code": k["teacher_code"]})
    due = (utcnow() + timedelta(days=5)).isoformat()
    maths_id, french_id = subject_id_for("maths"), subject_id_for("francais")
    assert french.post("/assignments", {"class_id": k["id"], "subject_id": maths_id, "title": "Thalès", "due_at": due}).status_code == 422
    a = french.post("/assignments", {"class_id": k["id"], "title": "Dictée", "due_at": due})
    assert a.status_code == 201 and a.json()["subject_id"] == french_id
    assert french.post("/courses", {"subject_id": maths_id, "level": "3e", "title": "Maths par le prof de français"}).status_code == 403
    assert french.post("/mock-exams", {"subject_id": maths_id, "class_id": k["id"]}).status_code == 422
    # chaque enseignant voit les résultats de sa matière dans la classe, et l'élève est visible des deux
    res = french.get(f"/classes/{k['id']}/results").json()
    assert res["subject"]["name"] == "Français" and res["students"][0]["preps_total"] == len(
        [p for p in klass["student"].get("/preparations").json() if p["assignment_id"] == a.json()["id"]]
    )
    assert french.get(f"/progress?student_id={klass['student'].id}").status_code == 200
    assert {c["id"] for c in french.get("/dashboard/teacher").json()["classes"]} == {k["id"]}


def test_seed_has_one_teacher_per_subject(client, seeded):
    tok = client.post("/api/v1/auth/login", json={"email": "prof.francais@example.com", "password": "Demo12345!"}).json()["access_token"]
    classes = client.get("/api/v1/classes", headers={"Authorization": f"Bearer {tok}"}).json()
    assert {t["subject_name"] for t in classes[0]["teachers"]} == {"Mathématiques", "Français"}


# --- Bibliothèque de documents et RAG ------------------------------------------------------------

CORRIGE = """BEPC 2023 — Mathématiques — Corrigé

Exercice 1 : théorème de Thalès
Les droites (MN) et (BC) sont parallèles. D'après le théorème de Thalès, AM/AB = AN/AC = MN/BC.
On calcule AM/AB = 3/6 = 1/2, donc AC = 2 × AN = 8 cm.

Exercice 2 : équation du premier degré
On résout 3x + 5 = 20 : 3x = 15, donc x = 5.
"""


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    return tmp_path


def upload(admin, content: bytes, filename="bepc-2023-maths-corrige.txt", **fields):
    data = {"title": "BEPC 2023 Maths — corrigé", "kind": "corrige", "subject_id": str(subject_id_for("maths")), "level": "3e", "exam": "BEPC", "year": "2023", **fields}
    return admin.client.post("/api/v1/documents", data=data, files={"file": (filename, io.BytesIO(content))}, headers=admin.headers)


def test_admin_uploads_document_and_it_is_indexed(seeded, make_admin, make_user, storage):
    admin = make_admin()
    r = upload(admin, CORRIGE.encode())
    assert r.status_code == 201, r.text
    doc = admin.get("/documents").json()[0]
    assert doc["status"] == "ready" and doc["chunk_count"] >= 1 and doc["embedding_model"] is None
    hits = admin.post("/documents/search", {"query": "Thalès parallèles AC", "subject_id": subject_id_for("maths")}).json()
    assert hits and hits[0]["title"] == "BEPC 2023 Maths — corrigé" and "Thalès" in hits[0]["content"]
    assert admin.get(f"/documents/{doc['id']}/file").content == CORRIGE.encode()
    # seul l'administrateur gère la bibliothèque
    teacher = make_user("teacher")
    assert upload(teacher, b"x" * 100).status_code == 403
    assert teacher.get("/documents").status_code == 403
    assert admin.delete(f"/documents/{doc['id']}").status_code == 204
    assert admin.get(f"/documents/{doc['id']}/file").status_code == 404
    assert not (storage / "documents").exists()  # rien n'est écrit sur le disque : tout est en base


def test_upload_validation(seeded, make_admin, storage, monkeypatch):
    admin = make_admin()
    assert upload(admin, b"data", filename="photo.exe").status_code == 422
    assert upload(admin, CORRIGE.encode(), kind="inconnu").status_code == 422
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert upload(admin, CORRIGE.encode()).status_code == 413
    monkeypatch.setattr(settings, "max_upload_mb", 25)
    r = upload(admin, b"   ")  # rien d'exploitable : erreur explicite, pas d'indexation
    assert r.status_code == 422 or admin.get(f"/documents?q=bepc").json()[0]["status"] == "error"


def test_exam_and_corrige_are_linked_both_ways(seeded, make_admin, storage):
    admin = make_admin()
    sujet = upload(admin, b"BEPC 2023 Maths sujet. Exercice 1 : Thales dans un triangle ABC.", filename="sujet.txt", title="BEPC 2023 Maths — sujet", kind="examen").json()
    corrige = upload(admin, CORRIGE.encode(), related_id=str(sujet["id"])).json()
    assert corrige["related_id"] == sujet["id"]
    assert next(d for d in admin.get("/documents").json() if d["id"] == sujet["id"])["related_id"] == corrige["id"]


def test_docx_is_supported(seeded, make_admin, storage):
    import docx

    d = docx.Document()
    d.add_paragraph("Leçon : les fonctions affines. Une fonction affine s'écrit f(x) = ax + b.")
    d.add_paragraph("Le coefficient a est le coefficient directeur de la droite représentative.")
    buf = io.BytesIO()
    d.save(buf)
    admin = make_admin()
    upload(admin, buf.getvalue(), filename="fonctions.docx", title="Cours fonctions affines", kind="cours")
    assert admin.get("/documents").json()[0]["status"] == "ready"
    assert admin.post("/documents/search", {"query": "coefficient directeur"}).json()[0]["title"] == "Cours fonctions affines"


def make_pdf(pages: list[str]) -> bytes:
    """PDF texte minimal (police standard), une ligne par page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 50 750 Td ({text}) Tj ET".encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode('latin-1')}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def test_pdf_is_extracted_page_by_page(seeded, make_admin, storage):
    admin = make_admin()
    pdf = make_pdf(["BAC 2022 Physique sujet : mouvement rectiligne uniforme", "Exercice 2 : calcul de la vitesse moyenne v = d / t"])
    upload(admin, pdf, filename="bac-2022-physique.pdf", title="BAC 2022 Physique — sujet", kind="examen", level="Tle", exam="BAC", year="2022")
    doc = admin.get("/documents").json()[0]
    assert doc["status"] == "ready" and doc["page_count"] == 2
    hit = admin.post("/documents/search", {"query": "vitesse moyenne"}).json()[0]
    assert hit["page"] == 2 and "vitesse" in hit["content"]


def test_chunking_keeps_pieces_small_with_overlap():
    text = "\n\n".join(f"Paragraphe {i}. " + "mot " * 60 for i in range(20))
    chunks = chunk_pages([(3, text)])
    assert len(chunks) > 3 and all(len(c) <= 1500 for _, c in chunks) and all(p == 3 for p, _ in chunks)


def test_local_tutor_answers_from_documents_with_sources(seeded, make_admin, make_user, storage):
    upload(make_admin(), CORRIGE.encode())
    student = make_user("student")
    r = student.post("/ai/chat", {"message": "Comment résoudre l'équation 3x + 5 = 20 du BEPC 2023 ?", "mode": "correction"}).json()
    # Cascade : la leçon de la bibliothèque d'abord, le corrigé déposé en complément (mode « correction »).
    titles = [s["title"] for s in r["sources"]]
    assert r["provider"] == "local" and r["sources"][0]["type"] == "lecon" and r["sources"][0]["url"]
    assert "BEPC 2023 Maths — corrigé" in titles
    conv = student.get(f"/ai/conversations/{r['conversation_id']}").json()
    assert conv["messages"][1]["sources"]
    other_level = make_user("student", level="Tle")  # un document de 3e n'est pas servi en Terminale
    assert other_level.post("/ai/chat", {"message": "équation 3x + 5 = 20"}).json()["sources"] == []


# --- Fournisseur d'IA modifiable à chaud ---------------------------------------------------------


def test_admin_switches_ai_provider_at_any_time(seeded, make_admin, make_user, storage, monkeypatch, db):
    import app.services.ai_tutor as tutor_module

    admin, student = make_admin(), make_user("student")
    upload(admin, CORRIGE.encode())
    assert student.get("/admin/ai").status_code == 403
    settings_view = admin.get("/admin/ai").json()
    assert settings_view["chat_provider"] == "local"
    # impossible d'activer un fournisseur sans clé
    body = {"chat_provider": "openai", "chat_model": "un-modele", "daily_limit": 30}
    assert admin.put("/admin/ai", body).status_code == 422
    secret = "sk-test-0123456789abcdef"
    view = admin.put("/admin/ai/keys/openai", {"api_key": secret}).json()
    openai = next(p for p in view["providers"] if p["id"] == "openai")
    assert openai["configured"] and openai["key_hint"] == "…cdef" and secret not in str(view)
    stored = db.get(AppSetting, "ai.key.openai").value
    assert secret not in stored  # chiffrée en base

    calls = []

    def fake_chat(cfg, *, provider, model, system, messages, max_tokens=16000):
        calls.append((provider, model, system))
        return "Réponse générée"

    monkeypatch.setattr(tutor_module, "chat", fake_chat)
    assert admin.put("/admin/ai", body).status_code == 200
    assert student.get("/ai/status").json()["provider"] == "openai"
    r = student.post("/ai/chat", {"message": "Explique la correction de l'exercice sur Thalès", "mode": "correction"}).json()
    assert r["reply"] == "Réponse générée" and r["provider"] == "openai"
    provider, model, system = calls[-1]
    assert (provider, model) == ("openai", "un-modele") and "AC = 2 × AN" in system  # le passage retrouvé est fourni au modèle

    # bascule immédiate vers un autre fournisseur
    admin.put("/admin/ai/keys/mistral", {"api_key": "mistral-key-0123456789"})
    admin.put("/admin/ai", {"chat_provider": "mistral", "chat_model": "mistral-small-latest", "daily_limit": 30})
    student.post("/ai/chat", {"message": "Et l'exercice 2 ?"})
    assert calls[-1][0] == "mistral"

    # panne du fournisseur : repli local, l'élève a quand même une réponse
    def broken(*a, **k):
        raise tutor_module.ProviderError("indisponible")

    monkeypatch.setattr(tutor_module, "chat", broken)
    assert student.post("/ai/chat", {"message": "Thalès ?"}).json()["provider"] == "local"
    # supprimer la clé du fournisseur actif ramène au mode local
    assert admin.delete("/admin/ai/keys/mistral").json()["chat_provider"] == "local"


def test_daily_limit_is_set_by_admin(seeded, make_admin, make_user):
    admin, student = make_admin(), make_user("student")
    admin.put("/admin/ai", {"chat_provider": "local", "daily_limit": 1})
    assert student.post("/ai/chat", {"message": "Bonjour"}).status_code == 200
    assert student.post("/ai/chat", {"message": "Encore"}).status_code == 429


def test_embeddings_are_used_when_configured(seeded, make_admin, storage, monkeypatch):
    import app.services.documents as documents_module
    import app.services.retrieval as retrieval_module

    def fake_embed(cfg, texts, provider=None, model=None):
        vocab = ["thales", "parallele", "equation", "fonction"]
        return [[float(t.lower().replace("è", "e").count(w)) + 0.01 for w in vocab] for t in texts]

    monkeypatch.setattr(documents_module, "embed", fake_embed)
    monkeypatch.setattr(retrieval_module, "embed", fake_embed)
    admin = make_admin()
    admin.put("/admin/ai/keys/openai", {"api_key": "sk-test-0123456789abcdef"})
    r = admin.put("/admin/ai", {"chat_provider": "local", "embedding_provider": "openai", "embedding_model": "text-embedding-3-small", "daily_limit": 30})
    assert r.status_code == 200
    upload(admin, CORRIGE.encode())
    doc = admin.get("/documents").json()[0]
    assert doc["embedding_model"] == "openai:text-embedding-3-small"
    assert admin.post("/documents/search", {"query": "parallèle"}).json()
    # changement de modèle d'embeddings : la réindexation est signalée
    r = admin.put("/admin/ai", {"chat_provider": "local", "embedding_provider": "openai", "embedding_model": "text-embedding-3-large", "daily_limit": 30}).json()
    assert r["reindex_needed"] is True and r["index"]["documents_to_reindex"] == 1
    assert admin.post("/documents/reindex").status_code == 202
    assert admin.get("/admin/ai").json()["index"]["documents_to_reindex"] == 0
