"""Phase G : autorisations parentales (plage horaire, durée, résultats vus par l'établissement), assistance, indépendants."""
from datetime import datetime, timedelta

from app.core.time import utcnow
from app.models import StudentUsage, SupportRequest
from app.services import parental
from app.tests.test_school_admin import active_head


def linked(make_user):
    parent, student = make_user("parent"), make_user("student")
    parent.post("/links", {"student_email": student.user["email"]})
    link = [l for l in student.get("/links").json() if l["parent_id"] == parent.id][0]
    assert student.post(f"/links/{link['id']}/accept").status_code == 200
    return parent, student


def test_window_helper_handles_midnight():
    at = lambda h, m=0: datetime(2026, 11, 8, h, m)
    assert parental.in_window("08:00", "20:00", at(12)) and not parental.in_window("08:00", "20:00", at(20))
    assert parental.in_window("20:00", "07:00", at(23)) and parental.in_window("20:00", "07:00", at(6, 59))
    assert not parental.in_window("20:00", "07:00", at(12))


def test_parent_sets_time_window_and_daily_limit(make_user, db):
    parent, student = linked(make_user)
    stranger = make_user("parent")
    assert stranger.put(f"/parental/{student.id}", {"daily_minutes": 60}).status_code == 404
    assert parent.put(f"/parental/{student.id}", {"start_time": "08:00"}).status_code == 422  # fin manquante
    assert parent.put(f"/parental/{student.id}", {"daily_minutes": 5}).status_code == 422  # 15 min au minimum
    assert student.get("/progress").status_code == 200
    # plage horaire qui exclut l'heure actuelle
    now = utcnow()
    start, end = (now + timedelta(hours=1)).strftime("%H:%M"), (now + timedelta(hours=2)).strftime("%H:%M")
    assert parental.in_window(start, end, now) is False
    assert parent.put(f"/parental/{student.id}", {"start_time": start, "end_time": end}).status_code == 200
    r = student.get("/progress")
    assert r.status_code == 423 and "plage horaire" in r.json()["detail"]
    # toujours ouverts : compte, état des autorisations, liens avec les parents
    assert student.get("/auth/me").status_code == 200
    status = student.get("/parental/status").json()
    assert status["allowed"] is False and status["windows"] == [[start, end]]
    assert student.get("/links").status_code == 200
    # durée quotidienne atteinte
    parent.put(f"/parental/{student.id}", {"daily_minutes": 30})
    assert student.get("/progress").status_code == 200
    usage = db.query(StudentUsage).filter_by(student_id=student.id).one()
    usage.seconds = 30 * 60
    db.commit()
    r = student.get("/progress")
    assert r.status_code == 423 and "durée" in r.json()["detail"]
    assert parent.get(f"/parental/{student.id}").json()["minutes_used_today"] == 30
    # le parent retire la limite : accès rétabli
    parent.put(f"/parental/{student.id}", {})
    assert student.get("/progress").status_code == 200


def test_usage_counts_only_active_time(make_user, db):
    parent, student = linked(make_user)
    parent.put(f"/parental/{student.id}", {"daily_minutes": 60})
    student.get("/progress")
    usage = db.query(StudentUsage).filter_by(student_id=student.id).one()
    usage.last_seen = utcnow() - timedelta(minutes=2)  # actif il y a 2 min : compté
    db.commit()
    student.get("/progress")
    db.refresh(usage)
    assert 110 <= usage.seconds <= 130
    usage.last_seen = utcnow() - timedelta(hours=1)  # inactif une heure : pas compté
    db.commit()
    student.get("/progress")
    db.refresh(usage)
    assert usage.seconds <= 130


def test_parent_can_hide_results_from_the_school(client, make_admin, make_user):
    head, sid, teacher, _ = active_head(client, make_admin, make_user)
    cid = head.post(f"/schools/{sid}/classes", {"name": "3e A", "level": "3e", "teacher_id": teacher.id}).json()["id"]
    join_code = [c for c in teacher.get("/classes").json() if c["id"] == cid][0]["join_code"]
    parent, student = linked(make_user)
    other = make_user("student")
    for s in (student, other):
        assert s.post("/classes/join", {"code": join_code}).status_code == 200
    parent.put(f"/parental/{student.id}", {"share_results_with_school": False})
    school_view = head.get(f"/classes/{cid}/results").json()
    assert [s["id"] for s in school_view["students"]] == [other.id] and school_view["hidden_by_parents"] == 1
    # l'enseignant de la classe voit toujours l'élève
    assert {s["id"] for s in teacher.get(f"/classes/{cid}/results").json()["students"]} == {student.id, other.id}
    # effectif inchangé dans les statistiques
    assert head.get(f"/schools/{sid}/stats").json()["totals"]["students"] == 2


def test_support_inbox_and_independent_filter(client, make_admin, make_user, db, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "support_email", "assistance@example.com")
    r = client.post("/api/v1/support", json={"name": "Awa", "email": "Awa@Example.com", "topic": "compte",
                                             "message": "Je n'arrive plus à me connecter."})
    assert r.status_code == 202
    admin = make_admin()
    inbox = admin.get("/admin/support").json()
    assert inbox[0]["email"] == "awa@example.com" and inbox[0]["status"] == "open"
    rid = inbox[0]["id"]
    assert make_user("teacher").get("/admin/support").status_code == 403
    answered = admin.post(f"/admin/support/{rid}/reply", {"message": "Utilise « Mot de passe oublié »."}).json()
    assert answered["status"] == "answered" and answered["answered_by"] == "Admin"
    assert admin.get("/admin/support").json() == []  # plus dans les demandes ouvertes
    assert admin.post(f"/admin/support/{rid}/status?status=closed").json()["status"] == "closed"
    assert db.get(SupportRequest, rid).reply.startswith("Utilise")
    # sauvegardes : sans jeton configuré, la page l'indique sans erreur
    assert admin.get("/admin/backups").json()["configured"] is False
    # indépendants
    head, sid, member, _ = active_head(client, make_admin, make_user)
    alone = make_user("teacher", subject="francais")
    ids = {u["id"] for u in admin.get("/admin/accounts?scope=independent&role=teacher").json()}
    assert alone.id in ids and member.id not in ids


def test_email_diagnostic_never_shows_secrets(make_admin, make_user, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "smtp_password", "secret-qui-ne-doit-pas-sortir")
    admin = make_admin()
    cfg = admin.get("/admin/email").json()
    assert cfg["smtp_password_set"] is True and "secret-qui-ne-doit-pas-sortir" not in str(cfg)
    assert admin.post("/admin/email/test").json()["ok"] is True  # mode test : boîte locale
    assert make_user("teacher").post("/admin/email/test").status_code == 403
