from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.time import utcnow
from app.models import Notification, Subject
from app.services.preparation import plan_steps


def next_monday() -> date:
    d = utcnow().date()
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7)


def subject_id(actor, name="Mathématiques"):
    return next(s["id"] for s in actor.get("/subjects").json() if s["name"] == name)


@pytest.fixture
def world(seeded, make_user):
    """Un professeur, sa classe, un élève inscrit, un parent associé."""
    teacher, student, parent = make_user("teacher"), make_user("student"), make_user("parent")
    klass = teacher.post("/classes", {"name": "3ème A", "level": "3e"}).json()
    student.post("/classes/join", {"code": klass["join_code"]})
    parent.post("/links", {"student_email": student.user["email"]})
    student.post(f"/links/{student.get('/links').json()[0]['id']}/accept")
    return {"teacher": teacher, "student": student, "parent": parent, "klass": klass, "maths": subject_id(teacher)}


def create_assignment(world, days=6, **extra):
    due = utcnow() + timedelta(days=days)
    payload = {
        "class_id": world["klass"]["id"], "subject_id": world["maths"], "title": "Devoir de Thalès",
        "due_at": due.isoformat(), "mandatory_prep": True, **extra,
    }
    r = world["teacher"].post("/assignments", payload)
    assert r.status_code == 201, r.text
    return r.json(), due


# --- Parcours de préparation -------------------------------------------------------------------


def test_plan_steps_adapts_to_remaining_days():
    d = date(2026, 11, 20)
    assert [k for k, _ in plan_steps(d, d - timedelta(days=10))] == ["diagnostic", "revision", "guided", "targeted", "mini_test", "final"]
    assert plan_steps(d, d - timedelta(days=10))[0][1] == d - timedelta(days=5)
    assert [k for k, _ in plan_steps(d, d - timedelta(days=2))] == ["revision", "mini_test", "final"]
    assert [k for k, _ in plan_steps(d, d)] == ["final"]
    assert plan_steps(d, d + timedelta(days=1)) == []
    for n in range(0, 8):  # jamais deux étapes le même jour, dates croissantes, la dernière = échéance
        steps = plan_steps(d, d - timedelta(days=n))
        dates = [s[1] for s in steps]
        assert dates == sorted(set(dates)) and dates[-1] == d


def test_assignment_generates_preparation_path(world):
    a, due = create_assignment(world, days=6)
    preps = world["student"].get("/preparations").json()
    assert [p["step_key"] for p in preps] == ["diagnostic", "revision", "guided", "targeted", "mini_test", "final"]
    assert preps[0]["scheduled_date"] == (due.date() - timedelta(days=5)).isoformat()
    assert preps[-1]["scheduled_date"] == due.date().isoformat()
    assert all(p["mandatory"] for p in preps)
    short, _ = create_assignment(world, days=2, title="Interrogation surprise")
    assert short["prep_total"] == 3


def test_student_joining_later_gets_preparations(world, make_user):
    create_assignment(world)
    late = make_user("student")
    late.post("/classes/join", {"code": world["klass"]["join_code"]})
    assert len(late.get("/preparations").json()) == 6


def test_assignment_permissions_and_validation(world, make_user):
    t, s = world["teacher"], world["student"]
    payload = {"class_id": world["klass"]["id"], "subject_id": world["maths"], "title": "Devoir", "due_at": (utcnow() + timedelta(days=3)).isoformat()}
    assert s.post("/assignments", payload).status_code == 403
    assert make_user("teacher").post("/assignments", payload).status_code == 404  # pas sa classe
    assert t.post("/assignments", {**payload, "due_at": (utcnow() - timedelta(days=1)).isoformat()}).status_code == 422
    a = t.post("/assignments", payload).json()
    assert make_user("teacher").patch(f"/assignments/{a['id']}", {"title": "Piraté"}).status_code == 404


def test_assignment_change_keeps_done_steps_and_logs_history(world):
    a, due = create_assignment(world, days=6)
    s, t = world["student"], world["teacher"]
    first = s.get("/preparations").json()[0]
    assert s.post(f"/preparations/{first['id']}/complete").json()["status"] == "done"

    new_due = utcnow() + timedelta(days=9)
    r = t.patch(f"/assignments/{a['id']}", {"due_at": new_due.isoformat()})
    assert r.status_code == 200
    preps = s.get("/preparations").json()
    assert len(preps) == 6
    assert sum(1 for p in preps if p["status"] == "done") == 1  # l'étape terminée est conservée
    assert preps[-1]["scheduled_date"] == new_due.date().isoformat()
    detail = s.get(f"/assignments/{a['id']}").json()
    assert len(detail["changes"]) == 1 and "date limite" in detail["changes"][0]["summary"]
    assert t.get(f"/assignments/{a['id']}").json()["students"][0]["prep_done"] == 1


def test_student_and_parent_are_notified(world, db):
    create_assignment(world)
    for who in (world["student"], world["parent"]):
        assert db.scalar(select(Notification).where(Notification.user_id == who.id, Notification.title.like("Nouveau devoir%")))
    assert world["parent"].get("/notifications/unread-count").json()["count"] >= 1
    n = world["student"].get("/notifications").json()[0]
    assert world["student"].post(f"/notifications/{n['id']}/read").status_code == 204
    assert world["parent"].post(f"/notifications/{n['id']}/read").status_code == 404  # pas la sienne


def test_only_owner_completes_preparation(world, make_user):
    create_assignment(world)
    prep = world["student"].get("/preparations").json()[0]
    assert make_user("student").post(f"/preparations/{prep['id']}/complete").status_code == 404
    assert world["parent"].post(f"/preparations/{prep['id']}/complete").status_code == 403
    # le parent peut en revanche consulter
    assert len(world["parent"].get(f"/preparations?student_id={world['student'].id}").json()) == 6


def test_mandatory_preparation_never_blocks_course_access(world):
    create_assignment(world, mandatory_prep=True)
    assert world["student"].get("/courses?level=3e").status_code == 200


def test_reminders_are_sent_once(world, make_admin):
    create_assignment(world, days=1)  # étape « révision » aujourd'hui, échéance demain
    admin = make_admin()
    first = admin.post("/admin/reminders").json()
    assert first["preparations"] >= 1 and first["assignments"] == 1
    second = admin.post("/admin/reminders").json()
    assert second == {"preparations": 0, "assignments": 0, "parents": 0}


# --- Planning manuel ---------------------------------------------------------------------------


def iso(d: date, hhmm: str) -> str:
    return f"{d.isoformat()}T{hhmm}:00"


def test_conflicts_are_reported_not_silent(world):
    s, m = world["student"], next_monday()
    assert s.post("/planning/constraints", {"weekday": 0, "start_time": "08:00", "end_time": "16:00", "kind": "school", "label": "Cours"}).status_code == 201
    r = s.post("/planning/sessions", {"title": "Maths", "start_at": iso(m, "09:00"), "end_at": iso(m, "10:00")})
    assert r.status_code == 409
    assert r.json()["conflicts"][0]["type"] == "constraint" and r.json()["conflicts"][0]["label"] == "Cours"
    assert s.post("/planning/sessions", {"title": "Maths", "start_at": iso(m, "09:00"), "end_at": iso(m, "10:00"), "force": True}).status_code == 201

    assert s.post("/planning/sessions", {"title": "Anglais", "start_at": iso(m, "17:00"), "end_at": iso(m, "18:00")}).status_code == 201
    r = s.post("/planning/sessions", {"title": "Français", "start_at": iso(m, "17:30"), "end_at": iso(m, "18:30")})
    assert r.status_code == 409 and r.json()["conflicts"][0]["type"] == "session"
    # Un créneau contigu est accepté
    assert s.post("/planning/sessions", {"title": "Français", "start_at": iso(m, "18:00"), "end_at": iso(m, "19:00")}).status_code == 201


def test_session_validation(world):
    s, m = world["student"], next_monday()
    assert s.post("/planning/sessions", {"title": "X1", "start_at": iso(m, "10:00"), "end_at": iso(m, "09:00")}).status_code == 422
    assert s.post("/planning/sessions", {"title": "X1", "start_at": iso(m, "08:00"), "end_at": iso(m, "13:00")}).status_code == 422
    over = {"title": "X1", "start_at": iso(m, "23:00"), "end_at": iso(m + timedelta(days=1), "01:00")}
    assert s.post("/planning/sessions", over).status_code == 422
    assert s.post("/planning/constraints", {"weekday": 9, "start_time": "08:00", "end_time": "09:00", "kind": "school"}).status_code == 422
    assert s.post("/planning/constraints", {"weekday": 1, "start_time": "10:00", "end_time": "09:00", "kind": "school"}).status_code == 422


def test_late_flag_and_done_status(world):
    s = world["student"]
    d = utcnow().date() - timedelta(days=1)
    sess = s.post("/planning/sessions", {"title": "Hier", "start_at": iso(d, "10:00"), "end_at": iso(d, "11:00")}).json()
    assert sess["late"] is True
    done = s.patch(f"/planning/sessions/{sess['id']}", {"status": "done"}).json()
    assert done["status"] == "done" and done["late"] is False
    assert s.get("/progress").json()["sessions"]["late"] == 0


def test_session_done_completes_linked_preparation(world):
    create_assignment(world, days=6)
    s = world["student"]
    s.put("/planning/goal", {"sessions_per_week": 3})
    for wd in range(7):
        s.post("/planning/constraints", {"weekday": wd, "start_time": "17:00", "end_time": "20:00", "kind": "available"})
    saved = s.post("/planning/auto", {"dry_run": False}).json()
    linked = next(x for x in saved["sessions"] if x["prep_id"])
    s.patch(f"/planning/sessions/{linked['id']}", {"status": "done"})
    assert next(p for p in s.get("/preparations").json() if p["id"] == linked["prep_id"])["status"] == "done"


# --- Parent ------------------------------------------------------------------------------------


def test_parent_imposed_session_is_protected(world, db):
    p, s, m = world["parent"], world["student"], next_monday()
    r = p.post("/planning/sessions", {"student_id": s.id, "title": "Maths obligatoire", "start_at": iso(m, "17:00"), "end_at": iso(m, "18:00"), "mandatory": True})
    assert r.status_code == 201
    sess = r.json()
    assert sess["source"] == "parent" and sess["mandatory"] is True
    assert db.scalar(select(Notification).where(Notification.user_id == s.id, Notification.title == "Nouveau créneau de travail"))

    assert s.patch(f"/planning/sessions/{sess['id']}", {"start_at": iso(m, "19:00"), "end_at": iso(m, "20:00")}).status_code == 403
    assert s.delete(f"/planning/sessions/{sess['id']}").status_code == 403
    assert s.patch(f"/planning/sessions/{sess['id']}", {"status": "done"}).status_code == 200
    assert s.post(f"/planning/sessions/{sess['id']}/request-change").status_code == 200
    assert db.scalar(select(Notification).where(Notification.user_id == p.id, Notification.title.like("Demande de changement%")))
    # Le parent, lui, peut déplacer
    assert p.patch(f"/planning/sessions/{sess['id']}", {"start_at": iso(m, "19:00"), "end_at": iso(m, "20:00")}).status_code == 200


def test_parent_planning_respects_child_constraints_and_links(world, make_user):
    p, s, m = world["parent"], world["student"], next_monday()
    s.post("/planning/constraints", {"weekday": 0, "start_time": "17:00", "end_time": "19:00", "kind": "activity", "label": "Football"})
    r = p.post("/planning/sessions", {"student_id": s.id, "title": "Maths", "start_at": iso(m, "17:30"), "end_at": iso(m, "18:30")})
    assert r.status_code == 409  # le parent est averti du conflit avec le football
    stranger = make_user("parent")
    body = {"student_id": s.id, "title": "Maths", "start_at": iso(m, "20:00"), "end_at": iso(m, "21:00")}
    assert stranger.post("/planning/sessions", body).status_code == 403
    assert stranger.post("/planning/constraints", {"student_id": s.id, "weekday": 1, "start_time": "10:00", "end_time": "11:00", "kind": "rest"}).status_code == 403
    assert make_user("teacher").post("/planning/sessions", body).status_code == 403


def test_weekly_goal_set_by_parent_is_locked(world):
    p, s = world["parent"], world["student"]
    assert p.put("/planning/goal", {"student_id": s.id, "sessions_per_week": 5}).status_code == 200
    assert s.get("/planning/goal").json() == {"sessions_per_week": 5, "set_by_parent": True}
    assert s.put("/planning/goal", {"sessions_per_week": 1}).status_code == 403


# --- Planning automatique ----------------------------------------------------------------------


def minutes(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def test_auto_plan_requires_availability(world):
    r = world["student"].post("/planning/auto", {})
    assert r.status_code == 422 and "disponibilités" in r.json()["detail"]


def test_auto_plan_is_feasible_and_explained(world):
    create_assignment(world, days=6)
    s = world["student"]
    s.post("/planning/constraints", {"weekday": 0, "start_time": "17:00", "end_time": "18:00", "kind": "activity", "label": "Football"})
    for wd in range(7):
        s.post("/planning/constraints", {"weekday": wd, "start_time": "17:00", "end_time": "20:00", "kind": "available"})
    preps = {p["id"]: p for p in s.get("/preparations").json()}

    preview = s.post("/planning/auto", {"dry_run": True}).json()
    assert preview["saved"] is False and s.get("/planning/sessions").json() == []
    sessions = preview["sessions"]
    assert sessions and all(x["reason"] for x in sessions)  # transparence : chaque séance est expliquée

    by_day: dict[str, list] = {}
    for x in sessions:
        start, end = datetime.fromisoformat(x["start_at"]), datetime.fromisoformat(x["end_at"])
        assert start >= utcnow() - timedelta(minutes=1)
        assert 17 <= start.hour and end.hour * 60 + end.minute <= 20 * 60  # dans la disponibilité
        if start.weekday() == 0:
            assert end.time() <= datetime.strptime("17:00", "%H:%M").time() or start.time() >= datetime.strptime("18:00", "%H:%M").time()
        if x["prep_id"]:  # jamais après la date prévue pour l'étape
            assert start.date() <= date.fromisoformat(preps[x["prep_id"]]["scheduled_date"])
        by_day.setdefault(start.date().isoformat(), []).append((start, end))
    for slots in by_day.values():
        slots.sort()
        assert sum((e - st).total_seconds() / 60 for st, e in slots) <= 180
        for (_, e1), (s2, _) in zip(slots, slots[1:]):
            assert s2 >= e1 + timedelta(minutes=10)  # pauses entre séances

    saved = s.post("/planning/auto", {"dry_run": False}).json()
    assert saved["saved"] is True and len(saved["sessions"]) == len(sessions)
    again = s.post("/planning/auto", {"dry_run": False}).json()
    assert [x for x in again["sessions"] if x["prep_id"]] == []  # pas de doublons


def test_auto_plan_reports_unplaced_instead_of_overloading(world):
    create_assignment(world, days=6)
    s = world["student"]
    # Une seule petite plage par semaine : impossible de tout placer
    s.post("/planning/constraints", {"weekday": (utcnow().weekday() + 1) % 7, "start_time": "17:00", "end_time": "17:30", "kind": "available"})
    res = s.post("/planning/auto", {"dry_run": True}).json()
    assert res["unplaced"] and all(u["reason"] for u in res["unplaced"])


def test_auto_plan_adds_revisions_for_weekly_goal(world):
    s = world["student"]
    for wd in range(7):
        s.post("/planning/constraints", {"weekday": wd, "start_time": "17:00", "end_time": "20:00", "kind": "available"})
    res = s.post("/planning/auto", {"weekly_goal": 3, "dry_run": True}).json()
    assert len(res["sessions"]) == 3
    assert all(x["source"] == "auto" and x["title"].startswith("Révision de") for x in res["sessions"])


# --- Examens officiels -------------------------------------------------------------------------


def test_official_exam_dates_are_never_invented(seeded, make_user, make_admin, client):
    listed = client.get("/api/v1/official-exams").json()
    assert listed and all(e["is_official"] is False and e["date_start"] is None for e in listed)
    admin = make_admin()
    base = {"exam": "BEPC", "label": "BEPC — épreuves écrites", "session_year": 2027}
    # Confirmée = date + source officielle obligatoires
    assert admin.post("/official-exams", {**base, "status": "confirmed", "date_start": "2027-06-01"}).status_code == 422
    assert admin.post("/official-exams", {**base, "status": "confirmed", "source_url": "https://example.org/x"}).status_code == 422
    ok = admin.post("/official-exams", {**base, "status": "confirmed", "date_start": "2027-06-01", "source_url": "https://example.org/arrete"})
    assert ok.status_code == 201 and ok.json()["is_official"] is True
    assert admin.post("/official-exams", {**base, "date_start": "2027-06-10", "date_end": "2027-06-01"}).status_code == 422
    assert make_user("teacher").post("/official-exams", base).status_code == 403


def test_official_exam_update_notifies_concerned_level(seeded, make_user, make_admin, db):
    third, other = make_user("student", level="3e"), make_user("student", level="5e")
    admin = make_admin()
    exam = admin.post("/official-exams", {"exam": "BEPC", "label": "BEPC — épreuves écrites", "session_year": 2027}).json()
    r = admin.put(
        f"/official-exams/{exam['id']}",
        {"exam": "BEPC", "label": "BEPC — épreuves écrites", "session_year": 2027, "status": "confirmed", "date_start": "2027-06-01", "source_url": "https://example.org/arrete"},
    )
    assert r.status_code == 200
    assert db.scalar(select(Notification).where(Notification.user_id == third.id, Notification.title.like("BEPC 2027%")))
    assert not db.scalar(select(Notification).where(Notification.user_id == other.id, Notification.title.like("BEPC 2027%")))


# --- Tableaux de bord ---------------------------------------------------------------------------


def test_dashboards(world):
    create_assignment(world)
    s, p, t = world["student"], world["parent"], world["teacher"]
    d = s.get("/dashboard/student").json()
    assert d["assignments"][0]["prep_total"] == 6 and d["unread_notifications"] >= 1
    assert {o["is_official"] for o in d["official_exams"]} <= {True, False}
    parent = p.get("/dashboard/parent").json()
    assert parent["children"][0]["full_name"] == s.user["full_name"]
    assert parent["children"][0]["upcoming_assignments"][0]["prep_total"] == 6
    teacher = t.get("/dashboard/teacher").json()
    assert teacher["classes"][0]["member_count"] == 1 and teacher["upcoming_assignments"][0]["prep_total"] == 6
    res = t.get(f"/classes/{world['klass']['id']}/results").json()
    assert res["students"][0]["preps_total"] == 6
