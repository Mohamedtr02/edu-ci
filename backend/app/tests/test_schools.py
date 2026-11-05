"""Phase E : établissements (demande, validation, membres, rattachement des classes), isolation, corbeille."""
from datetime import timedelta


from app.core.time import utcnow
from app.models import School, SchoolClass, User
from app.tests.conftest import subject_id_for


def active_school(make_user, make_admin, name="Lycée Moderne de Cocody"):
    """Un établissement validé et son administrateur (enseignant)."""
    head = make_user("teacher")
    r = head.post("/schools/requests", {"name": name, "city": "Abidjan", "contact_phone": "0700000000"})
    assert r.status_code == 201, r.text
    admin = make_admin()
    r = admin.post(f"/admin/schools/{r.json()['id']}/decide", {"approve": True, "note": "Vérifié par téléphone."})
    assert r.status_code == 200 and r.json()["status"] == "active"
    return head, r.json(), admin


def test_school_request_is_verified_before_activation(make_user, make_admin, db):
    parent, teacher = make_user("parent"), make_user("teacher")
    assert parent.post("/schools/requests", {"name": "École X", "city": "Bouaké"}).status_code == 403
    unverified = make_user("teacher", verified=False)
    assert unverified.post("/schools/requests", {"name": "École X", "city": "Bouaké"}).status_code == 403
    sid = teacher.post("/schools/requests", {"name": "École X", "city": "Bouaké"}).json()["id"]
    mine = teacher.get("/schools/mine").json()[0]
    assert mine["status"] == "pending" and mine["my_status"] == "pending" and "teacher_code" not in mine
    assert teacher.get(f"/schools/{sid}").status_code == 404  # pas encore de gestion
    admin = make_admin()
    assert admin.get("/admin/schools?status=pending").json()[0]["id"] == sid
    assert admin.post(f"/admin/schools/{sid}/decide", {"approve": False, "note": "Établissement introuvable."}).json()["status"] == "refused"
    assert admin.post(f"/admin/schools/{sid}/decide", {"approve": True, "note": "Changement d'avis."}).status_code == 409
    assert teacher.get(f"/schools/{sid}").status_code == 404


def test_teachers_join_with_the_code_and_are_validated(make_user, make_admin):
    head, school, _ = active_school(make_user, make_admin)
    sid = school["id"]
    code = head.get("/schools/mine").json()[0]["teacher_code"]
    colleague = make_user("teacher", subject="francais")
    assert colleague.post("/schools/join", {"code": "ZZZZZZ"}).status_code == 404
    assert colleague.post("/schools/join", {"code": code}).status_code == 200
    assert colleague.get("/schools/mine").json()[0]["my_status"] == "pending"
    # l'administrateur d'un autre établissement ne peut rien faire ici
    other_head, _, _ = active_school(make_user, make_admin, name="Collège Voltaire")
    assert other_head.get(f"/schools/{sid}").status_code == 404
    assert other_head.post(f"/schools/{sid}/members/{colleague.id}/approve").status_code == 404
    assert colleague.get(f"/schools/{sid}").status_code == 404  # simple membre : pas de gestion
    assert head.post(f"/schools/{sid}/members/{colleague.id}/approve").status_code == 200
    detail = head.get(f"/schools/{sid}").json()
    assert {m["user_id"]: m["status"] for m in detail["members"]}[colleague.id] == "active"
    # l'établissement garde toujours un administrateur
    assert head.post(f"/schools/{sid}/members/{head.id}/role", {"role": "teacher"}).status_code == 409
    assert head.delete(f"/schools/{sid}/members/{head.id}").status_code == 409
    # nouveau code : l'ancien ne marche plus
    new = head.post(f"/schools/{sid}/code").json()["teacher_code"]
    assert new != code and make_user("teacher", subject="svt").post("/schools/join", {"code": code}).status_code == 404


def test_class_attachment_and_school_admin_view(make_user, make_admin):
    head, school, _ = active_school(make_user, make_admin)
    sid = school["id"]
    code = head.get("/schools/mine").json()[0]["teacher_code"]
    teacher, student = make_user("teacher", subject="francais"), make_user("student")
    klass = teacher.post("/classes", {"name": "Tle D2", "level": "3e"}).json()
    student.post("/classes/join", {"code": klass["join_code"]})
    # pas encore membre : rattachement refusé
    assert teacher.post(f"/classes/{klass['id']}/school", {"school_id": sid}).status_code == 404
    teacher.post("/schools/join", {"code": code})
    head.post(f"/schools/{sid}/members/{teacher.id}/approve")
    r = teacher.post(f"/classes/{klass['id']}/school", {"school_id": sid})
    assert r.status_code == 200 and r.json()["school"]["status"] == "pending"
    assert head.get(f"/classes/{klass['id']}/results").status_code == 404  # pas avant l'accord
    assert head.post(f"/schools/{sid}/classes/{klass['id']}/approve").status_code == 200
    results = head.get(f"/classes/{klass['id']}/results")
    assert results.status_code == 200 and results.json()["subject"] is None  # toutes les matières
    assert [s["id"] for s in results.json()["students"]] == [student.id]
    assert head.get("/schools/{}".format(sid)).json()["classes"][0]["member_count"] == 1
    # mais pas le suivi individuel détaillé de l'élève
    assert head.get(f"/progress?student_id={student.id}").status_code == 403
    # l'administrateur d'un autre établissement ne voit pas la classe
    other_head, _, _ = active_school(make_user, make_admin, name="Collège Voltaire")
    assert other_head.get(f"/classes/{klass['id']}/results").status_code == 404
    assert other_head.delete(f"/classes/{klass['id']}/members/{student.id}").status_code == 404
    # l'administrateur de l'établissement peut retirer un élève de la classe
    assert head.delete(f"/classes/{klass['id']}/members/{student.id}").status_code == 204
    # détacher : la classe redevient indépendante, rien n'est perdu
    assert head.delete(f"/classes/{klass['id']}/school").status_code == 200
    assert teacher.get("/classes").json()[0]["school"] is None


def test_class_trash_hides_everything_and_can_be_restored(seeded, make_user, db):
    teacher, student = make_user("teacher"), make_user("student")
    klass = teacher.post("/classes", {"name": "3e B", "level": "3e"}).json()
    student.post("/classes/join", {"code": klass["join_code"]})
    due = utcnow() + timedelta(days=5)
    r = teacher.post("/assignments", {"class_id": klass["id"], "subject_id": subject_id_for("maths"), "title": "Devoir",
                                      "due_at": due.isoformat()})
    assert r.status_code == 201, r.text
    assert len(student.get("/assignments").json()) == 1
    assert student.delete(f"/classes/{klass['id']}").status_code == 403
    assert teacher.delete(f"/classes/{klass['id']}").status_code == 204
    assert teacher.get("/classes").json() == [] and student.get("/classes").json() == []
    assert student.get("/assignments").json() == []
    assert make_user("student").post("/classes/join", {"code": klass["join_code"]}).status_code == 404
    assert teacher.get(f"/classes/{klass['id']}/results").status_code == 404
    trash = teacher.get("/classes/trash").json()
    assert trash[0]["id"] == klass["id"] and trash[0]["member_count"] == 1
    assert make_user("teacher").post(f"/classes/{klass['id']}/restore").status_code == 404
    assert teacher.post(f"/classes/{klass['id']}/restore").status_code == 200
    assert len(student.get("/assignments").json()) == 1
    # 30 jours dans la corbeille : effacée avec ses devoirs
    teacher.delete(f"/classes/{klass['id']}")
    db.expire_all()
    db.get(SchoolClass, klass["id"]).deleted_at = utcnow() - timedelta(days=31)
    db.commit()
    from app.services.lifecycle import purge_due

    assert purge_due(db) == 1
    db.expire_all()
    assert db.get(SchoolClass, klass["id"]) is None
    # (devoirs et inscriptions : supprimés en cascade par PostgreSQL ; SQLite des tests n'applique pas les cascades)


def test_deleting_a_school_never_deletes_classes_or_accounts(make_user, make_admin, db):
    head, school, admin = active_school(make_user, make_admin)
    sid = school["id"]
    klass = head.post("/classes", {"name": "6e A", "level": "6e"}).json()
    assert head.post(f"/classes/{klass['id']}/school", {"school_id": sid}).json()["school"]["status"] == "approved"
    # suspension : plus de gestion, mais la classe fonctionne
    assert admin.post(f"/admin/schools/{sid}/suspend", {"reason": "Litige en cours"}).json()["status"] == "suspended"
    assert head.get(f"/schools/{sid}").status_code == 404
    assert head.get(f"/classes/{klass['id']}/results").status_code == 200  # toujours professeur principal
    admin.post(f"/admin/schools/{sid}/reactivate", {"reason": "Litige réglé"})
    # suppression : confirmation par le nom exact
    assert admin.post(f"/admin/schools/{sid}/delete", {"reason": "Fermeture", "confirm": "Autre nom"}).status_code == 422
    assert admin.post(f"/admin/schools/{sid}/delete", {"reason": "Fermeture", "confirm": school["name"].upper()}).status_code == 200
    assert head.get("/schools/mine").json() == [] and head.get(f"/schools/{sid}").status_code == 404
    assert admin.get("/admin/schools?status=trash").json()[0]["id"] == sid
    assert admin.post(f"/admin/schools/{sid}/restore", {"reason": "Suppression par erreur"}).status_code == 200
    assert head.get(f"/schools/{sid}").status_code == 200
    # effacement définitif après 30 jours : la classe redevient indépendante, les comptes restent
    admin.post(f"/admin/schools/{sid}/delete", {"reason": "Fermeture", "confirm": school["name"]})
    db.expire_all()
    db.get(School, sid).deleted_at = utcnow() - timedelta(days=31)
    db.commit()
    admin.get("/admin/schools")  # déclenche la purge
    db.expire_all()
    assert db.get(School, sid) is None
    c = db.get(SchoolClass, klass["id"])
    assert c is not None and c.school_id is None and c.deleted_at is None
    assert db.get(User, head.id).is_active


def test_admin_names_a_new_school_admin(make_user, make_admin):
    head, school, admin = active_school(make_user, make_admin)
    successor = make_user("teacher", subject="svt")
    assert admin.post(f"/admin/schools/{school['id']}/admins", {"email": "inconnu@example.com", "reason": "Départ du proviseur"}).status_code == 404
    r = admin.post(f"/admin/schools/{school['id']}/admins", {"email": successor.user["email"], "reason": "Départ du proviseur"})
    assert r.status_code == 200
    assert successor.get(f"/schools/{school['id']}").status_code == 200
