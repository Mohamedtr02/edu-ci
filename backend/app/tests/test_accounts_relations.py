"""Phase B : comptes enfants, retrait d'un parent via l'assistance, suspension, suppression différée, journal d'audit."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.time import utcnow
from app.models import AuditLog, LinkRemovalRequest, ParentStudentLink, User
from app.services import mailer

PASSWORD = "motdepasse-solide-1"


@pytest.fixture(autouse=True)
def empty_outbox():
    mailer.outbox.clear()


def login(client, ident, password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": ident, "password": password})


def linked(parent, student):
    parent.post("/links", {"student_email": student.user["email"]})
    link_id = [l for l in student.get("/links").json() if l["parent_id"] == parent.id][0]["id"]
    assert student.post(f"/links/{link_id}/accept").status_code == 200
    return link_id


def actions(db):
    db.expire_all()
    return [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]


def test_parent_creates_a_child_account_without_email(client, make_user, db):
    parent = make_user("parent")
    r = parent.post("/links/children", {"full_name": "Aya Koné", "level": "6e", "password": "enfant-secret-1"})
    assert r.status_code == 201, r.text
    child = r.json()
    assert child["username"].startswith("aya.")
    # connexion avec l'identifiant, association déjà acceptée
    r = login(client, child["username"], "enfant-secret-1")
    assert r.status_code == 200 and r.json()["user"]["email"] is None and r.json()["user"]["username"] == child["username"]
    child_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    links = parent.get("/links").json()
    assert links[0]["status"] == "accepted" and links[0]["can_reset_password"] is True
    # le parent change le mot de passe : la session de l'enfant est fermée
    assert parent.post(f"/links/children/{child['id']}/password", {"password": "nouveau-secret-2"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=child_headers).status_code == 401
    assert login(client, child["username"], "nouveau-secret-2").status_code == 200
    # un autre parent n'a pas la main
    other = make_user("parent")
    assert other.post(f"/links/children/{child['id']}/password", {"password": "pirate-secret-3"}).status_code == 404
    # l'enfant ajoute sa propre adresse : il devient autonome
    u = db.get(User, child["id"])
    u.email = "aya@example.com"
    db.commit()
    assert parent.post(f"/links/children/{child['id']}/password", {"password": "encore-secret-4"}).status_code == 404
    assert "child.created" in actions(db) and "child.password_reset" in actions(db)


def test_student_cannot_remove_a_parent_but_can_refuse_a_request(client, make_user, db):
    parent, student = make_user("parent"), make_user("student")
    link_id = linked(parent, student)
    r = student.delete(f"/links/{link_id}")
    assert r.status_code == 403 and "demande de retrait" in r.json()["detail"]
    # demande en attente : l'élève peut refuser
    other = make_user("parent")
    other.post("/links", {"student_email": student.user["email"]})
    pending = [l for l in student.get("/links").json() if l["status"] == "pending"][0]
    assert student.delete(f"/links/{pending['id']}").status_code == 204
    # le parent peut retirer son propre accès, jamais celui d'un autre
    second = make_user("parent")
    second_link = linked(second, student)
    assert parent.delete(f"/links/{second_link}").status_code == 404
    assert parent.delete(f"/links/{link_id}").status_code == 204
    assert "link.removed_by_parent" in actions(db)


def test_removal_request_is_reviewed_by_the_assistance(client, make_user, make_admin, db, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "support_email", "assistance@example.com")
    parent, student, admin = make_user("parent"), make_user("student"), make_admin()
    link_id = linked(parent, student)
    assert student.post(f"/links/{link_id}/removal-request", {"reason": "court"}).status_code == 422
    r = student.post(f"/links/{link_id}/removal-request", {"reason": "Je ne suis pas en sécurité avec ce parent.", "confidential": True})
    assert r.status_code == 201 and "ne sera pas prévenu" in r.json()["detail"]
    assert student.post(f"/links/{link_id}/removal-request", {"reason": "Encore une demande ici."}).status_code == 409
    assert student.get("/links").json()[0]["removal_requested"] is True
    # l'assistance est prévenue sans le contenu de la demande
    mail = [m for m in mailer.outbox if m["to"] == "assistance@example.com"][-1]
    assert "CONFIDENTIELLE" in mail["subject"] and "sécurité" not in mail["text"]
    # le parent n'a reçu aucune notification
    assert parent.get("/notifications").json() == [] or all("retrait" not in n["title"].lower() for n in parent.get("/notifications").json())
    assert parent.get("/admin/link-requests").status_code == 403
    req = admin.get("/admin/link-requests").json()[0]
    assert req["confidential"] and req["parent_id"] == parent.id
    r = admin.post(f"/admin/link-requests/{req['id']}/decide", {"approve": True, "note": "Situation vérifiée.", "notify_parent": True})
    assert r.status_code == 422  # confidentiel : jamais de notification au parent
    r = admin.post(f"/admin/link-requests/{req['id']}/decide", {"approve": True, "note": "Situation vérifiée."})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    db.expire_all()
    assert db.get(ParentStudentLink, link_id) is None
    kept = db.get(LinkRemovalRequest, req["id"])
    assert kept.status == "approved" and kept.link_id is None and kept.parent_id == parent.id
    assert admin.get("/admin/link-requests?status=all").json()[0]["parent_id"] == parent.id
    assert {"link.removal_requested", "link.removed_by_admin"} <= set(actions(db))


def test_refused_request_keeps_the_link(client, make_user, make_admin, db):
    parent, student, admin = make_user("parent"), make_user("student"), make_admin()
    link_id = linked(parent, student)
    student.post(f"/links/{link_id}/removal-request", {"reason": "Je veux plus d'autonomie."})
    req = admin.get("/admin/link-requests").json()[0]
    assert admin.post(f"/admin/link-requests/{req['id']}/decide", {"approve": False, "note": "Parent joint, lien maintenu."}).status_code == 200
    db.expire_all()
    assert db.get(ParentStudentLink, link_id) is not None
    assert "link.removal_refused" in actions(db)


def test_suspension_closes_sessions_and_explains_why(client, make_user, make_admin, db):
    student, admin = make_user("student"), make_admin()
    assert admin.post(f"/admin/accounts/{student.id}/suspend", {"reason": "x"}).status_code == 422  # motif obligatoire
    assert admin.post(f"/admin/accounts/{student.id}/suspend", {"reason": "Comportement abusif signalé"}).json()["status"] == "suspended"
    assert student.get("/auth/me").status_code == 401
    r = login(client, student.user["email"])
    assert r.status_code == 403 and "suspendu" in r.json()["detail"]
    assert login(client, student.user["email"], "mauvais-mot-de-passe").status_code == 401  # rien de révélé sans le mot de passe
    assert admin.post(f"/admin/accounts/{student.id}/reactivate", {"reason": "Malentendu levé"}).json()["status"] == "active"
    assert login(client, student.user["email"]).status_code == 200
    assert admin.post(f"/admin/accounts/{admin.id}/suspend", {"reason": "Essai sur soi"}).status_code == 400
    assert ["account.suspended", "account.reactivated"] == [a for a in actions(db) if a.startswith("account.")]


def test_deferred_deletion_can_be_cancelled_then_purges(client, make_user, make_admin, db):
    parent, student, teacher, admin = make_user("parent"), make_user("student"), make_user("teacher"), make_admin()
    linked(parent, student)
    detail = admin.get(f"/admin/accounts/{parent.id}").json()
    assert detail["dependencies"]["links"][0]["user_id"] == student.id and detail["deletion_days"] == 30
    r = admin.post(f"/admin/accounts/{student.id}/delete", {"reason": "Demande des parents", "confirm": "autre@example.com"})
    assert r.status_code == 422
    r = admin.post(f"/admin/accounts/{student.id}/delete", {"reason": "Demande des parents", "confirm": student.user["email"]})
    assert r.status_code == 200 and r.json()["status"] == "deletion_scheduled"
    assert "sera supprimé le" in login(client, student.user["email"]).json()["detail"]
    # annulation pendant le délai
    assert admin.post(f"/admin/accounts/{student.id}/reactivate", {"reason": "Erreur de compte"}).json()["status"] == "active"
    # nouvelle suppression, délai écoulé : élève effacé, enseignant anonymisé
    for actor in (student, teacher):
        confirm = actor.user["email"]
        assert admin.post(f"/admin/accounts/{actor.id}/delete", {"reason": "Départ définitif", "confirm": confirm}).status_code == 200
        db.expire_all()
        db.get(User, actor.id).deletion_scheduled_at = utcnow() - timedelta(minutes=1)
        db.commit()
    listing = admin.get("/admin/accounts").json()
    assert student.id not in [u["id"] for u in listing] and teacher.id not in [u["id"] for u in listing]
    db.expire_all()
    assert db.get(User, student.id) is None
    t = db.get(User, teacher.id)
    assert t.email is None and t.full_name == "Compte supprimé" and t.deleted_at is not None
    logged = actions(db)
    assert "account.deletion_cancelled" in logged and "account.deleted" in logged and "account.anonymized" in logged
    # la trace de l'élève effacé reste lisible
    row = [a for a in admin.get("/admin/audit").json() if a["action"] == "account.deleted"][0]
    assert student.user["email"] in row["target_label"]


def test_user_can_ask_for_deletion_of_their_own_account(client, make_user, make_admin, db):
    parent, student = make_user("parent"), make_user("student")
    linked(parent, student)
    assert student.post("/auth/delete-account", {"password": "faux"}).status_code == 400
    r = student.post("/auth/delete-account", {"password": PASSWORD, "reason": "Je change de plateforme"})
    assert r.status_code == 202 and "récupérer" in r.json()["detail"]
    assert student.get("/auth/me").status_code == 401
    assert any("suppression" in m["subject"].lower() for m in mailer.outbox if m["to"] == student.user["email"])
    assert any("suppression" in n["title"].lower() for n in parent.get("/notifications").json())
    assert "account.deletion_requested" in actions(db)
    # le dernier administrateur ne peut pas partir seul
    admin = make_admin()
    db.execute(User.__table__.update().where(User.role == "admin", User.id != admin.id).values(is_active=False))
    db.commit()
    assert admin.post("/auth/delete-account", {"password": PASSWORD}).status_code == 409


def test_admin_sends_a_new_address_link_after_identity_check(client, make_user, make_admin, db):
    student, admin = make_user("student"), make_admin()
    r = admin.post(f"/admin/accounts/{student.id}/email", {"new_email": "nouvelle@example.com", "reason": "Identité vérifiée par téléphone"})
    assert r.status_code == 202
    assert any(m["to"] == "nouvelle@example.com" for m in mailer.outbox)
    db.expire_all()
    assert db.get(User, student.id).email == student.user["email"]  # inchangée tant que le lien n'est pas ouvert
    assert "account.email_change_sent" in actions(db)
    assert student.get("/admin/audit").status_code == 403


def test_admin_can_purge_a_scheduled_account_immediately(make_user, make_admin, db):
    from app.models import User

    admin, student = make_admin(), make_user("student")
    email = student.user["email"]
    body = {"reason": "Compte de test", "confirm": email}
    assert admin.post(f"/admin/accounts/{student.id}/purge-now", body).status_code == 409  # pas encore programmé
    assert admin.post(f"/admin/accounts/{student.id}/delete", body).status_code == 200
    assert admin.post(f"/admin/accounts/{student.id}/purge-now", {**body, "confirm": "autre@example.com"}).status_code == 422
    assert make_user("teacher").post(f"/admin/accounts/{student.id}/purge-now", body).status_code == 403
    r = admin.post(f"/admin/accounts/{student.id}/purge-now", body)
    assert r.status_code == 200 and r.json()["mode"] == "deleted"
    db.expire_all()
    assert db.get(User, student.id) is None
    assert any(a["action"] == "account.purged_now" for a in admin.get("/admin/audit").json())
