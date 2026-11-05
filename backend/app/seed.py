"""Données de démonstration. Idempotent. Refuse de s'exécuter en production."""
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.core.time import today, utcnow
from app.models import (
    Assignment,
    ClassMembership,
    ClassTeacher,
    Course,
    Exercise,
    Lesson,
    OfficialExamDate,
    ParentStudentLink,
    PlanningConstraint,
    SchoolClass,
    Subject,
    User,
    WeeklyGoal,
)
from app.seed_content import COURSES, SUBJECTS
from app.services.preparation import generate_preparations

DEMO_PASSWORD = "Demo12345!"
DEMO_USERS = [
    ("admin@example.com", "Admin Démo", "admin", None),
    ("prof@example.com", "Professeur de maths Démo", "teacher", None),
    ("prof.francais@example.com", "Professeure de français Démo", "teacher", None),
    ("eleve@example.com", "Élève Démo", "student", "3e"),
    ("parent@example.com", "Parent Démo", "parent", None),
]
# Un enseignant = une matière.
DEMO_TEACHER_SUBJECTS = {"prof@example.com": "maths", "prof.francais@example.com": "francais"}


def seed(db: Session, password: str = DEMO_PASSWORD) -> dict:
    if settings.environment == "production":
        raise RuntimeError("Le jeu de données de démonstration est interdit en production.")

    # Matières et cours
    subjects = {s.code: s for s in db.scalars(select(Subject))}
    for code, name in SUBJECTS:
        if code not in subjects:
            subjects[code] = Subject(code=code, name=name)
            db.add(subjects[code])
    db.flush()
    if not db.scalar(select(Course.id).limit(1)):
        for c in COURSES:
            course = Course(subject_id=subjects[c["subject"]].id, level=c["level"], title=c["title"], description=c["description"], validated=False)
            db.add(course)
            db.flush()
            for pos, l in enumerate(c["lessons"], start=1):
                lesson = Lesson(course_id=course.id, title=l["title"], content=l["content"], position=pos)
                db.add(lesson)
                db.flush()
                for e in l["exercises"]:
                    db.add(Exercise(lesson_id=lesson.id, course_id=course.id, hints_status="validated" if e.get("hints") else "none", **e))

    # Utilisateurs
    users: dict[str, User] = {}
    for email, name, role, level in DEMO_USERS:
        u = db.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email, full_name=name, role=role, level=level, password_hash=hash_password(password), email_verified_at=utcnow())
            db.add(u)
        if email in DEMO_TEACHER_SUBJECTS and u.subject_id is None:
            u.subject_id = subjects[DEMO_TEACHER_SUBJECTS[email]].id
        users[email] = u
    db.flush()
    teacher, french_teacher = users["prof@example.com"], users["prof.francais@example.com"]
    student, parent = users["eleve@example.com"], users["parent@example.com"]

    # Classe, lien parent, devoir
    klass = db.scalar(select(SchoolClass).where(SchoolClass.join_code == "DEMO3A"))
    if klass is None:
        klass = SchoolClass(name="3ème A (démo)", level="3e", teacher_id=teacher.id, join_code="DEMO3A", teacher_code="PROF3A")
        db.add(klass)
        db.flush()
    if klass.teacher_code is None:
        klass.teacher_code = "PROF3A"
    for t in (teacher, french_teacher):
        if not db.scalar(select(ClassTeacher.id).where(ClassTeacher.class_id == klass.id, ClassTeacher.teacher_id == t.id)):
            db.add(ClassTeacher(class_id=klass.id, teacher_id=t.id, subject_id=t.subject_id))
    if not db.scalar(select(ClassMembership.id).where(ClassMembership.class_id == klass.id, ClassMembership.student_id == student.id)):
        db.add(ClassMembership(class_id=klass.id, student_id=student.id))
    if not db.scalar(select(ParentStudentLink.id).where(ParentStudentLink.parent_id == parent.id, ParentStudentLink.student_id == student.id)):
        db.add(ParentStudentLink(parent_id=parent.id, student_id=student.id, status="accepted"))
    db.flush()

    if not db.scalar(select(Assignment.id).where(Assignment.class_id == klass.id)):
        thales = db.scalar(select(Course).where(Course.title == "Le théorème de Thalès"))
        a = Assignment(
            class_id=klass.id,
            teacher_id=teacher.id,
            subject_id=subjects["maths"].id,
            course_id=thales.id if thales else None,
            title="Devoir sur le théorème de Thalès",
            description="Calculs de longueurs et démonstration d'un parallélisme.",
            due_at=datetime.combine(today() + timedelta(days=6), time(10, 0)),
            estimated_minutes=90,
            mandatory_prep=True,
            success_criteria="Rédiger proprement, citer le théorème utilisé, vérifier le parallélisme.",
        )
        db.add(a)
        db.flush()
        generate_preparations(db, a, [student.id])

    # Disponibilités de l'élève démo
    if not db.scalar(select(PlanningConstraint.id).where(PlanningConstraint.student_id == student.id)):
        for wd in range(5):
            db.add(PlanningConstraint(student_id=student.id, weekday=wd, start_time=time(8), end_time=time(16), kind="school", label="Cours", created_by=student.id))
            db.add(PlanningConstraint(student_id=student.id, weekday=wd, start_time=time(17), end_time=time(19, 30), kind="available", label="Révisions", created_by=student.id))
        db.add(PlanningConstraint(student_id=student.id, weekday=5, start_time=time(9), end_time=time(12), kind="available", label="Révisions", created_by=student.id))
        db.add(WeeklyGoal(student_id=student.id, sessions_per_week=4, set_by=student.id))

    # Calendrier officiel : aucune date inventée. Les entrées sont « à confirmer » tant qu'un administrateur
    # n'a pas renseigné une source officielle.
    if not db.scalar(select(OfficialExamDate.id).limit(1)):
        year = today().year + 1
        for exam, label in (("BEPC", "BEPC — épreuves écrites"), ("BAC", "Baccalauréat — épreuves écrites")):
            db.add(OfficialExamDate(exam=exam, label=label, session_year=year, status="unconfirmed"))

    db.commit()
    return {"users": [u[0] for u in DEMO_USERS], "password": password, "class_code": klass.join_code, "teacher_code": klass.teacher_code}
