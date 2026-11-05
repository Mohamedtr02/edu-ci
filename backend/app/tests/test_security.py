"""Phase D : isolation des données, routes protégées, fichiers téléversés, en-têtes, double authentification."""
import io
import re
import zipfile

import pytest

from app.core import totp
from app.core.config import settings
from app.main import app

PASSWORD = "motdepasse-solide-1"
# Routes volontairement publiques (sans connexion).
PUBLIC = {
    "/api/v1/health", "/api/v1/meta", "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/logout",
    "/api/v1/auth/login/mfa", "/api/v1/auth/verify-email", "/api/v1/auth/forgot-password", "/api/v1/auth/reset-password",
    "/api/v1/support", "GET /api/v1/health/db", "GET /api/v1/official-exams",  # santé de la base, calendrier public des examens
    "POST /api/v1/schools/register",  # formulaire public « Inscrire mon établissement »
}


def api_routes():
    # Le schéma OpenAPI liste toutes les routes, y compris celles des routeurs inclus.
    paths = app.openapi()["paths"]
    assert len(paths) > 100, "liste des routes incomplète"
    for path, methods in paths.items():
        if path.startswith("/api/v1"):
            for method in methods:
                yield method.upper(), path, re.sub(r"\{[^}]+\}", "1", path)


def test_every_private_route_requires_a_session(client):
    open_routes = []
    for method, path, url in api_routes():
        if path in PUBLIC or f"{method} {path}" in PUBLIC:
            continue
        r = client.request(method, url, json={})
        if r.status_code != 401:
            open_routes.append(f"{method} {path} → {r.status_code}")
    assert open_routes == []


def test_every_admin_route_refuses_other_profiles(make_user):
    teacher, parent = make_user("teacher"), make_user("parent")
    leaks = []
    for method, path, url in api_routes():
        if not path.startswith("/api/v1/admin"):
            continue
        for actor in (teacher, parent):
            r = actor.client.request(method, url, json={}, headers=actor.headers)
            if r.status_code != 403:
                leaks.append(f"{method} {path} ({actor.user['role']}) → {r.status_code}")
    assert leaks == []


STUDENT_VIEWS = ["/progress", "/revision", "/planning/sessions", "/planning/constraints", "/planning/goal", "/preparations"]


def test_student_data_is_only_visible_to_linked_people(make_user):
    student, other_student = make_user("student"), make_user("student")
    parent, stranger_parent, pending_parent = make_user("parent"), make_user("parent"), make_user("parent")
    teacher, other_teacher = make_user("teacher"), make_user("teacher", subject="francais")
    # parent accepté, parent en attente, enseignant de la classe
    parent.post("/links", {"student_email": student.user["email"]})
    pending_parent.post("/links", {"student_email": student.user["email"]})
    accepted = [l for l in student.get("/links").json() if l["parent_id"] == parent.id][0]
    student.post(f"/links/{accepted['id']}/accept")
    klass = teacher.post("/classes", {"name": "3e A", "level": "3e"}).json()
    assert student.post("/classes/join", {"code": klass["join_code"]}).status_code == 200
    for view in STUDENT_VIEWS:
        url = f"{view}?student_id={student.id}"
        for actor in (other_student, stranger_parent, pending_parent, other_teacher):
            assert actor.get(url).status_code in (403, 404), f"{view} visible par {actor.user['email']}"
        for actor in (parent, teacher):
            assert actor.get(url).status_code == 200, f"{view} refusé à {actor.user['email']}"


def test_a_teacher_cannot_reach_another_teachers_class(make_user):
    owner, intruder, student = make_user("teacher"), make_user("teacher", subject="francais"), make_user("student")
    klass = owner.post("/classes", {"name": "Tle D", "level": "3e"}).json()
    student.post("/classes/join", {"code": klass["join_code"]})
    cid = klass["id"]
    for url in (f"/classes/{cid}", f"/classes/{cid}/results", f"/classes/{cid}/self-assessments"):
        assert intruder.get(url).status_code in (403, 404), url
    assert intruder.delete(f"/classes/{cid}/members/{student.id}").status_code in (403, 404)
    assert all(c["id"] != cid for c in intruder.get("/classes").json())
    assert owner.get(f"/classes/{cid}").status_code == 200


def test_search_parameters_are_not_injectable(make_admin, make_user):
    admin = make_admin()
    make_user("student")
    for q in ("' OR '1'='1", "%' OR 1=1 --", "\"; DROP TABLE users; --"):
        r = admin.get("/admin/accounts", params={"q": q})
        assert r.status_code == 200 and r.json() == []
    assert len(admin.get("/admin/accounts").json()) >= 2  # la table est intacte


def _docx(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("name,data,ok", [
    ("cours.pdf", b"MZ\x90\x00 faux pdf (programme Windows)", False),
    ("cours.pdf", b"%PDF-1.4\n%\xe2\xe3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", True),
    ("cours.docx", b"PK\x03\x04 pas une vraie archive", False),
    ("cours.docx", _docx({"autre.txt": b"x"}), False),
    ("cours.docx", _docx({"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w:document/>"}), True),
    ("notes.txt", b"\x7fELF\x02\x01 binaire", False),
    ("notes.md", "# Titre\n\nTexte accentué".encode(), True),
])
def test_uploaded_documents_are_checked_by_content(make_admin, subject, name, data, ok):
    admin = make_admin()
    r = admin.client.post("/api/v1/documents", headers=admin.headers, files={"file": (name, data)},
                          data={"title": "Essai", "kind": "cours", "subject_id": str(subject)})
    assert (r.status_code == 201) is ok, r.text
    if not ok:
        assert r.status_code == 422 and "refusé" in r.json()["detail"]


@pytest.fixture
def subject():
    from app.tests.conftest import subject_id_for

    return subject_id_for("maths")


def test_security_headers_on_api(client):
    r = client.get("/api/v1/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["cache-control"] == "no-store"


# --- Double authentification ---


def enable_mfa(actor) -> tuple[str, list[str]]:
    secret = actor.post("/auth/2fa/setup", {"password": PASSWORD}).json()["secret"]
    r = actor.post("/auth/2fa/enable", {"code": totp.code_at(secret, totp.current_step())})
    assert r.status_code == 200, r.text
    actor.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return secret, r.json()["recovery_codes"]


def test_totp_matches_the_rfc_reference():
    # RFC 6238, annexe B (SHA-1) : secret "12345678901234567890", T = 59 s → 94287082 (8 chiffres) ; 6 derniers : 287082
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, 59 // 30) == "287082"


def test_mfa_login_flow_with_replay_and_recovery_codes(client, make_user, db):
    teacher = make_user("teacher")
    assert teacher.post("/auth/2fa/enable", {"code": "123456"}).status_code == 400  # pas de secret en attente
    assert teacher.post("/auth/2fa/setup", {"password": "faux"}).status_code == 400
    old_headers = dict(teacher.headers)
    secret, codes = enable_mfa(teacher)
    assert len(codes) == 10 and teacher.get("/auth/me").json()["mfa_enabled"] is True
    assert client.get("/api/v1/auth/me", headers=old_headers).status_code == 401  # sessions ouvertes sans code : fermées
    # le mot de passe seul ne donne plus de session
    r = client.post("/api/v1/auth/login", json={"email": teacher.user["email"], "password": PASSWORD})
    body = r.json()
    assert r.status_code == 200 and body["mfa_required"] and "access_token" not in body
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['mfa_token']}"}).status_code == 401
    # le code déjà utilisé à l'activation est refusé (anti-rejeu)
    used = totp.code_at(secret, totp.current_step())
    assert client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": used}).status_code == 400
    # code de secours : une seule fois
    r = client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": codes[0].upper()})
    assert r.status_code == 200 and r.json()["user"]["id"] == teacher.id
    assert client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": codes[0]}).status_code == 400
    assert teacher.get("/auth/2fa").json()["recovery_left"] == 9


def test_mfa_codes_are_rate_limited(client, make_user):
    student = make_user("student")
    enable_mfa(student)
    token = client.post("/api/v1/auth/login", json={"email": student.user["email"], "password": PASSWORD}).json()["mfa_token"]
    statuses = [client.post("/api/v1/auth/login/mfa", json={"mfa_token": token, "code": "000000"}).status_code for _ in range(6)]
    assert statuses[-1] == 429


def test_admins_must_enable_mfa(make_admin, make_user, monkeypatch, db):
    monkeypatch.setattr(settings, "require_admin_mfa", True)
    admin = make_admin()
    r = admin.get("/admin/accounts")
    assert r.status_code == 403 and "Double authentification" in r.json()["detail"]
    assert admin.get("/auth/2fa").json() == {"enabled": False, "required": True, "recovery_left": 0}
    secret, _ = enable_mfa(admin)
    assert admin.get("/admin/accounts").status_code == 200
    # obligatoire : ne peut pas être désactivée
    r = admin.post("/auth/2fa/disable", {"password": PASSWORD, "code": totp.code_at(secret, totp.current_step() + 1)})
    assert r.status_code == 409
    # un autre administrateur réinitialise après perte du téléphone
    teacher = make_user("teacher")
    enable_mfa(teacher)
    assert admin.post(f"/admin/accounts/{teacher.id}/reset-2fa", {"reason": "Téléphone perdu, identité vérifiée"}).status_code == 200
    assert "access_token" in admin.client.post("/api/v1/auth/login", json={"email": teacher.user["email"], "password": PASSWORD}).json()


def test_user_can_disable_mfa_with_password_and_code(make_user):
    parent = make_user("parent")
    secret, _ = enable_mfa(parent)
    next_code = totp.code_at(secret, totp.current_step() + 1)
    assert parent.post("/auth/2fa/disable", {"password": "faux", "code": next_code}).status_code == 400
    r = parent.post("/auth/2fa/disable", {"password": PASSWORD, "code": next_code})
    assert r.status_code == 200
