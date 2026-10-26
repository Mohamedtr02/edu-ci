"""Partie 2 : démonstration à étapes, auto-évaluation guidée, évaluations par exercice entier."""
import json
from types import SimpleNamespace

from app.services.ai_tutor import TutorRequest, build_system
from app.services.grading import grade, presented_choices, solution
from app.services.latex_lesson import parse_lesson, public_blocks, shuffled_order
from app.tests.test_bank import published_sheet
from app.tests.test_exercises import HEAD

STEPS = ["Soit $n$ un entier pair : $n = 2k$.", "Alors $n^2 = 4k^2$.", "Donc $n^2 = 2(2k^2)$ est pair."]
LESSON = HEAD + r"""\begin{exercice}[id=parite, titre={Carré d'un nombre pair}]
Énoncé commun : on étudie la parité de $n^2$.
\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}
\begin{question}[id=a]
Pour $n = 6$, que vaut $n^2$ ?
\reponse{36}
\begin{numerique}{Calcule $6^2$.}{36}{0}\end{numerique}
\end{question}
\begin{question}[id=b]
Remets la démonstration dans l'ordre.
\begin{etapes}{Démontre que le carré d'un nombre pair est pair.}
\etape{Soit $n$ un entier pair : $n = 2k$.}
\etape{Alors $n^2 = 4k^2$.}
\etape{Donc $n^2 = 2(2k^2)$ est pair.}
\indice{Commence par écrire $n$ avec $k$.}
\end{etapes}
\end{question}
\begin{question}[id=c, type=demonstration]
Démontre que le carré d'un nombre impair est impair.
\reponse{$n = 2k+1$ donc $n^2 = 2(2k^2+2k)+1$.}
\critere{Écrit $n = 2k+1$}
\critere{Développe $(2k+1)^2$}
\critere{Conclut sur la forme $2m+1$}
\end{question}
\correction{Correction détaillée de l'exercice.}
\end{exercice}
\end{document}
"""


def test_steps_are_shuffled_for_students_and_graded_without_ai():
    parsed = parse_lesson(LESSON)
    q = next(b for b in parsed.questions if b["type"] == "etapes")
    assert q["key"] == "parite.b" and q["steps"] == STEPS
    assert q["display"] == shuffled_order("parite.b", 3) == parse_lesson(LESSON).questions[1]["display"]  # stable
    assert q["display"] != [0, 1, 2]
    student = json.dumps(public_blocks(parsed.blocks, reveal_answers=False), ensure_ascii=False)
    assert '"steps"' not in student and '"display"' not in student
    shown = next(b for b in public_blocks(parsed.blocks, False)[0]["items"] if b["type"] == "sousquestion" and b["uid"] == "parite.b")["items"][-1]
    assert [c["text"] for c in shown["choices"]] == [STEPS[i] for i in q["display"]]

    ex = SimpleNamespace(kind="ordre", question="Remets dans l'ordre.", choices=STEPS, answer={"display": q["display"]}, correct_index=None, explanation="")
    right = [q["display"].index(i) for i in range(3)]  # positions présentées, dans le bon ordre
    assert solution(ex) == {"correct_order": right} and presented_choices(ex) == [STEPS[i] for i in q["display"]]
    assert grade(ex, right).is_correct and grade(ex, right).score == 1
    wrong = [right[1], right[0], right[2]]
    assert not grade(ex, wrong).is_correct and grade(ex, wrong).score == round(1 / 3, 4)
    assert not grade(ex, [0, 0, 1]).valid and not grade(ex, "0,1,2").valid and not grade(ex, [True, 0, 1]).valid
    # le tuteur ne reçoit pas les étapes dans le bon ordre avant la tentative
    req = TutorRequest(history=[], message="aide", lesson=None, exercise=ex, exercise_attempted=False, level="3e")
    assert str([STEPS[i] for i in q["display"]]) in build_system(req) and str(STEPS) not in build_system(req)


def publish(admin):
    return published_sheet(admin, source=LESSON)


def lesson_blocks(actor, lid):
    out = {}

    def walk(blocks):
        for b in blocks:
            out[b.get("uid") or b.get("key") or f"{b['type']}{len(out)}"] = b
            walk(b.get("items") or [])

    walk(actor.get(f"/lessons/{lid}").json()["blocks"])
    return out


def test_ordering_question_in_a_lesson(seeded, make_admin, make_user):
    admin = make_admin()
    lid = publish(admin)
    student = make_user("student")
    q = lesson_blocks(student, lid)["parite.b"]
    assert q["type"] == "etapes" and "steps" not in q and len(q["choices"]) == 3
    display = shuffled_order("parite.b", 3)
    right = [display.index(i) for i in range(3)]
    r = student.post(f"/exercises/{q['exercise_id']}/attempt", {"response": right}).json()
    assert r["is_correct"] is True and r["correct_order"] == right and r["kind"] == "ordre"
    assert student.post(f"/exercises/{q['exercise_id']}/attempt", {"response": [0, 1]}).status_code == 422


def test_guided_self_assessment(seeded, make_admin, make_user, db):
    from app.models import SelfAssessment

    admin = make_admin()
    lid = publish(admin)
    student = make_user("student")
    sq = lesson_blocks(student, lid)["parite.c"]
    assert sq["self_check"] == {"revealed": False, "total": 3}
    assert "criteria" not in sq and "answer" not in sq and "Développe" not in json.dumps(sq, ensure_ascii=False)
    path = f"/lessons/{lid}/self-check/parite.c"
    assert student.put(path, {"checked": [0]}).status_code == 409  # d'abord rédiger, puis révéler
    r = student.post(f"{path}/reveal").json()
    assert r["revealed"] and r["criteria"][1] == "Développe $(2k+1)^2$" and "2k+1" in r["answer"] and r["checked"] is None
    assert student.put(path, {"checked": [5]}).status_code == 422
    r = student.put(path, {"checked": [2, 0, 0]}).json()
    assert r["checked"] == [0, 2] and r["submitted"] and r["total"] == 3
    sq = lesson_blocks(student, lid)["parite.c"]
    assert sq["self_check"]["checked"] == [0, 2] and sq["self_check"]["criteria"]  # retrouvée au rechargement
    assert db.query(SelfAssessment).filter_by(student_id=student.id, uid="parite.c").one().submitted_at is not None
    # pas pour une sous-question à QCM, ni pour un enseignant
    assert student.post(f"/lessons/{lid}/self-check/parite.a/reveal").status_code == 404
    assert make_user("teacher").post(f"{path}/reveal").status_code == 403


QCMS = HEAD + "\n".join(
    rf"\begin{{qcm}}{{Question {i}}}\bonne{{juste {i}}}\mauvaise{{faux {i}a}}\mauvaise{{faux {i}b}}\mauvaise{{faux {i}c}}\end{{qcm}}" for i in range(1, 13)
) + "\n\\begin{qcm}[fixe]{Ordre gardé}\\bonne{1}\\mauvaise{2}\\mauvaise{3}\\end{qcm}\n\\end{document}\n"


def test_qcm_choices_are_shuffled_so_the_answer_is_not_always_a():
    from app.services.latex_lesson import shuffle_qcm_source, shuffle_stored_blocks

    parsed = parse_lesson(QCMS)
    qcms = parsed.questions
    positions = [next(k for k, c in enumerate(q["choices"]) if c["correct"]) for q in qcms[:12]]
    assert len(set(positions)) >= 3  # la bonne réponse change de place d'une question à l'autre
    assert parse_lesson(QCMS).questions[0]["choices"] == qcms[0]["choices"]  # toujours le même ordre
    assert [c["text"] for c in qcms[12]["choices"]] == ["1", "2", "3"]  # option fixe
    # l'élève ne reçoit ni l'ordre du source ni la bonne réponse
    student = json.dumps(public_blocks(parsed.blocks, reveal_answers=False))
    assert '"order"' not in student and '"correct"' not in student
    # PDF : mêmes lettres que sur la plateforme
    pdf_src = shuffle_qcm_source(QCMS)
    first = pdf_src.index(r"\begin{qcm}{Question 1}")
    shown = [c["text"] for c in qcms[0]["choices"]]
    order_in_pdf = sorted(shown, key=lambda t: pdf_src.index("{" + t + "}", first))
    assert order_in_pdf == shown and r"\begin{qcm}[fixe]{Ordre gardé}\bonne{1}\mauvaise{2}" in pdf_src
    # anciennes versions enregistrées : même mélange, une seule fois
    old = parse_lesson(QCMS.replace(r"\begin{qcm}{", r"\begin{qcm}[fixe]{")).blocks
    for b in old:
        if b["type"] == "qcm" and b["statement"].startswith("Question"):
            b.pop("fixed")
    assert shuffle_stored_blocks(old) and old[0]["choices"] == qcms[0]["choices"] and not shuffle_stored_blocks(old)


def test_teacher_sees_self_assessments_by_criterion_and_by_student(seeded, make_admin, make_user):
    admin = make_admin()
    lid = publish(admin)
    teacher = make_user("teacher")  # maths
    k = teacher.post("/classes", {"name": "3e B", "level": "3e"}).json()
    alice, bob, chloe = (make_user("student", name=n) for n in ("Alice", "Bob", "Chloé"))
    for s in (alice, bob, chloe):
        s.post("/classes/join", {"code": k["join_code"]})
    path = f"/lessons/{lid}/self-check/parite.c"
    for s, checked in ((alice, [0, 1, 2]), (bob, [0])):
        s.post(f"{path}/reveal")
        s.put(path, {"checked": checked})
    chloe.post(f"{path}/reveal")  # réponse vue, pas encore évaluée
    demos = teacher.get(f"/classes/{k['id']}/self-assessments").json()["demonstrations"]
    assert len(demos) == 1
    d = demos[0]
    assert d["uid"] == "parite.c" and d["label"] == "c" and d["exercise"]["title"] == "Carré d'un nombre pair"
    assert [(c["count"], c["percent"]) for c in d["criteria"]] == [(2, 100), (1, 50), (1, 50)]
    assert d["submitted"] == 2 and d["revealed"] == 3 and d["not_started"] == []
    detail = {s["full_name"]: s for s in d["students"]}
    assert detail["Alice"]["checked"] == [0, 1, 2] and detail["Chloé"]["submitted_at"] is None
    # un collègue d'une autre matière ne voit pas les démonstrations de maths ; un élève n'y a pas accès
    french = make_user("teacher", subject="francais")
    french.post("/classes/join-as-teacher", {"code": teacher.get(f"/classes/{k['id']}").json()["teacher_code"]})
    assert french.get(f"/classes/{k['id']}/self-assessments").json()["demonstrations"] == []
    assert alice.get(f"/classes/{k['id']}/self-assessments").status_code == 403
    assert make_user("teacher").get(f"/classes/{k['id']}/self-assessments").status_code in (403, 404)
    # l'élève (et ses parents) retrouvent leur auto-évaluation dans le suivi
    checks = bob.get("/progress").json()["self_checks"]
    assert checks == [{**checks[0], "lesson_title": checks[0]["lesson_title"], "label": "c", "checked": 1, "total": 3}]


def test_evaluation_by_whole_exercise_keeps_statement_and_figures(seeded, make_admin, make_user, db):
    from app.models import Exercise, MockExam
    from app.services.exam_pdf import exam_latex

    admin = make_admin()
    lid = publish(admin)
    teacher, student = make_user("teacher"), make_user("student")
    k = teacher.post("/classes", {"name": "3e A", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    bank = teacher.get("/bank/exercises").json()
    items = bank["items"] if isinstance(bank, dict) else bank
    group = [e for e in items if e["group_uid"] == "parite"]
    assert {e["uid"] for e in group} == {"parite.a", "parite.b"}
    ids = [e["id"] for e in reversed(group)]  # sélection dans le désordre : l'évaluation suit l'ordre de la leçon
    exam = teacher.post("/mock-exams", {"subject_id": teacher.get("/auth/me").json()["subject_id"], "class_id": k["id"], "exercise_ids": ids}).json()
    view = student.get(f"/mock-exams/{exam['id']}").json()
    keys = [db.get(Exercise, q["exercise_id"]).latex_key for q in view["questions"]]
    assert keys == ["parite.a", "parite.b"]
    ctx = view["questions"][0]["context"]
    assert ctx["exercise"]["title"] == "Carré d'un nombre pair" and ctx["subquestion"]["label"] == "a"
    assert [b["type"] for b in ctx["statement"]] == ["paragraph", "tikz"] and "Énoncé commun" in ctx["statement"][0]["content"]
    raw = json.dumps(view, ensure_ascii=False)
    for secret in ("Correction détaillée", "\\reponse", "criteria", '"steps"', "Conclut sur la forme"):
        assert secret not in raw, secret
    assert view["questions"][1]["choices"] == [STEPS[i] for i in shuffled_order("parite.b", 3)]  # ordre mélangé
    # copie corrigée : la démonstration à étapes est notée sans IA
    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    display = shuffled_order("parite.b", 3)
    answers = {str(view["questions"][0]["exercise_id"]): "36", str(view["questions"][1]["exercise_id"]): [display.index(i) for i in range(3)]}
    review = student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers}).json()
    assert review["score"] == review["max_score"] == 2 and review["questions"][1]["context"]["subquestion"]["label"] == "b"
    # version papier : l'énoncé commun une seule fois, puis a) et b)
    sujet, _ = exam_latex(db, db.get(MockExam, exam["id"]), "sujet")
    assert sujet.count("Énoncé commun") == 1 and "\\textbf{a)}" in sujet and "\\textbf{b)}" in sujet and "tikzpicture" in sujet
    assert "Numérote les étapes" in sujet and "Correction détaillée" not in sujet
    corrige, _ = exam_latex(db, db.get(MockExam, exam["id"]), "corrige")
    assert " $\\to$ ".join(STEPS) in corrige
