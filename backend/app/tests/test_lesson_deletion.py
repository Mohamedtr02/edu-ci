"""Suppression des leçons et des chapitres par l'administrateur, archivage et restauration."""
import io

from app.tests.test_images import png
from app.tests.test_library import chapter, library_lesson
from app.tests.test_phase6 import class_exam


def lesson_ids(actor, chapter_id=None):
    chapters = actor.get("/library").json()["chapters"]
    return {l["id"]: l["status"] for c in chapters if chapter_id in (None, c["id"]) for l in c["lessons"]}


def test_unused_lesson_is_deleted_with_everything_it_owns(seeded, make_admin, make_user, db):
    from app.models import AIConversation, Exercise, LatexBuild, Lesson, LessonAsset, LessonVersion

    admin = make_admin()
    lid = library_lesson(admin)  # validée : versions, exercices, compilation
    assert admin.post(f"/lessons/{lid}/assets", files={"file": ("schema.png", io.BytesIO(png()))}, data={"path": "images/schema.png"}).status_code == 201
    teacher = make_user("teacher")
    copy_id = teacher.post(f"/lessons/{lid}/copy").json()["id"]
    student = make_user("student")
    db.add(AIConversation(user_id=student.id, lesson_id=lid))
    db.commit()

    usage = admin.get(f"/lessons/{lid}/usage").json()
    assert usage["deletable"] and usage["blocking"] == [] and usage["exercises"] == 2 and usage["files"] == 1 and usage["copies"] == 1
    assert teacher.get(f"/lessons/{lid}/usage").status_code == 403 and teacher.delete(f"/lessons/{lid}").status_code == 403
    assert admin.delete(f"/lessons/{lid}").status_code == 204
    db.expire_all()
    assert db.get(Lesson, lid) is None
    for model in (LessonVersion, LessonAsset, LatexBuild, Exercise):
        assert db.query(model).filter_by(lesson_id=lid).count() == 0
    # la copie de l'enseignant reste, sans lien vers l'original ; la conversation de l'élève aussi
    assert db.get(Lesson, copy_id) is not None and db.get(Lesson, copy_id).origin_lesson_id is None
    assert db.query(AIConversation).filter_by(user_id=student.id).one().lesson_id is None
    assert admin.delete(f"/lessons/{lid}").status_code == 404


def test_lesson_used_by_students_is_archived_not_deleted(seeded, make_admin, make_user, db):
    from app.models import Attempt
    from app.tests.test_bank import published_sheet, questions

    admin = make_admin()
    lid = published_sheet(admin)
    student = make_user("student")
    q = questions(student, lid)[0]
    student.post(f"/exercises/{q['exercise_id']}/attempt", {"response": 0})
    usage = admin.get(f"/lessons/{lid}/usage").json()
    assert not usage["deletable"] and usage["blocking"] == ["1 réponse(s) d'élèves à ses questions"]
    r = admin.delete(f"/lessons/{lid}")
    assert r.status_code == 409 and "Archive-la plutôt" in r.json()["detail"]
    assert db.query(Attempt).filter_by(student_id=student.id).count() == 1  # rien n'a été effacé

    # archivée : invisible pour l'élève, visible (repliée) pour l'administrateur, restaurable
    assert admin.post(f"/lessons/{lid}/archive").json()["status"] == "archived"
    assert student.get(f"/lessons/{lid}").status_code == 404
    assert lesson_ids(admin)[lid] == "archived"
    assert lid not in lesson_ids(make_user("teacher"))
    assert admin.post(f"/lessons/{lid}/restore").json()["status"] == "validated"
    assert student.get(f"/lessons/{lid}").status_code == 200


def test_lessons_in_evaluations_or_published_cannot_be_deleted(seeded, make_admin, make_user):
    admin = make_admin()
    teacher, _, exam = class_exam(admin, make_user)
    sheet = next(l for l, s in lesson_ids(admin).items())
    usage = admin.get(f"/lessons/{sheet}/usage").json()
    assert "utilisée dans 1 évaluation(s)" in usage["blocking"]

    other = library_lesson(admin, title="Autre chapitre")
    k = teacher.get("/classes").json()[0]
    assert teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": other}).status_code == 201
    assert admin.get(f"/lessons/{other}/usage").json()["blocking"] == ["publiée à 1 classe(s)"]
    assert admin.delete(f"/lessons/{other}").status_code == 409


def test_chapter_deletion(seeded, make_admin, make_user, db):
    from app.models import Assignment, Course, Lesson
    from app.tests.test_bank import published_sheet, questions

    admin = make_admin()
    # chapitre dont aucune leçon n'a servi : supprimé avec ses leçons (archivées comprises) ; un devoir qui le citait reste
    cid = chapter(admin, title="À supprimer")
    first = admin.post(f"/chapters/{cid}/lessons", {"title": "Brouillon"}).json()["id"]
    second = admin.post(f"/chapters/{cid}/lessons", {"title": "Archivée"}).json()["id"]
    admin.post(f"/lessons/{second}/archive")
    teacher = make_user("teacher")
    k = teacher.post("/classes", {"name": "3e A", "level": "3e"}).json()
    from datetime import timedelta

    from app.core.time import utcnow

    assignment = Assignment(class_id=k["id"], teacher_id=teacher.id, subject_id=db.get(Course, cid).subject_id, title="Devoir",
                            kind="devoir", due_at=utcnow() + timedelta(days=5), course_id=cid)
    db.add(assignment)
    db.commit()
    assert admin.get(f"/chapters/{cid}/usage").json() == {"lessons": 2, "blocked": [], "deletable": True}
    assert teacher.delete(f"/chapters/{cid}").status_code == 403
    assert admin.delete(f"/chapters/{cid}").status_code == 204
    db.expire_all()
    assert db.get(Course, cid) is None and db.get(Lesson, first) is None and db.get(Lesson, second) is None
    assert db.get(Assignment, assignment.id).course_id is None

    # chapitre dont une leçon a servi : refusé, avec le nom de la leçon
    used = published_sheet(admin)
    student = make_user("student")
    student.post(f"/exercises/{questions(student, used)[0]['exercise_id']}/attempt", {"response": 0})
    used_chapter = db.get(Lesson, used).course_id
    r = admin.delete(f"/chapters/{used_chapter}")
    assert r.status_code == 409 and "« Fiche d'exercices »" in r.json()["detail"]
    assert db.get(Course, used_chapter) is not None

    # chapitre contenant la copie personnelle d'un enseignant : son travail n'est pas effacé avec le chapitre
    other = library_lesson(admin, title="Avec copie")
    copy_id = teacher.post(f"/lessons/{other}/copy").json()["id"]
    other_chapter = db.get(Lesson, other).course_id
    usage = admin.get(f"/chapters/{other_chapter}/usage").json()
    assert not usage["deletable"] and usage["blocked"][0]["blocking"] == ["leçon personnelle d'un enseignant"]
    assert admin.delete(f"/chapters/{other_chapter}").status_code == 409
    db.expire_all()
    assert db.get(Lesson, copy_id) is not None
