"""Corrections détaillées placées après les questions : gardées sur le serveur, envoyées après la tentative."""
import json

from app.services.latex_lesson import correction_figures, parse_lesson
from app.tests.test_library import chapter

TRIGO = r"""\documentclass{educi}
\matiere{Mathématiques}
\niveau{1ère C/D}
\chapitre{ANGLES ORIENTÉS ET TRIGONOMÉTRIE}
\lecon{Exercices corrigés}
\providecommand{\correction}[1]{}
\begin{document}
\section{D -- EXERCICES}
\subsection{Exercice 1 -- Mesure principale}
Détermine la mesure principale de $\dfrac{149\pi}{3}$.
\begin{qcm}{Quelle est la mesure principale de $149\pi/3$ ?}
\bonne{$-\pi/3$}\mauvaise{$\pi/3$}\mauvaise{$2\pi/3$}\indice{Retranche $50\pi$.}\end{qcm}
\correction{
On obtient $k=-25$, d'où
\[\boxed{\alpha=-\frac{\pi}{3}}.\]
\begin{center}\begin{tikzpicture}[scale=1.5]
\draw(0,0)circle(1);\node[right]at(.5,-.866){$-\pi/3$};
\end{tikzpicture}\end{center}
}
\subsection{Exercice 3 -- Formules d'addition}
\begin{qcm}{Que vaut $\sin(a-b)$ ?}\bonne{$\sin a\cos b-\cos a\sin b$}\mauvaise{$\sin a\cos b+\cos a\sin b$}\end{qcm}
\begin{qcm}{Que vaut $\cos(a+b)$ ?}\bonne{$\cos a\cos b-\sin a\sin b$}\mauvaise{$\cos a\cos b+\sin a\sin b$}\end{qcm}
\correction{
\[\boxed{\sin(a-b)=\sin a\cos b-\cos a\sin b}\]
\begin{remarque}Formules d'addition à connaître par cœur.\end{remarque}
}
\subsection{Méthode}
\begin{exemple}
Exemple guidé.
\correction{Réponse cachée de l'exemple : 42.}
\end{exemple}
\correction{Rappel général sans question.}
\subsection{Questions complémentaires}
\begin{qcm}{Que vaut $\pi/3-\pi/4$ ?}\bonne{$\pi/12$}\mauvaise{$7\pi/12$}\indice{Réduis au dénominateur $12$.}\end{qcm}
\end{document}
"""
SECRETS = ("k=-25", "boxed", "par cœur")  # corrections liées à des questions


def test_parser_links_corrections_to_the_questions_of_the_exercise():
    parsed = parse_lesson(TRIGO)
    corrections = [b for b in parsed.blocks if b["type"] == "correction"]
    assert [(c["index"], c["questions"]) for c in corrections] == [(1, ["q1"]), (2, ["q2", "q3"]), (4, [])]
    assert [q["key"] for q in parsed.questions] == ["q1", "q2", "q3", "q4"]  # numéros inchangés
    q1, q2, q3, q4 = parsed.questions
    assert q1["shared_correction"] == 1 and "k=-25" in q1["correction"] and "tikzpicture" not in q1["correction"]
    assert q2["shared_correction"] == q3["shared_correction"] == 2 and "par cœur" in q3["correction"]
    assert "shared_correction" not in q4 and q4["correction"] is None
    # rien de la correction ne reste dans le texte de la leçon
    text = " ".join(b.get("content") or b.get("text") or "" for b in parsed.blocks if b["type"] in ("paragraph", "heading", "bloc"))
    assert "\\correction" not in text and "k=-25" not in text and "Réponse cachée" not in text
    # la figure de la correction est une figure, connue comme telle
    assert len(parsed.figure_sources) == 1 and correction_figures(parsed.blocks) == {0: 1}
    assert any("Correction sans question" in w["message"] for w in parsed.warnings)


def publish(admin, source=TRIGO):
    cid = chapter(admin, level="1ere", series=["C", "D"], title="Trigonométrie")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Exercices"}).json()["id"]
    admin.put(f"/lessons/{lid}/draft", {"source": source})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    return lid


def corrections_of(view):
    out = {}

    def walk(blocks):
        for b in blocks:
            if b["type"] == "correction":
                out[b["index"]] = b
            walk(b.get("items") or [])

    walk(view["blocks"])
    return out


def test_student_receives_corrections_only_after_answering(seeded, make_admin, make_user):
    admin = make_admin()
    lid = publish(admin)
    student = make_user("student", level="1ere", serie="C")
    view = student.get(f"/lessons/{lid}").json()
    raw = json.dumps(view, ensure_ascii=False)
    for secret in SECRETS:
        assert secret not in raw, secret  # ni dans les blocs, ni dans les questions
    corr = corrections_of(view)
    assert corr[1] == {"type": "correction", "index": 1, "questions": ["q1"], "locked": True, "line": corr[1]["line"]}
    assert corr[2]["locked"]
    # sans question liée (celle de l'exemple, le rappel) : consultables à la demande, l'éditeur prévient l'auteur
    assert corr[3]["locked"] is False and corr[4]["locked"] is False and "Rappel général" in json.dumps(corr[4], ensure_ascii=False)
    assert all("Réponse cachée" not in b["content"] for b in view["blocks"] if b["type"] == "bloc")  # pas dans le texte de l'exemple

    qs = {b["key"]: b for b in view["blocks"] if b["type"] == "qcm"}
    r = student.post(f"/exercises/{qs['q1']['exercise_id']}/attempt", {"response": 1}).json()  # réponse fausse
    assert r["is_correct"] is False and r["explanation"] == "" and r["correction_unlocked"] == 1
    corr = corrections_of(student.get(f"/lessons/{lid}").json())
    assert corr[1]["locked"] is False and "k=-25" in json.dumps(corr[1]) and corr[2]["locked"]

    # exercice à deux questions : la correction attend les deux réponses
    r = student.post(f"/exercises/{qs['q2']['exercise_id']}/attempt", {"response": 0}).json()
    assert r["explanation"] == "" and r["correction_unlocked"] is None
    assert corrections_of(student.get(f"/lessons/{lid}").json())[2]["locked"]
    r = student.post(f"/exercises/{qs['q3']['exercise_id']}/attempt", {"response": 0}).json()
    assert r["correction_unlocked"] == 2
    assert "par cœur" in json.dumps(corrections_of(student.get(f"/lessons/{lid}").json())[2], ensure_ascii=False)

    # une question sans correction partagée garde son fonctionnement habituel ; les indices restent servis avant
    assert student.get(f"/exercises/{qs['q4']['exercise_id']}/hints?level=1").json()["hints"] == ["Réduis au dénominateur $12$."]
    # l'équipe pédagogique voit tout
    staff = json.dumps(make_user("teacher").get(f"/lessons/{lid}").json(), ensure_ascii=False)
    assert "k=-25" in staff and "Réponse cachée" in staff


def test_correction_figures_are_not_served_before_the_attempt(seeded, make_admin, make_user):
    from app.db.session import SessionLocal
    from app.models import LatexBuild, Lesson, LessonVersion

    admin = make_admin()
    lid = publish(admin)
    with SessionLocal() as s:  # compilation simulée : la figure de la correction existe
        version = s.get(LessonVersion, s.get(Lesson, lid).current_version_id)
        build = s.query(LatexBuild).filter_by(lesson_id=lid, source_hash=version.source_hash).one_or_none() or LatexBuild(lesson_id=lid, source_hash=version.source_hash)
        build.status, build.figures = "ready", ["<svg xmlns='http://www.w3.org/2000/svg'/>"]
        s.add(build)
        s.commit()
        build_id = build.id
    student = make_user("student", level="1ere", serie="C")
    assert student.get(f"/builds/{build_id}/figures/0").status_code == 404
    assert make_user("teacher").get(f"/builds/{build_id}/figures/0").status_code == 200
    q1 = next(b for b in student.get(f"/lessons/{lid}").json()["blocks"] if b.get("key") == "q1")
    student.post(f"/exercises/{q1['exercise_id']}/attempt", {"response": 0})
    assert student.get(f"/builds/{build_id}/figures/0").status_code == 200


def test_exam_answer_key_and_tutor_after_attempt_only(seeded, make_admin, make_user, db):
    """Le corrigé d'une évaluation reprend la correction détaillée ; le tuteur ne la lit pas dans la leçon."""
    from app.models import Exercise, Lesson, LessonVersion
    from app.services.tutor_retrieval import _Candidate, _units

    admin = make_admin()
    lid = publish(admin)
    ex = db.query(Exercise).filter_by(lesson_id=lid, latex_key="q1").one()
    assert "k=-25" in ex.explanation  # corrigés d'évaluations, réponse du tuteur APRÈS la tentative
    lesson = db.get(Lesson, lid)
    units = _units(_Candidate(lesson=lesson, course=None, version=db.get(LessonVersion, lesson.current_version_id), origin="edu-ci", teacher=None))
    assert units and not any("k=-25" in u[2] or "Rappel général" in u[2] for u in units)
