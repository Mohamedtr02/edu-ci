from sqlalchemy import select

from app.core.config import settings
from app.models import Course, Exercise, Notification, Subject


def maths_exercises(db):
    return list(
        db.scalars(
            select(Exercise)
            .join(Course, Course.id == Exercise.course_id)
            .join(Subject, Subject.id == Course.subject_id)
            .where(Subject.code == "maths")
            .order_by(Exercise.id)
        )
    )


def thales_lesson(actor):
    courses = actor.get("/courses?level=3e").json()
    course = next(c for c in courses if c["title"] == "Le théorème de Thalès")
    detail = actor.get(f"/courses/{course['id']}").json()
    return actor.get(f"/lessons/{detail['lessons'][0]['id']}").json()


def test_health(client, db):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    assert client.get("/api/v1/health/db").json()["database"] == "connected"


def test_answers_are_hidden_until_attempt(seeded, make_user):
    student, teacher = make_user("student"), make_user("teacher")
    lesson = thales_lesson(student)
    assert lesson["exercises"], "la leçon doit contenir des exercices"
    for e in lesson["exercises"]:
        assert "correct_index" not in e and "explanation" not in e and "hints" not in e
    staff_view = thales_lesson(teacher)
    assert "correct_index" in staff_view["exercises"][0]

    ex = lesson["exercises"][0]
    r = student.post(f"/exercises/{ex['id']}/attempt", {"chosen_index": 0})
    assert r.status_code == 200
    body = r.json()
    assert body["is_correct"] is False and body["correct_index"] == 1 and body["explanation"]
    again = thales_lesson(student)["exercises"][0]
    assert again["last_attempt"] == {"chosen_index": 0, "is_correct": False}


def test_attempt_validation(seeded, make_user):
    student, teacher = make_user("student"), make_user("teacher")
    ex = thales_lesson(student)["exercises"][0]
    assert student.post(f"/exercises/{ex['id']}/attempt", {"chosen_index": 9}).status_code == 422
    assert student.post(f"/exercises/{ex['id']}/attempt", {"chosen_index": -1}).status_code == 422
    assert teacher.post(f"/exercises/{ex['id']}/attempt", {"chosen_index": 0}).status_code == 403
    assert student.post("/exercises/99999/attempt", {"chosen_index": 0}).status_code == 404


def test_progress_reflects_latest_attempt(seeded, make_user):
    student = make_user("student")
    exercises = thales_lesson(student)["exercises"]
    student.post(f"/exercises/{exercises[0]['id']}/attempt", {"chosen_index": 0})  # faux
    student.post(f"/exercises/{exercises[1]['id']}/attempt", {"chosen_index": 1})  # juste
    p = student.get("/progress").json()
    maths = next(s for s in p["subjects"] if s["name"] == "Mathématiques")
    assert maths["attempted"] == 2 and maths["correct"] == 1 and maths["success_rate"] == 0.5
    assert p["weak_lessons"][0]["lesson_title"] == "Le théorème de Thalès"
    # Une nouvelle tentative juste remplace la précédente dans le calcul
    student.post(f"/exercises/{exercises[0]['id']}/attempt", {"chosen_index": 1})
    p = student.get("/progress").json()
    maths = next(s for s in p["subjects"] if s["name"] == "Mathématiques")
    assert maths["correct"] == 2 and p["weak_lessons"] == []


def test_teacher_can_author_but_only_own_course(seeded, make_user):
    t1, t2 = make_user("teacher"), make_user("teacher")
    subject_id = t1.get("/auth/me").json()["subject_id"]
    course = t1.post("/courses", {"subject_id": subject_id, "level": "3e", "title": "Mon cours", "description": ""}).json()
    assert course["validated"] is False
    lesson = t1.post(f"/courses/{course['id']}/lessons", {"title": "Leçon 1", "content": "Texte"}).json()
    ok = t1.post(f"/lessons/{lesson['id']}/exercises", {"question": "1+1 ?", "choices": ["1", "2"], "correct_index": 1})
    assert ok.status_code == 201
    bad = t1.post(f"/lessons/{lesson['id']}/exercises", {"question": "1+1 ?", "choices": ["1", "2"], "correct_index": 5})
    assert bad.status_code == 422
    assert t2.post(f"/courses/{course['id']}/lessons", {"title": "Piratage", "content": "x"}).status_code == 403
    assert t1.patch(f"/courses/{course['id']}", {"validated": True}).status_code == 403


def test_student_mock_exam_flow(seeded, make_user, db):
    student, other = make_user("student"), make_user("student")
    maths_id = next(s["id"] for s in student.get("/subjects").json() if s["name"] == "Mathématiques")
    r = student.post("/mock-exams", {"subject_id": maths_id, "n_questions": 4, "duration_minutes": 20})
    assert r.status_code == 201
    exam = r.json()
    assert exam["question_count"] == 4
    assert all("correct_index" not in q for q in exam["questions"])

    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    # Une tentative non rendue est reprise, pas dupliquée
    assert student.post(f"/mock-exams/{exam['id']}/attempts").json()["attempt_id"] == attempt["attempt_id"]

    correct = {str(e.id): e.correct_index for e in maths_exercises(db)}
    answers = {str(q["exercise_id"]): correct[str(q["exercise_id"])] for q in exam["questions"]}
    wrong_id = str(exam["questions"][0]["exercise_id"])
    answers[wrong_id] = (answers[wrong_id] + 1) % 4
    review = student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers}).json()
    assert review["score"] == 3 and review["max_score"] == 4
    assert review["overtime"] is False
    assert len(review["to_review"]) == 1
    assert student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers}).status_code == 409
    # Les résultats sont privés
    assert other.get(f"/mock-attempts/{attempt['attempt_id']}").status_code == 404
    assert other.get(f"/mock-exams/{exam['id']}").status_code == 404
    assert student.get("/mock-exams").json()[0]["last_result"]["score"] == 3


def test_mock_exam_rejects_empty_pool_and_class_attribution_by_student(seeded, make_user):
    student = make_user("student", level="6e")  # aucun contenu en 6ème
    maths_id = next(s["id"] for s in student.get("/subjects").json() if s["name"] == "Mathématiques")
    assert student.post("/mock-exams", {"subject_id": maths_id}).status_code == 422
    assert student.post("/mock-exams", {"subject_id": maths_id, "class_id": 1}).status_code == 403


def test_teacher_mock_exam_for_class(seeded, make_user, db):
    teacher, student, outsider = make_user("teacher"), make_user("student"), make_user("student")
    klass = teacher.post("/classes", {"name": "3ème C", "level": "3e"}).json()
    student.post("/classes/join", {"code": klass["join_code"]})
    maths_id = next(s["id"] for s in teacher.get("/subjects").json() if s["name"] == "Mathématiques")
    ids = [e.id for e in maths_exercises(db)[:3]]
    exam = teacher.post("/mock-exams", {"subject_id": maths_id, "class_id": klass["id"], "exercise_ids": ids, "duration_minutes": 15}).json()
    assert exam["question_count"] == 3 and "correct_index" in exam["questions"][0]

    assert db.scalar(select(Notification).where(Notification.user_id == student.id, Notification.title.like("Examen blanc%")))
    assert len(student.get("/mock-exams").json()) == 1
    assert outsider.get("/mock-exams").json() == []
    assert outsider.post(f"/mock-exams/{exam['id']}/attempts").status_code == 404

    attempt = student.post(f"/mock-exams/{exam['id']}/attempts").json()
    exam_view = student.get(f"/mock-exams/{exam['id']}").json()
    assert "correct_index" not in exam_view["questions"][0]
    answers = {str(q["exercise_id"]): 0 for q in exam_view["questions"]}
    student.post(f"/mock-attempts/{attempt['attempt_id']}/submit", {"answers": answers})

    res = teacher.get(f"/mock-exams/{exam['id']}/results").json()
    assert len(res["students"]) == 1 and res["students"][0]["student_id"] == student.id
    assert len(res["per_question"]) == 3 and res["not_taken"] == []
    # L'élève ne voit pas les résultats collectifs
    assert student.get(f"/mock-exams/{exam['id']}/results").status_code == 403
    # Le professeur peut consulter la copie de son élève
    assert teacher.get(f"/mock-attempts/{attempt['attempt_id']}").status_code == 200


def test_ai_tutor_guides_without_leaking_and_enforces_limit(seeded, make_user, monkeypatch):
    monkeypatch.setattr(settings, "ai_daily_limit", 3)
    student = make_user("student")
    ex = thales_lesson(student)["exercises"][0]
    st = student.get("/ai/status").json()
    assert st["provider"] == "local" and st["generative"] is False and st["remaining"] == 3

    r1 = student.post("/ai/chat", {"message": "Je ne comprends pas", "exercise_id": ex["id"]}).json()
    conv = r1["conversation_id"]
    r2 = student.post("/ai/chat", {"message": "Un indice ?", "conversation_id": conv, "exercise_id": ex["id"]}).json()
    assert "Indice 1" in r2["reply"]
    for reply in (r1["reply"], r2["reply"]):
        assert "AC = 4" not in reply  # la réponse n'est jamais donnée
    r3 = student.post("/ai/chat", {"message": "Encore", "conversation_id": conv, "exercise_id": ex["id"]})
    assert r3.status_code == 200 and r3.json()["remaining"] == 0
    assert student.post("/ai/chat", {"message": "Et si ?", "conversation_id": conv}).status_code == 429
    assert len(student.get(f"/ai/conversations/{conv}").json()["messages"]) == 6


def test_ai_conversations_are_private_and_student_only(seeded, make_user):
    a, b, teacher = make_user("student"), make_user("student"), make_user("teacher")
    conv = a.post("/ai/chat", {"message": "Bonjour"}).json()["conversation_id"]
    assert b.get(f"/ai/conversations/{conv}").status_code == 404
    assert b.post("/ai/chat", {"message": "x", "conversation_id": conv}).status_code == 404
    assert teacher.post("/ai/chat", {"message": "x"}).status_code == 403
    assert a.post("/ai/chat", {"message": ""}).status_code == 422
