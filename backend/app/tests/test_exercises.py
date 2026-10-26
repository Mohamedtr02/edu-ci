"""Exercices et sous-questions : identifiants stables, couverture par les QCM, vérifications avant publication."""
import json

from app.services.latex_lesson import parse_lesson, public_blocks, stamp_ids
from app.tests.test_library import chapter

HEAD = "\\documentclass{educi}\n\\matiere{Mathématiques}\\niveau{1ère}\\chapitre{Trigonométrie}\n\\lecon{Exercices}\n\\begin{document}\n"
BODY = r"""\begin{exercice}[id=mesure, titre={Mesure principale, et image}, niveau=fixation]
Énoncé commun.
\begin{tikzpicture}\draw (0,0) circle (1);\end{tikzpicture}
\begin{question}[id=a]
Détermine la mesure principale de $\dfrac{149\pi}{3}$.
\reponse{$-\pi/3$}
\begin{qcm}{Quelle est la mesure principale ?}\bonne{$-\pi/3$}\mauvaise{$\pi/3$}\end{qcm}
\end{question}
\begin{question}[id=b]
Place le point image sur le cercle.
\reponse{quatrième quadrant}
\end{question}
\begin{question}[id=c, type=demonstration]
Démontre que deux mesures diffèrent d'un multiple de $2\pi$.
\critere{Utilise la définition d'une mesure}
\end{question}
\correction{On obtient $k=-25$.}
\end{exercice}
\begin{exercice}[titre={Sans identifiant}]
\begin{question}
Calcule $2+2$.
\reponse{5}
\begin{numerique}{Combien font $2+2$ ?}{4}{0}\end{numerique}
\end{question}
\end{exercice}
\begin{qcm}{Question libre}\bonne{a}\mauvaise{b}\end{qcm}
"""
SOURCE = HEAD + BODY + "\\end{document}\n"


def messages(parsed):
    return [w["message"] for w in parsed.warnings]


def test_exercises_subquestions_and_stable_keys():
    parsed = parse_lesson(SOURCE)
    assert [q["key"] for q in parsed.questions] == ["mesure.a", "ex2.a", "q1"]  # la question libre garde q1
    a = parsed.questions[0]
    assert a["exercise"] == "mesure" and a["subquestion"] == "mesure.a"
    ex = [b for b in parsed.blocks if b["type"] == "exercice"]
    assert ex[0]["title"] == "Mesure principale, et image" and ex[0]["level"] == "fixation" and not ex[0]["auto_id"]
    assert [i["type"] for i in ex[0]["items"]] == ["paragraph", "tikz", "sousquestion", "sousquestion", "sousquestion", "correction"]
    # la correction de l'exercice couvre ses QCM ; la figure reste une figure
    assert ex[0]["items"][-1]["questions"] == ["mesure.a"] and len(parsed.figure_sources) == 1
    # couverture : a) QCM, b) aucun, c) auto-évaluation
    cover = {q["uid"]: q["status"] for e in parsed.exercises for q in e["questions"]}
    assert cover == {"mesure.a": "qcm", "mesure.b": "aucun", "mesure.c": "autoeval", "ex2.a": "qcm"}
    msgs = messages(parsed)
    assert any("Exercice 1, question b) : aucune question corrigée automatiquement" in m for m in msgs)
    assert any("Exercice 2, question a) : la réponse numérique (4) ne correspond pas à la réponse attendue (5)" in m for m in msgs)
    assert any("Exercice 2 sans identifiant" in m for m in msgs)
    assert not any("question c)" in m for m in msgs)  # démonstration corrigée par la correction de l'exercice
    assert not any(w["level"] == "error" for w in parsed.warnings)
    # \reponse et \critere ne sont jamais du texte affiché
    text = json.dumps([b for b in parsed.blocks], ensure_ascii=False)
    assert "\\reponse" not in text and "\\critere" not in text


def test_student_never_receives_expected_answers_or_criteria():
    student = json.dumps(public_blocks(parse_lesson(SOURCE).blocks, reveal_answers=False), ensure_ascii=False)
    for secret in ("quatrième quadrant", "Utilise la définition", "k=-25", '"answer"', '"criteria"', '"correct": true'):
        assert secret not in student, secret


def test_answer_checks():
    def check(qcm: str, reponse: str) -> list:
        src = HEAD + f"\\begin{{exercice}}[id=e]\\begin{{question}}[id=a]x\\reponse{{{reponse}}}\n{qcm}\\end{{question}}\\end{{exercice}}\\end{{document}}"
        return [m for m in messages(parse_lesson(src)) if "ne correspond pas" in m]

    assert check(r"\begin{qcm}{Q}\bonne{$\dfrac{\sqrt3}{3}$}\mauvaise{1}\end{qcm}", r"$\frac{\sqrt3}{3}$") == []
    assert check(r"\begin{qcm}{Q}\bonne{0,5}\mauvaise{2}\end{qcm}", "1/2") == []  # même valeur
    assert check(r"\begin{qcm}{Q}\bonne{2}\mauvaise{0,5}\end{qcm}", "1/2")
    assert check(r"\begin{numerique}{Q}{4,5}{0,01}\end{numerique}", "4.505") == []
    assert check(r"\begin{qcm}{Q}\bonne{a}\mauvaise{b}\end{qcm}", "Une longue démonstration rédigée qui ne se compare pas à un choix de QCM.") == []


def test_invalid_or_duplicate_ids_are_errors():
    src = HEAD + "\\begin{exercice}[id=e1]\\end{exercice}\\begin{exercice}[id=e1]\\end{exercice}\\begin{exercice}[id={mauvais id!}]\\end{exercice}\\end{document}"
    errors = [w["message"] for w in parse_lesson(src).warnings if w["level"] == "error"]
    assert any("« e1 » déjà utilisé" in m for m in errors) and any("« mauvais id! » invalide" in m for m in errors)


def test_stamp_ids_fixes_identifiers_once_and_keeps_them():
    src = HEAD + "% \\begin{exercice} dans un commentaire\n" + r"""\begin{exercice}[titre={Premier}]
\begin{question}x \begin{qcm}{Q1}\bonne{a}\mauvaise{b}\end{qcm}\end{question}
\begin{question}[id=b]y \begin{qcm}{Q2}\bonne{a}\mauvaise{b}\end{qcm}\end{question}
\end{exercice}
\begin{exercice}
\begin{question}z \begin{qcm}{Q3}\bonne{a}\mauvaise{b}\end{qcm}\end{question}
\end{exercice}
\end{document}
"""
    stamped, added = stamp_ids(src)
    assert added == 4 and "\\begin{exercice}[id=ex1, titre={Premier}]" in stamped and "\\begin{exercice}[id=ex2]" in stamped
    assert "\\begin{question}[id=a]x" in stamped and "% \\begin{exercice} dans un commentaire" in stamped
    assert stamp_ids(stamped) == (stamped, 0)  # rien à ajouter la deuxième fois
    keys = [q["key"] for q in parse_lesson(stamped).questions]
    assert keys == ["ex1.a", "ex1.b", "ex2.a"]
    assert not any("sans identifiant" in m for m in messages(parse_lesson(stamped)))
    # insérer une sous-question en tête ne change pas les identifiants existants
    inserted = stamped.replace("\\begin{question}[id=a]x", "\\begin{question}w \\begin{qcm}{Q0}\\bonne{a}\\mauvaise{b}\\end{qcm}\\end{question}\n\\begin{question}[id=a]x")
    restamped, added = stamp_ids(inserted)
    assert added == 1
    assert [q["key"] for q in parse_lesson(restamped).questions] == ["ex1.c", "ex1.a", "ex1.b", "ex2.a"]


def test_attempts_stay_attached_when_the_exercise_is_reorganised(seeded, make_admin, make_user, db):
    from app.models import Attempt, Exercise

    admin = make_admin()
    cid = chapter(admin, title="Trigonométrie")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Exercices"}).json()["id"]
    admin.put(f"/lessons/{lid}/draft", {"source": SOURCE})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    rows = {e.latex_key: e for e in db.query(Exercise).filter_by(lesson_id=lid)}
    assert set(rows) == {"mesure.a", "ex2.a", "q1"} and rows["mesure.a"].group_uid == "mesure" and rows["q1"].group_uid is None
    student = make_user("student")
    view = student.get(f"/lessons/{lid}").json()
    assert "quatrième quadrant" not in json.dumps(view, ensure_ascii=False)
    student.post(f"/exercises/{rows['mesure.a'].id}/attempt", {"response": 0})

    # l'auteur insère une sous-question avant a) : la question déjà traitée garde son identité
    reorganised = SOURCE.replace("\\begin{question}[id=a]", "\\begin{question}[id=a0]\nNouvelle question.\n\\reponse{1}\n\\begin{qcm}{Nouvelle ?}\\bonne{1}\\mauvaise{2}\\end{qcm}\n\\end{question}\n\\begin{question}[id=a]")
    admin.put(f"/lessons/{lid}/draft", {"source": reorganised})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    db.expire_all()
    rows = {e.latex_key: e for e in db.query(Exercise).filter_by(lesson_id=lid)}
    attempt = db.query(Attempt).filter_by(student_id=student.id).one()
    assert attempt.exercise_id == rows["mesure.a"].id and not rows["mesure.a"].archived and "mesure.a0" in rows


def test_errors_block_the_version_and_stamp_route(seeded, make_admin, make_user):
    admin = make_admin()
    cid = chapter(admin, title="Erreurs")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Doublons"}).json()["id"]
    admin.put(f"/lessons/{lid}/draft", {"source": HEAD + "\\begin{exercice}[id=e]\\end{exercice}\\begin{exercice}[id=e]\\end{exercice}\\end{document}"})
    r = admin.post(f"/lessons/{lid}/versions", {})
    assert r.status_code == 422 and "déjà utilisé" in r.json()["detail"]
    r = admin.post("/latex/stamp-ids", {"source": SOURCE}).json()
    assert r["added"] == 2 and "\\begin{exercice}[id=ex2, titre={Sans identifiant}]" in r["source"]
    assert make_user("student").post("/latex/stamp-ids", {"source": SOURCE}).status_code == 403
    preview = admin.post("/latex/preview", {"source": SOURCE}).json()
    assert [e["uid"] for e in preview["exercises"]] == ["mesure", "ex2"]
