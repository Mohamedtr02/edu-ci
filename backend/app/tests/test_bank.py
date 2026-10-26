"""Phase 2 : types de questions et correction automatique, banque d'exercices, indices progressifs."""
from types import SimpleNamespace

import pytest

from app.services.grading import grade, parse_number
from app.tests.test_library import chapter

SHEET = r"""\documentclass{educi}
\matiere{Mathématiques}\niveau{3e}\chapitre{Calcul}
\lecon{Fiche d'exercices}
\begin{document}
\begin{qcm}[fixe]{Résoudre $2x + 3 = 11$}
  \bonne{$x = 4$} \mauvaise{$x = 7$} \mauvaise{$x = 8$}
  \indice{Isole le terme en $x$.}
\end{qcm}
\begin{qcm}[partiel, difficulte=2, fixe]{Quels nombres sont pairs ?}
  \bonne{2} \bonne{4} \mauvaise{3} \mauvaise{5}
\end{qcm}
\begin{vraifaux}{Tout carré est un rectangle.}{vrai}
  \correction{Un carré a quatre angles droits.}
\end{vraifaux}
\begin{numerique}[unite=cm]{Calculer $AC$.}{4,5}{0,01}
\end{numerique}
\begin{courte}{Capitale politique de la Côte d'Ivoire ?}{Yamoussoukro}
\end{courte}
\end{document}
"""


def ex(kind, choices=None, correct_index=None, answer=None):
    return SimpleNamespace(kind=kind, choices=choices or [], correct_index=correct_index, answer=answer)


# --- Correction déterministe -----------------------------------------------------------------------------


def test_grading_of_every_question_type():
    assert grade(ex("qcm", ["a", "b"], 1), 1).is_correct and not grade(ex("qcm", ["a", "b"], 1), 0).is_correct
    assert not grade(ex("qcm", ["a", "b"], 1), 5).valid and not grade(ex("qcm", ["a", "b"], 1), True).valid
    multi = ex("qcm_multi", ["2", "4", "3", "5"], answer={"correct": [0, 1], "scoring": "tout_ou_rien"})
    assert grade(multi, [1, 0]).score == 1 and grade(multi, [0]).score == 0
    partial = ex("qcm_multi", ["2", "4", "3", "5"], answer={"correct": [0, 1], "scoring": "partiel"})
    assert grade(partial, [0]).score == 0.5 and grade(partial, [0, 2]).score == 0 and grade(partial, [0, 1]).is_correct
    assert grade(partial, [0, 1, 2]).score == 0.5 and not grade(partial, [0, 1, 2]).is_correct  # une mauvaise cochée en trop
    num = ex("numerique", answer={"value": "4.5", "tolerance": "0.01"})
    assert grade(num, "4,5").is_correct and grade(num, "4.509").is_correct and grade(num, "9/2").is_correct
    assert not grade(num, "4.52").is_correct and not grade(num, "quatre").valid
    short = ex("courte", answer={"accepted": ["Yamoussoukro", "Yakro"]})
    assert grade(short, "  yamoussoukro. ").is_correct and grade(short, "YAKRO").is_correct and not grade(short, "Abidjan").is_correct
    assert parse_number("1 000,5") == 1000.5


# --- Questions des leçons LaTeX -------------------------------------------------------------------------------


def published_sheet(admin, source=SHEET):
    cid = chapter(admin, title="Calcul")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Fiche"}).json()["id"]
    admin.put(f"/lessons/{lid}/draft", {"source": source})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    return lid


def questions(actor, lid):
    return [b for b in actor.get(f"/lessons/{lid}").json()["blocks"] if b["type"] in ("qcm", "vraifaux", "numerique", "courte")]


def test_all_question_types_are_answered_and_corrected_by_the_server(seeded, make_admin, make_user):
    lid = published_sheet(make_admin())
    student = make_user("student")
    qs = questions(student, lid)
    assert [q["type"] for q in qs] == ["qcm", "qcm", "vraifaux", "numerique", "courte"]
    assert all(q.get("exercise_id") for q in qs)  # toutes deviennent des exercices
    assert qs[1]["multi"] is True and "scoring" not in qs[1] and "answer" not in qs[3] and "accepted" not in qs[4]
    attempt = lambda q, r: student.post(f"/exercises/{q['exercise_id']}/attempt", {"response": r}).json()
    assert attempt(qs[0], 0)["is_correct"] is True
    r = attempt(qs[1], [0])
    assert r["score"] == 0.5 and r["is_correct"] is False and r["correct_indexes"] == [0, 1]
    r = attempt(qs[2], 0)
    assert r["is_correct"] is True and "angles droits" in r["explanation"]
    r = attempt(qs[3], "4,5")
    assert r["is_correct"] is True and r["unit"] == "cm"
    assert attempt(qs[4], "yamoussoukro")["is_correct"] is True
    assert student.post(f"/exercises/{qs[3]['exercise_id']}/attempt", {"response": "beaucoup"}).status_code == 422


def test_mock_exam_with_mixed_question_types_and_partial_scoring(seeded, make_admin, make_user):
    admin = make_admin()
    lid = published_sheet(admin)
    teacher, student = make_user("teacher"), make_user("student")
    k = teacher.post("/classes", {"name": "3ème B", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    ids = [q["exercise_id"] for q in questions(teacher, lid)]
    exam = teacher.post("/mock-exams", {"subject_id": teacher.get("/auth/me").json()["subject_id"], "class_id": k["id"], "exercise_ids": ids}).json()
    assert exam["question_count"] == 5 and {q["kind"] for q in exam["questions"]} == {"qcm", "qcm_multi", "vrai_faux", "numerique", "courte"}
    view = student.get(f"/mock-exams/{exam['id']}").json()
    assert all("correct_index" not in q and "value" not in q and "accepted" not in q for q in view["questions"])
    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    by_kind = {q["kind"]: str(q["exercise_id"]) for q in view["questions"]}
    answers = {by_kind["qcm"]: 0, by_kind["qcm_multi"]: [0], by_kind["vrai_faux"]: 1, by_kind["numerique"]: "4.5", by_kind["courte"]: "Yamoussoukro"}
    review = student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers}).json()
    assert review["score"] == 3.5 and review["max_score"] == 5  # qcm 1 + multi 0,5 + vrai/faux 0 + numérique 1 + courte 1
    multi = next(q for q in review["questions"] if q["kind"] == "qcm_multi")
    assert multi["score"] == 0.5 and multi["correct_indexes"] == [0, 1]
    results = teacher.get(f"/mock-exams/{exam['id']}/results").json()
    assert results["students"][0]["score"] == 3.5


# --- Indices ------------------------------------------------------------------------------------------------------


@pytest.fixture
def no_ai(monkeypatch):
    """Tout appel à l'IA fait échouer le test : les indices validés doivent être servis depuis la base."""
    import app.services.ai_tutor as tutor_module
    import app.services.hints as hints_module

    def forbidden(*a, **k):
        raise AssertionError("appel à l'IA interdit ici")

    monkeypatch.setattr(hints_module, "chat", forbidden)
    monkeypatch.setattr(tutor_module, "chat", forbidden)


def test_stored_hints_are_served_progressively_without_ai(seeded, make_admin, make_user, no_ai, db):
    from app.models import HintUse

    lid = published_sheet(make_admin())
    student = make_user("student")
    q = questions(student, lid)[0]
    assert "hints" not in q and q["hint_count"] if "hint_count" in q else True
    r1 = student.get(f"/exercises/{q['exercise_id']}/hints?level=1").json()
    assert r1 == {"hints": ["Isole le terme en $x$."], "available": 1}
    assert db.query(HintUse).filter_by(student_id=student.id, exercise_id=q["exercise_id"], level=1).count() == 1
    student.get(f"/exercises/{q['exercise_id']}/hints?level=1")
    assert db.query(HintUse).filter_by(student_id=student.id).count() == 1  # pas de double comptage
    assert student.get("/progress").json()["hints_used"] == 1
    # sans indice validé : rien n'est servi (et l'IA n'est pas appelée)
    multi = questions(student, lid)[1]
    assert student.get(f"/exercises/{multi['exercise_id']}/hints?level=3").json() == {"hints": [], "available": 0}


def fake_ai(monkeypatch, payload='{"indices": ["Rappelle-toi ce qu\'est un nombre pair.", "Teste la division par 2.", "2 est divisible par 2 ; essaie les autres."]}'):
    import app.services.hints as hints_module

    calls = []

    def fake_chat(cfg, *, provider, model, system, messages, max_tokens=16000):
        calls.append(messages[0]["content"])
        return payload

    monkeypatch.setattr(hints_module, "chat", fake_chat)
    return calls


def enable_ai(admin):
    admin.put("/admin/ai/keys/openai", {"api_key": "sk-test-0123456789abcdef"})
    admin.put("/admin/ai", {"chat_provider": "openai", "chat_model": "modele-test", "daily_limit": 30})


def test_hints_are_generated_once_validated_then_served(seeded, make_admin, make_user, monkeypatch):
    admin = make_admin()
    lid = published_sheet(admin)
    multi = questions(admin, lid)[1]
    assert admin.post(f"/exercises/{multi['exercise_id']}/hints/generate").status_code == 502  # pas de fournisseur actif
    enable_ai(admin)
    calls = fake_ai(monkeypatch)
    r = admin.post(f"/exercises/{multi['exercise_id']}/hints/generate").json()
    assert r["hints_status"] == "draft" and len(r["hint_drafts"]) == 3 and "Bonne réponse" in calls[0] and "2 ; 4" in calls[0]
    student = make_user("student")
    assert student.get(f"/exercises/{multi['exercise_id']}/hints?level=3").json()["hints"] == []  # brouillon : pas servi
    edited = [d["text"] for d in r["hint_drafts"]]
    edited[0] = "Un nombre pair se termine par 0, 2, 4, 6 ou 8."
    v = admin.put(f"/exercises/{multi['exercise_id']}/hints", {"hints": edited}).json()
    assert v["hints_status"] == "validated"
    served = student.get(f"/exercises/{multi['exercise_id']}/hints?level=3").json()
    assert served["hints"][0].startswith("Un nombre pair se termine") and served["available"] == 3
    assert len(calls) == 1  # une seule génération, quel que soit le nombre d'élèves


def test_leaked_answer_is_flagged(seeded, make_admin, monkeypatch):
    admin = make_admin()
    lid = published_sheet(admin)
    enable_ai(admin)
    num = questions(admin, lid)[3]
    fake_ai(monkeypatch, '{"indices": ["La réponse est 4,5 cm.", "Utilise Thalès.", "Calcule le rapport."]}')
    drafts = admin.post(f"/exercises/{num['exercise_id']}/hints/generate").json()["hint_drafts"]
    assert drafts[0]["flag"] and drafts[1]["flag"] is None


def test_teacher_cannot_manage_hints_of_library_exercises(seeded, make_admin, make_user):
    lid = published_sheet(make_admin())
    teacher = make_user("teacher")
    eid = questions(teacher, lid)[1]["exercise_id"]
    assert teacher.put(f"/exercises/{eid}/hints", {"hints": ["x"]}).status_code == 403
    assert teacher.post(f"/exercises/{eid}/hints/generate").status_code == 403


def test_batch_generation_skips_validated_hints(seeded, make_admin, monkeypatch):
    admin = make_admin()
    lid = published_sheet(admin)
    enable_ai(admin)
    calls = fake_ai(monkeypatch)
    ids = [q["exercise_id"] for q in questions(admin, lid)]
    r = admin.post("/bank/hints/generate", {"exercise_ids": ids}).json()
    assert r == {"queued": 4, "skipped": 1}  # le premier QCM a déjà un indice écrit dans le LaTeX
    assert len(calls) == 4
    drafts = admin.get("/bank/exercises?hints_status=draft").json()
    assert len(drafts) == 4


def test_changed_question_puts_validated_hints_back_to_review(seeded, make_admin, make_user, monkeypatch):
    admin = make_admin()
    lid = published_sheet(admin)
    eid = questions(admin, lid)[1]["exercise_id"]
    admin.put(f"/exercises/{eid}/hints", {"hints": ["Pense à la division par 2."]})
    admin.put(f"/lessons/{lid}/draft", {"source": SHEET.replace("Quels nombres sont pairs ?", "Quels nombres sont impairs ?")})
    admin.post(f"/lessons/{lid}/validate", {})
    item = next(e for e in admin.get("/bank/exercises").json() if e["id"] == eid)
    assert item["hints_status"] == "to_review"
    assert make_user("student").get(f"/exercises/{eid}/hints?level=1").json()["hints"] == []


def test_no_hint_during_an_open_mock_exam(seeded, make_admin, make_user):
    lid = published_sheet(make_admin())
    student = make_user("student")
    q = questions(student, lid)[0]
    teacher = make_user("teacher")
    k = teacher.post("/classes", {"name": "3ème C", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    exam = teacher.post("/mock-exams", {"subject_id": teacher.get("/auth/me").json()["subject_id"], "class_id": k["id"], "exercise_ids": [q["exercise_id"]]}).json()
    student.post(f"/mock-exams/{exam['id']}/attempts")
    assert student.get(f"/exercises/{q['exercise_id']}/hints?level=1").status_code == 409


def test_bank_is_limited_to_the_teacher_subject(seeded, make_admin, make_user):
    admin = make_admin()
    published_sheet(admin)
    french = make_user("teacher", subject="francais")
    maths = make_user("teacher")
    assert all(i["subject_name"] == "Français" for i in french.get("/bank/exercises").json())
    items = maths.get("/bank/exercises?kind=numerique").json()
    assert items and all(i["kind"] == "numerique" for i in items) and items[0]["solution"]["value"] == "4.5"
    assert make_user("student").get("/bank/exercises").status_code == 403
