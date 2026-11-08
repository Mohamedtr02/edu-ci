"""Phase A : vérification de l'e-mail, mot de passe oublié, changement de mot de passe et d'adresse, assistance."""
import re
from datetime import timedelta

import pytest

from app.core.time import utcnow
from app.models import AccountToken
from app.services import mailer

PASSWORD = "motdepasse-solide-1"


@pytest.fixture(autouse=True)
def empty_outbox():
    mailer.outbox.clear()


def last_link(to: str) -> str:
    mail = [m for m in mailer.outbox if m["to"] == to][-1]
    return re.search(r"token=([\w-]+)", mail["text"]).group(1)


def test_registration_sends_a_single_use_verification_link(client, make_user):
    student = make_user("student", verified=False)
    email = student.user["email"]
    assert student.user["email_verified"] is False and "Confirme ton adresse" in mailer.outbox[-1]["subject"]
    # Avant confirmation : plateforme fermée, seul le compte reste accessible (renvoi du lien, déconnexion)
    r = student.post("/classes/join", {"code": "ABCDEF"})
    assert r.status_code == 403 and "Confirme d'abord ton adresse" in r.json()["detail"]
    assert student.get("/progress").status_code == 403 and student.get("/courses").status_code == 403
    assert student.get("/auth/me").status_code == 200
    # Renvoi : l'ancien lien est annulé, seul le nouveau marche
    old = last_link(email)
    assert student.post("/auth/resend-verification").status_code == 202
    new = last_link(email)
    assert client.post("/api/v1/auth/verify-email", json={"token": old}).status_code == 400
    assert client.post("/api/v1/auth/verify-email", json={"token": new}).status_code == 200
    assert student.get("/auth/me").json()["email_verified"] is True
    assert client.post("/api/v1/auth/verify-email", json={"token": new}).status_code == 400  # usage unique
    assert student.post("/auth/resend-verification").json()["detail"].startswith("Ton adresse e-mail est déjà")


def test_resend_is_limited(make_user):
    student = make_user("student", verified=False)
    codes = [student.post("/auth/resend-verification").status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


def test_forgot_password_does_not_reveal_accounts_and_revokes_sessions(client, make_user, db):
    parent = make_user("parent")
    email = parent.user["email"]
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "personne@example.com"})
    known = client.post("/api/v1/auth/forgot-password", json={"email": email})
    assert unknown.status_code == known.status_code == 202 and unknown.json() == known.json()
    assert [m["to"] for m in mailer.outbox if "Réinitialise" in m["subject"]] == [email]
    token = last_link(email)
    stored = db.query(AccountToken).filter_by(purpose="reset_password").one()
    assert token not in stored.token_hash and len(stored.token_hash) == 64  # seule l'empreinte est gardée
    assert client.post("/api/v1/auth/reset-password", json={"token": token, "password": "court"}).status_code == 422
    r = client.post("/api/v1/auth/reset-password", json={"token": token, "password": "nouveau-mot-de-passe-1"})
    assert r.status_code == 200
    assert parent.get("/auth/me").status_code == 401  # ancienne session déconnectée
    assert client.post("/api/v1/auth/reset-password", json={"token": token, "password": "encore-un-autre-1"}).status_code == 400
    assert client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": email, "password": "nouveau-mot-de-passe-1"}).status_code == 200
    assert any("a été modifié" in m["subject"] for m in mailer.outbox if m["to"] == email)


def test_expired_reset_link_is_refused(client, make_user, db):
    teacher = make_user("teacher")
    client.post("/api/v1/auth/forgot-password", json={"email": teacher.user["email"]})
    token = last_link(teacher.user["email"])
    row = db.query(AccountToken).filter_by(purpose="reset_password").one()
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    r = client.post("/api/v1/auth/reset-password", json={"token": token, "password": "nouveau-mot-de-passe-1"})
    assert r.status_code == 400 and "expiré" in r.json()["detail"]


def test_forgot_password_requests_are_limited_silently(client, make_user):
    email = make_user("student").user["email"]
    for _ in range(5):
        assert client.post("/api/v1/auth/forgot-password", json={"email": email}).status_code == 202
    assert len([m for m in mailer.outbox if "Réinitialise" in m["subject"]]) == 3


def test_change_password_keeps_this_session_and_logs_out_the_others(client, make_user):
    student = make_user("student")
    email = student.user["email"]
    other = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    assert student.post("/auth/change-password", {"current_password": "faux", "new_password": "nouveau-mot-de-passe-1"}).status_code == 400
    r = student.post("/auth/change-password", {"current_password": PASSWORD, "new_password": "nouveau-mot-de-passe-1"})
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {other}"}).status_code == 401


def test_change_email_needs_the_new_address_confirmed(client, make_user):
    student = make_user("student")
    taken = make_user("parent").user["email"]
    old = student.user["email"]
    assert student.post("/auth/change-email", {"new_email": "nouvelle@example.com", "password": "faux"}).status_code == 400
    assert student.post("/auth/change-email", {"new_email": taken, "password": PASSWORD}).status_code == 409
    assert student.post("/auth/change-email", {"new_email": "nouvelle@example.com", "password": PASSWORD}).status_code == 202
    assert student.get("/auth/me").json()["email"] == old  # rien ne change avant la confirmation
    assert any("Changement d'adresse" in m["subject"] for m in mailer.outbox if m["to"] == old)
    token = last_link("nouvelle@example.com")
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    me = student.get("/auth/me").json()
    assert me["email"] == "nouvelle@example.com" and me["email_verified"] is True
    assert any("a été modifiée" in m["subject"] for m in mailer.outbox if m["to"] == old)
    assert client.post("/api/v1/auth/login", json={"email": "nouvelle@example.com", "password": PASSWORD}).status_code == 200


def test_support_message_reaches_the_inbox_with_reply_to(client):
    payload = {"name": "Awa Koné", "email": "awa@example.com", "topic": "compte", "message": "Je n'ai plus accès à mon adresse e-mail."}
    assert client.post("/api/v1/support", json=payload).status_code == 202
    mail = mailer.outbox[-1]
    assert mail["subject"].startswith("[Assistance] Compte et connexion") and mail["reply_to"] == "awa@example.com"
    assert "plus accès" in mail["text"]
    codes = [client.post("/api/v1/support", json=payload).status_code for _ in range(5)]
    assert codes[-1] == 429
