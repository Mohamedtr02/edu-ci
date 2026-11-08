"""Phase F : administrateur d'établissement (profil distinct) — inscription publique, classes, comptes élèves, codes parents,
statistiques, isolation."""
from datetime import timedelta

from app.core.time import utcnow
from app.models import ParentInvite, School, User
from app.tests.conftest import Actor, SessionLocal

FORM = {"name": "Lycée Moderne d'Abobo", "city": "Abidjan", "contact_phone": "2720000000", "full_name": "Mme Proviseure",
        "function": "Proviseure", "password": "motdepasse-solide-1"}


def register_head(client, email="proviseure@example.com", verified=True) -> tuple[Actor, int]:
    r = client.post("/api/v1/schools/register", json={**FORM, "email": email})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["role"] == "school_admin"
    if verified:
        with SessionLocal() as s:
            s.get(User, body["user"]["id"]).email_verified_at = utcnow()
            s.commit()
    head = Actor(client, body["user"], body["access_token"])
    with SessionLocal() as s:
        sid = s.query(School).filter_by(requested_by=head.id).one().id
    return head, sid


def active_head(client, make_admin, make_user, email="proviseure@example.com"):
    head, sid = register_head(client, email)
    admin = make_admin()
    assert admin.post(f"/admin/schools/{sid}/decide", {"approve": True, "note": "Vérifié par téléphone."}).status_code == 200
    teacher = make_user("teacher")
    code = head.get("/schools/mine").json()[0]["teacher_code"]
    teacher.post("/schools/join", {"code": code})
    assert head.post(f"/schools/{sid}/members/{teacher.id}/approve").status_code == 200
    return head, sid, teacher, admin


def test_public_registration_waits_for_verification(client, make_admin):
    head, sid = register_head(client, verified=False)
    assert head.get("/schools/mine").status_code == 403  # adresse à confirmer d'abord
    with SessionLocal() as s:
        s.get(User, head.id).email_verified_at = utcnow()
        s.commit()
    mine = head.get("/schools/mine").json()[0]
    assert mine["status"] == "pending" and mine["my_role"] == "admin" and mine["my_status"] == "pending"
    assert head.get(f"/schools/{sid}").status_code == 404  # rien à gérer avant l'activation
    assert head.post("/classes", {"name": "6e A", "level": "6e"}).status_code == 403  # pas un enseignant
    assert head.post("/schools/join", {"code": "ABCDEF"}).status_code == 403
    with SessionLocal() as s:
        s.get(User, head.id).email_verified_at = None
        s.commit()
    admin = make_admin()
    listed = [s for s in admin.get("/admin/schools?status=pending").json() if s["id"] == sid][0]
    assert listed["requester_role"] == "school_admin" and listed["requester_verified"] is False
    # adresse non confirmée : pas d'activation
    assert admin.post(f"/admin/schools/{sid}/decide", {"approve": True, "note": "Vérifié."}).status_code == 409
    assert client.post("/api/v1/schools/register", json={**FORM, "email": "proviseure@example.com"}).status_code == 409
    with SessionLocal() as s:
        s.get(User, head.id).email_verified_at = utcnow()
        s.commit()
    assert admin.post(f"/admin/schools/{sid}/decide", {"approve": True, "note": "Vérifié."}).status_code == 200
    assert head.get(f"/schools/{sid}").status_code == 200


def test_head_creates_classes_and_student_accounts(client, make_admin, make_user):
    head, sid, teacher, _ = active_head(client, make_admin, make_user)
    outsider = make_user("teacher", subject="francais")  # pas membre
    assert head.post(f"/schools/{sid}/classes", {"name": "6e A", "level": "6e", "teacher_id": outsider.id}).status_code == 404
    r = head.post(f"/schools/{sid}/classes", {"name": "6e A", "level": "6e", "teacher_id": teacher.id})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert [c["id"] for c in teacher.get("/classes").json() if c["is_owner"]] == [cid]  # confiée à l'enseignant
    assert [c["id"] for c in head.get("/classes").json()] == [cid]
    created = head.post(f"/schools/{sid}/classes/{cid}/students", {"names": ["Aya Kouassi", "Koffi Yao"]})
    assert created.status_code == 201
    accounts = created.json()["students"]
    assert len(accounts) == 2 and all(a["password"] and a["username"] for a in accounts)
    # l'élève se connecte avec son identifiant et voit sa classe
    login = client.post("/api/v1/auth/login", json={"email": accounts[0]["username"], "password": accounts[0]["password"]})
    assert login.status_code == 200 and login.json()["user"]["level"] == "6e"
    pupil = Actor(client, login.json()["user"], login.json()["access_token"])
    assert [c["id"] for c in pupil.get("/classes").json()] == [cid]
    students = head.get(f"/schools/{sid}/students").json()
    assert {s["full_name"] for s in students} == {"Aya Kouassi", "Koffi Yao"} and all(s["managed"] for s in students)
    # nouveau mot de passe : l'ancien ne marche plus, la session ouverte est fermée
    new = head.post(f"/schools/{sid}/students/{pupil.id}/password").json()["password"]
    assert client.post("/api/v1/auth/login", json={"email": accounts[0]["username"], "password": accounts[0]["password"]}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": accounts[0]["username"], "password": new}).status_code == 200
    assert pupil.get("/auth/me").status_code == 401
    # élève inscrit lui-même (avec adresse) : pas de gestion du mot de passe par l'établissement
    own = make_user("student", level="6e")
    own.post("/classes/join", {"code": r.json()["join_code"]})
    assert head.post(f"/schools/{sid}/students/{own.id}/password").status_code == 403
    # déplacement vers une autre classe de l'établissement
    cid2 = head.post(f"/schools/{sid}/classes", {"name": "6e B", "level": "6e", "teacher_id": teacher.id}).json()["id"]
    assert head.post(f"/schools/{sid}/students/{own.id}/move", {"from_class_id": cid, "to_class_id": cid2}).status_code == 200
    assert {s["class_id"] for s in head.get(f"/schools/{sid}/students").json() if s["id"] == own.id} == {cid2}
    # changement de professeur principal : un enseignant d'une autre matière, membre
    colleague = make_user("teacher", subject="francais")
    colleague.post("/schools/join", {"code": head.get("/schools/mine").json()[0]["teacher_code"]})
    head.post(f"/schools/{sid}/members/{colleague.id}/approve")
    assert head.post(f"/schools/{sid}/classes/{cid}/owner", {"teacher_id": colleague.id}).status_code == 200
    assert any(c["id"] == cid and c["is_owner"] for c in colleague.get("/classes").json())
    assert any(c["id"] == cid and not c["is_owner"] for c in teacher.get("/classes").json())  # garde sa matière
    # statistiques
    stats = head.get(f"/schools/{sid}/stats").json()
    assert stats["totals"] == {"classes": 2, "students": 3, "teachers": 2, "active_7d": 0}


def test_parent_code_links_the_family(client, make_admin, make_user, db):
    head, sid, teacher, _ = active_head(client, make_admin, make_user)
    cid = head.post(f"/schools/{sid}/classes", {"name": "3e A", "level": "3e", "teacher_id": teacher.id}).json()["id"]
    pupil_id = head.post(f"/schools/{sid}/classes/{cid}/students", {"names": ["Aya Kouassi"]}).json()["students"][0]["id"]
    code = head.post(f"/schools/{sid}/students/{pupil_id}/parent-code").json()["code"]
    assert db.query(ParentInvite).filter_by(student_id=pupil_id).one().code_hash != code  # seule l'empreinte est gardée
    parent, other = make_user("parent"), make_user("parent")
    assert parent.post("/links/invite-code", {"code": "AAAAA-BBBBB"}).status_code == 400
    r = parent.post("/links/invite-code", {"code": code.lower().replace("-", " ")})  # tolère minuscules et espaces
    assert r.status_code == 200 and r.json()["student_id"] == pupil_id
    assert [l["status"] for l in parent.get("/links").json() if l["student_id"] == pupil_id] == ["accepted"]
    assert parent.get(f"/progress?student_id={pupil_id}").status_code == 200
    assert other.post("/links/invite-code", {"code": code}).status_code == 400  # usage unique
    # code expiré
    code2 = head.post(f"/schools/{sid}/students/{pupil_id}/parent-code").json()["code"]
    inv = db.query(ParentInvite).filter_by(student_id=pupil_id, used_at=None).one()
    inv.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert other.post("/links/invite-code", {"code": code2}).status_code == 400
    assert [s["parents"] for s in head.get(f"/schools/{sid}/students").json()] == [1]
    # un élève hors de l'établissement : pas de code
    stranger = make_user("student")
    assert head.post(f"/schools/{sid}/students/{stranger.id}/parent-code").status_code == 404


def test_heads_are_isolated_from_other_schools(client, make_admin, make_user):
    head, sid, teacher, admin = active_head(client, make_admin, make_user)
    other, osid, oteacher, _ = active_head(client, make_admin, make_user, email="directeur@example.com")
    cid = head.post(f"/schools/{sid}/classes", {"name": "5e A", "level": "5e", "teacher_id": teacher.id}).json()["id"]
    pupil = head.post(f"/schools/{sid}/classes/{cid}/students", {"names": ["Aya"]}).json()["students"][0]["id"]
    for url in (f"/schools/{sid}", f"/schools/{sid}/students", f"/schools/{sid}/stats", f"/classes/{cid}/results", f"/classes/{cid}"):
        assert other.get(url).status_code == 404, url
    assert other.post(f"/schools/{sid}/students/{pupil}/parent-code").status_code == 404
    assert other.post(f"/schools/{osid}/students/{pupil}/password").status_code == 404
    assert other.post(f"/schools/{osid}/classes", {"name": "5e Z", "level": "5e", "teacher_id": teacher.id}).status_code == 404
    # pas de suivi individuel détaillé
    assert head.get(f"/progress?student_id={pupil}").status_code == 403
    # pas d'accès à l'administration Edu-CI
    assert head.get("/admin/schools").status_code == 403
    # compte d'administration : on ne le rétrograde pas en simple enseignant
    other.post(f"/schools/{osid}/members/{oteacher.id}/role", {"role": "admin"})
    assert oteacher.post(f"/schools/{osid}/members/{other.id}/role", {"role": "teacher"}).status_code == 409
    # établissement suspendu : gestion fermée, classes intactes
    admin.post(f"/admin/schools/{sid}/suspend", {"reason": "Vérification en cours."})
    assert head.get(f"/schools/{sid}/students").status_code == 404
    assert head.get("/classes").json() == []
    assert [c["id"] for c in teacher.get("/classes").json()] == [cid]
