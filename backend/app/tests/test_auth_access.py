from fastapi.testclient import TestClient

from app.main import app


def test_register_login_me(client, make_user):
    s = make_user("student")
    r = s.get("/auth/me")
    assert r.status_code == 200 and r.json()["role"] == "student"
    r = client.post("/api/v1/auth/login", json={"email": s.user["email"], "password": "motdepasse-solide-1"})
    assert r.status_code == 200
    assert "edu_ci_token" in r.cookies  # cookie de session httpOnly


def test_duplicate_email_and_wrong_password(client, make_user):
    s = make_user("student")
    r = client.post(
        "/api/v1/auth/register",
        json={"email": s.user["email"], "password": "motdepasse-solide-1", "full_name": "Autre", "role": "parent"},
    )
    assert r.status_code == 409
    r = client.post("/api/v1/auth/login", json={"email": s.user["email"], "password": "faux"})
    assert r.status_code == 401


def test_login_rate_limit(client, make_user):
    s = make_user("student")
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"email": s.user["email"], "password": "faux"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": s.user["email"], "password": "faux"}).status_code == 429


def test_student_must_choose_level_and_admin_cannot_self_register(client):
    base = {"email": "a@example.com", "password": "motdepasse-solide-1", "full_name": "Aya Kouassi"}
    assert client.post("/api/v1/auth/register", json={**base, "role": "student"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "role": "admin"}).status_code == 422


def test_requires_authentication():
    anon = TestClient(app)
    assert anon.get("/api/v1/auth/me").status_code == 401
    assert anon.get("/api/v1/courses").status_code == 401
    assert anon.get("/api/v1/dashboard/student").status_code == 401


def test_role_restrictions(make_user):
    student, parent, teacher = make_user("student"), make_user("parent"), make_user("teacher")
    assert student.post("/classes", {"name": "X", "level": "3e"}).status_code == 403
    assert parent.get("/dashboard/student").status_code == 403
    assert teacher.get("/dashboard/parent").status_code == 403
    assert student.get("/admin/users").status_code == 403


def test_parent_link_requires_acceptance(make_user):
    student, parent, other_parent = make_user("student"), make_user("parent"), make_user("parent")
    r = parent.post("/links", {"student_email": student.user["email"]})
    assert r.status_code == 202
    # Même réponse pour une adresse inconnue : pas d'énumération de comptes
    assert parent.post("/links", {"student_email": "inconnu@example.com"}).json() == r.json()
    # Tant que l'élève n'a pas accepté : aucun accès
    assert parent.get(f"/progress?student_id={student.id}").status_code == 403
    link_id = student.get("/links").json()[0]["id"]
    assert student.post(f"/links/{link_id}/accept").status_code == 200
    assert parent.get(f"/progress?student_id={student.id}").status_code == 200
    # Un autre parent n'a jamais accès
    assert other_parent.get(f"/progress?student_id={student.id}").status_code == 403
    # Un parent ne peut pas accepter à la place de l'élève
    assert other_parent.post(f"/links/{link_id}/accept").status_code == 403


def test_student_data_is_private(make_user):
    a, b = make_user("student"), make_user("student")
    assert a.get(f"/progress?student_id={b.id}").status_code == 403
    assert a.get(f"/planning/sessions?student_id={b.id}").status_code == 403
    assert a.get(f"/preparations?student_id={b.id}").status_code == 403


def test_teacher_sees_only_own_students(make_user):
    teacher, other_teacher, student = make_user("teacher"), make_user("teacher"), make_user("student")
    c = teacher.post("/classes", {"name": "3ème B", "level": "3e"}).json()
    assert student.post("/classes/join", {"code": c["join_code"].lower()}).status_code == 200
    assert teacher.get(f"/progress?student_id={student.id}").status_code == 200
    assert other_teacher.get(f"/progress?student_id={student.id}").status_code == 403
    assert other_teacher.get(f"/classes/{c['id']}").status_code == 404
    # le code de classe n'est pas exposé à l'élève
    assert "join_code" not in student.get("/classes").json()[0]


def test_admin_cannot_deactivate_self_and_deactivated_user_loses_access(make_admin, make_user):
    admin, student = make_admin(), make_user("student")
    assert admin.patch(f"/admin/users/{admin.id}", {"is_active": False}).status_code == 400
    assert admin.patch(f"/admin/users/{student.id}", {"is_active": False}).status_code == 200
    assert student.get("/auth/me").status_code == 401


def test_seeded_demo_accounts_can_log_in(client, seeded):
    """Régression : les comptes de démonstration doivent passer la validation d'e-mail du login."""
    from app.seed import DEMO_PASSWORD, DEMO_USERS

    for email, _, role, _ in DEMO_USERS:
        r = client.post("/api/v1/auth/login", json={"email": email, "password": DEMO_PASSWORD})
        assert r.status_code == 200, (email, r.text)
        assert r.json()["user"]["role"] == role
