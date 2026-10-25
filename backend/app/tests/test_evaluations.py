"""Phase 4 : évaluations (fenêtre, tentatives, barème, visibilité des notes et corrections, questions figées)."""
from datetime import timedelta

import pytest

from app.core.time import utcnow
from app.models import MockExam
from app.tests.test_bank import SHEET, published_sheet, questions


@pytest.fixture
def setup(seeded, make_admin, make_user):
    admin = make_admin()
    lid = published_sheet(admin)
    teacher, student = make_user("teacher"), make_user("student")
    parent = make_user("parent")
    k = teacher.post("/classes", {"name": "3ème B", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    parent.post("/links", {"student_email": student.user["email"]})
    student.post(f"/links/{student.get('/links').json()[0]['id']}/accept")
    ids = [q["exercise_id"] for q in questions(teacher, lid)]
    return {"admin": admin, "lid": lid, "teacher": teacher, "student": student, "parent": parent, "klass": k, "ids": ids}


def create(w, **settings):
    body = {"subject_id": w["teacher"].get("/auth/me").json()["subject_id"], "class_id": w["klass"]["id"], "exercise_ids": w["ids"][:1], **settings}
    r = w["teacher"].post("/mock-exams", body)
    assert r.status_code == 201, r.text
    return r.json()


def take(w, exam, answer=0):
    a = w["student"].post(f"/mock-exams/{exam['id']}/attempts")
    assert a.status_code == 201, a.text
    return w["student"].post(f"/mock-attempts/{a.json()['attempt_id']}/submit", {"answers": {str(w["ids"][0]): answer}}).json()


def iso(delta_minutes):
    return (utcnow() + timedelta(minutes=delta_minutes)).isoformat()


def test_opening_window_and_hidden_subject(setup, db):
    w = setup
    exam = create(w, kind="interrogation", opens_at=iso(60), closes_at=iso(120))
    assert exam["kind_label"] == "Interrogation" and exam["state"] == "a_venir"
    view = w["student"].get(f"/mock-exams/{exam['id']}").json()
    assert view["questions"] == []  # le sujet n'est pas dévoilé avant l'ouverture
    r = w["student"].post(f"/mock-exams/{exam['id']}/attempts")
    assert r.status_code == 403 and "ouvre le" in r.json()["detail"]
    e = db.get(MockExam, exam["id"])
    e.opens_at, e.closes_at = utcnow() - timedelta(hours=2), utcnow() - timedelta(hours=1)
    db.commit()
    assert w["student"].post(f"/mock-exams/{exam['id']}/attempts").json()["detail"] == "Cette évaluation est fermée."
    assert w["teacher"].post("/mock-exams", {"subject_id": exam["subject_id"], "class_id": w["klass"]["id"], "exercise_ids": w["ids"], "closes_at": iso(-5)}).status_code == 422


def test_attempt_limit_and_unlimited_training(setup):
    w = setup
    exam = create(w, max_attempts=1)
    take(w, exam)
    r = w["student"].post(f"/mock-exams/{exam['id']}/attempts")
    assert r.status_code == 403 and "tentatives" in r.json()["detail"]
    training = create(w, kind="entrainement")
    assert training["max_attempts"] == 0 and training["hints_allowed"] is True
    take(w, training)
    take(w, training)
    listed = next(e for e in w["student"].get("/mock-exams").json() if e["id"] == training["id"])
    assert listed["attempts_used"] == 2 and listed["attempts_left"] is None


def test_deadline_is_capped_by_closing_time(setup):
    w = setup
    exam = create(w, duration_minutes=60, closes_at=iso(10))
    a = w["student"].post(f"/mock-exams/{exam['id']}/attempts").json()
    assert a["deadline"][:16] == iso(10)[:16]  # 10 minutes restantes, pas 60


def test_results_after_close_are_hidden_until_then(setup, db):
    w = setup
    exam = create(w, results_visibility="after_close", closes_at=iso(60))
    review = take(w, exam, answer=0)
    assert review["results_visible"] is False and review["score"] is None and review["corrections_visible"] is False
    assert all("correct_index" not in q and "is_correct" not in q and "explanation" not in q for q in review["questions"])
    assert w["student"].get("/progress").json()["mock_exams"] == []  # ni l'élève ni ses parents
    assert w["parent"].get(f"/progress?student_id={w['student'].id}").json()["mock_exams"] == []
    listed = next(e for e in w["student"].get("/mock-exams").json() if e["id"] == exam["id"])
    assert listed["last_result"]["score"] is None and listed["last_result"]["visible"] is False
    teacher_view = w["teacher"].get(f"/mock-attempts/{review['attempt_id']}").json()
    assert teacher_view["score"] == 1  # l'enseignant voit tout
    e = db.get(MockExam, exam["id"])
    e.closes_at = utcnow() - timedelta(minutes=1)
    db.commit()
    after = w["student"].get(f"/mock-attempts/{review['attempt_id']}").json()
    assert after["score"] == 1 and after["corrections_visible"] is True and after["questions"][0]["correct_index"] == 0


def test_manual_release_notifies_students_and_parents(setup, db):
    from sqlalchemy import select

    from app.models import Notification

    w = setup
    exam = create(w, results_visibility="manual")
    review = take(w, exam)
    assert review["score"] is None
    assert not db.scalar(select(Notification).where(Notification.user_id == w["parent"].id, Notification.title.like("Résultat%")))
    assert w["student"].post(f"/mock-exams/{exam['id']}/release").status_code == 403
    assert w["teacher"].post(f"/mock-exams/{exam['id']}/release").json()["notified"] == 1
    assert w["student"].get(f"/mock-attempts/{review['attempt_id']}").json()["score"] == 1
    assert db.scalar(select(Notification).where(Notification.user_id == w["parent"].id, Notification.title.like("Résultat%")))


def test_corrections_never_shows_score_only(setup):
    w = setup
    exam = create(w, corrections_visibility="never")
    review = take(w, exam, answer=1)
    assert review["score"] == 0 and review["results_visible"] is True and review["corrections_visible"] is False
    assert "correct_index" not in review["questions"][0] and review["to_review"] == []


def test_course_change_does_not_change_past_evaluations(setup):
    """Exigence : une modification de cours ne change pas les anciennes évaluations."""
    w = setup
    exam = create(w)
    review = take(w, exam, answer=0)  # x = 4 : juste
    assert review["score"] == 1
    changed = SHEET.replace(r"\bonne{$x = 4$} \mauvaise{$x = 7$}", r"\mauvaise{$x = 4$} \bonne{$x = 7$}").replace("Résoudre $2x + 3 = 11$", "Résoudre $2x + 3 = 17$")
    w["admin"].put(f"/lessons/{w['lid']}/draft", {"source": changed})
    assert w["admin"].post(f"/lessons/{w['lid']}/validate", {}).status_code == 200
    again = w["student"].get(f"/mock-attempts/{review['attempt_id']}").json()
    assert again["score"] == 1 and again["questions"][0]["question"] == "Résoudre $2x + 3 = 11$" and again["questions"][0]["correct_index"] == 0
    exam_view = w["teacher"].get(f"/mock-exams/{exam['id']}").json()
    assert exam_view["questions"][0]["question"] == "Résoudre $2x + 3 = 11$"
    results = w["teacher"].get(f"/mock-exams/{exam['id']}/results").json()
    assert results["per_question"][0]["success_rate"] == 1.0


def test_points_scale_until_first_submission(setup):
    w = setup
    exam = create(w, exercise_ids=w["ids"][:2])
    first, second = (str(i) for i in w["ids"][:2])
    r = w["teacher"].put(f"/mock-exams/{exam['id']}/points", {"points": {first: 4, second: 1.5}})
    assert r.status_code == 200 and r.json()["max_score"] == 5.5
    a = w["student"].post(f"/mock-exams/{exam['id']}/attempts").json()
    review = w["student"].post(f"/mock-attempts/{a['attempt_id']}/submit", {"answers": {first: 0, second: [0]}}).json()
    assert review["score"] == 4.75 and review["max_score"] == 5.5  # 4 + 1,5 × 0,5 (QCM multiple partiel)
    assert w["teacher"].put(f"/mock-exams/{exam['id']}/points", {"points": {first: 1}}).status_code == 409


def test_hints_only_during_training(setup):
    w = setup
    exam = create(w, kind="examen_blanc")
    w["student"].post(f"/mock-exams/{exam['id']}/attempts")
    assert w["student"].get(f"/exercises/{w['ids'][0]}/hints?level=1").status_code == 409
    other = setup  # même élève : on rend la copie puis on lance un entraînement
    attempt = w["student"].post(f"/mock-exams/{exam['id']}/attempts").json()
    w["student"].post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": {}})
    training = create(other, kind="entrainement")
    w["student"].post(f"/mock-exams/{training['id']}/attempts")
    assert w["student"].get(f"/exercises/{w['ids'][0]}/hints?level=1").status_code == 200
    # mais la correction directe de la question reste bloquée pendant l'évaluation
    assert w["student"].post(f"/exercises/{w['ids'][0]}/attempt", {"response": 0}).status_code == 409


def test_settings_are_editable_by_the_creator_only(setup, make_user):
    w = setup
    exam = create(w)
    r = w["teacher"].patch(f"/mock-exams/{exam['id']}", {"closes_at": iso(30), "max_attempts": 3, "results_visibility": "manual", "title": "Interro n°2"})
    assert r.status_code == 200 and r.json()["max_attempts"] == 3 and r.json()["title"] == "Interro n°2"
    assert w["teacher"].patch(f"/mock-exams/{exam['id']}", {"opens_at": iso(60)}).status_code == 422  # ouverture après fermeture
    assert make_user("teacher").patch(f"/mock-exams/{exam['id']}", {"max_attempts": 9}).status_code == 404
    assert w["student"].patch(f"/mock-exams/{exam['id']}", {"max_attempts": 9}).status_code == 403


def test_teacher_can_evaluate_with_questions_of_own_lessons(setup):
    from app.tests.test_library import LESSON

    w = setup
    copy_id = w["teacher"].post(f"/lessons/{w['lid']}/copy").json()["id"]
    w["teacher"].put(f"/lessons/{copy_id}/draft", {"source": LESSON})
    w["teacher"].post(f"/classes/{w['klass']['id']}/publications", {"lesson_id": copy_id})
    own = [b["exercise_id"] for b in w["teacher"].get(f"/lessons/{copy_id}").json()["blocks"] if b.get("exercise_id")]
    exam = create(w, exercise_ids=own)
    assert exam["question_count"] == len(own) > 0
