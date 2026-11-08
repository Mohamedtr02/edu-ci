import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS, SERIES, level_label
from app.core.deps import get_current_user, require_roles, require_verified
from app.core.time import utcnow
from app.db.session import get_db
from app.models import (
    Assignment,
    AssignmentPreparation,
    ClassMembership,
    ClassTeacher,
    Lesson,
    MockExam,
    MockExamAttempt,
    School,
    SchoolClass,
    SchoolMember,
    Subject,
    User,
)
from app.services import audit
from app.services.parental import hidden_from_school
from app.services.access import class_student_ids, school_admin_class_ids, school_admin_school_ids, teacher_class_ids, teacher_subject_in_class
from app.services.self_assessments import class_self_assessments
from app.services.preparation import delete_pending_steps, generate_preparations
from app.services.progress import _latest_attempts

router = APIRouter(prefix="/classes", tags=["classes"])

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans caractères ambigus


class ClassIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    level: str
    serie: str | None = None


class JoinIn(BaseModel):
    code: str = Field(min_length=4, max_length=12)


def _new_code(db: Session) -> str:
    for _ in range(20):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not db.scalar(select(SchoolClass.id).where((SchoolClass.join_code == code) | (SchoolClass.teacher_code == code))) \
                and not db.scalar(select(School.id).where(School.teacher_code == code)):
            return code
    raise HTTPException(status_code=503, detail="Impossible de générer un code, réessaie.")


def _teachers(db: Session, class_id: int) -> list[dict]:
    rows = db.execute(
        select(ClassTeacher, User, Subject)
        .join(User, User.id == ClassTeacher.teacher_id)
        .join(Subject, Subject.id == ClassTeacher.subject_id)
        .where(ClassTeacher.class_id == class_id)
        .order_by(Subject.name)
    ).all()
    return [{"teacher_id": u.id, "full_name": u.full_name, "subject_id": s.id, "subject_name": s.name} for _, u, s in rows]


def _class_out(db: Session, c: SchoolClass, *, user: User | None = None, staff: bool) -> dict:
    owner = db.get(User, c.teacher_id)
    out = {
        "id": c.id,
        "name": c.name,
        "level": c.level,
        "serie": c.serie,
        "level_label": level_label(c.level, c.serie),
        "teacher_name": owner.full_name if owner else "",  # professeur principal
        "owner_id": c.teacher_id,
        "teachers": _teachers(db, c.id),
        "member_count": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.class_id == c.id)),
    }
    if staff:  # les codes ne sont jamais montrés aux élèves
        out["join_code"] = c.join_code
        out["teacher_code"] = c.teacher_code
    school = db.get(School, c.school_id) if c.school_id else None
    out["school"] = ({"id": school.id, "name": school.name, "status": c.school_status}
                     if school and school.deleted_at is None else None)
    if user is not None and user.role == "teacher":
        out["is_owner"] = c.teacher_id == user.id
        out["my_subject_id"] = teacher_subject_in_class(db, user.id, c.id)
    if user is not None:
        out["can_manage"] = can_manage(db, user, c)
    return out


def can_manage(db: Session, user: User, c: SchoolClass) -> bool:
    """Gérer la classe (élèves, corbeille, rattachement) : professeur principal, administrateur de son établissement, admin Edu-CI."""
    return user.role == "admin" or c.teacher_id == user.id or c.id in school_admin_class_ids(db, user.id)


def own_class(db: Session, user: User, class_id: int) -> SchoolClass:
    """Classe où l'enseignant intervient, classe de l'établissement qu'il administre, ou toute classe pour un administrateur.
    Une classe dans la corbeille est introuvable."""
    c = db.get(SchoolClass, class_id)
    if c is None or c.deleted_at is not None or (
        user.role != "admin" and c.id not in teacher_class_ids(db, user.id) and c.id not in school_admin_class_ids(db, user.id)
    ):
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    return c


def _require_owner(user: User, c: SchoolClass) -> None:
    if user.role != "admin" and c.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="Seul le professeur principal de la classe peut faire cela.")


def _require_manager(db: Session, user: User, c: SchoolClass) -> None:
    if not can_manage(db, user, c):
        raise HTTPException(status_code=403, detail="Seul le professeur principal ou l'administrateur de l'établissement peut faire cela.")


def _school_view(db: Session, user: User, c: SchoolClass) -> bool:
    """Vue de l'établissement (administrateur qui n'enseigne pas dans la classe) : soumise au choix des parents."""
    return user.role != "admin" and not _teaching(db, user, c)


def _teaching(db: Session, user: User, c: SchoolClass) -> bool:
    """Enseignant de la classe : il voit sa matière. Administrateur (Edu-CI ou établissement) : toute la classe."""
    return user.role == "teacher" and c.id in teacher_class_ids(db, user.id)


def check_level(level: str, serie: str | None) -> str | None:
    if level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    allowed = SERIES.get(level)
    if allowed and serie not in allowed:
        raise HTTPException(status_code=422, detail=f"Choisis la série de la classe : {', '.join(allowed)}.")
    return serie if allowed else None


def new_class(db: Session, data: ClassIn, owner: User) -> SchoolClass:
    """Classe confiée à « owner » (professeur principal), qui y enseigne sa matière."""
    if not owner.subject_id:
        raise HTTPException(status_code=422, detail="Renseigne d'abord la matière que tu enseignes dans ton profil.")
    serie = check_level(data.level, data.serie)
    c = SchoolClass(name=data.name.strip(), level=data.level, serie=serie, teacher_id=owner.id, join_code=_new_code(db))
    db.add(c)
    db.flush()
    c.teacher_code = _new_code(db)
    db.add(ClassTeacher(class_id=c.id, teacher_id=owner.id, subject_id=owner.subject_id))
    return c


@router.post("", status_code=201)
def create_class(data: ClassIn, teacher: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    c = new_class(db, data, teacher)
    db.commit()
    return _class_out(db, c, user=teacher, staff=True)


@router.get("")
def list_classes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "teacher":
        ids = teacher_class_ids(db, user.id)
        rows = db.scalars(select(SchoolClass).where(SchoolClass.id.in_(ids or [0])).order_by(SchoolClass.name))
        return [_class_out(db, c, user=user, staff=True) for c in rows]
    if user.role == "school_admin":
        ids = school_admin_class_ids(db, user.id)
        rows = db.scalars(select(SchoolClass).where(SchoolClass.id.in_(ids or [0])).order_by(SchoolClass.name))
        return [_class_out(db, c, user=user, staff=True) for c in rows]
    if user.role == "admin":
        return [_class_out(db, c, staff=True) for c in db.scalars(select(SchoolClass).where(SchoolClass.deleted_at.is_(None)).order_by(SchoolClass.name))]
    if user.role == "student":
        rows = db.scalars(
            select(SchoolClass)
            .join(ClassMembership, ClassMembership.class_id == SchoolClass.id)
            .where(ClassMembership.student_id == user.id, SchoolClass.deleted_at.is_(None))
        )
        return [_class_out(db, c, staff=False) for c in rows]
    return []


@router.post("/join")
def join_class(data: JoinIn, student: User = Depends(require_roles("student")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    c = db.scalar(select(SchoolClass).where(SchoolClass.join_code == data.code.strip().upper(), SchoolClass.deleted_at.is_(None)))
    if c is None:
        raise HTTPException(status_code=404, detail="Code de classe invalide.")
    if not db.scalar(
        select(ClassMembership.id).where(ClassMembership.class_id == c.id, ClassMembership.student_id == student.id)
    ):
        db.add(ClassMembership(class_id=c.id, student_id=student.id))
        db.flush()
        # parcours de préparation pour les devoirs à venir de la classe
        upcoming = db.scalars(select(Assignment).where(Assignment.class_id == c.id, Assignment.due_at > utcnow()))
        for a in upcoming:
            generate_preparations(db, a, [student.id])
        db.commit()
    return _class_out(db, c, staff=False)


@router.post("/join-as-teacher")
def join_as_teacher(data: JoinIn, teacher: User = Depends(require_roles("teacher")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    """Un collègue rejoint la classe pour SA matière, avec le code enseignant donné par le professeur principal."""
    c = db.scalar(select(SchoolClass).where(SchoolClass.teacher_code == data.code.strip().upper(), SchoolClass.deleted_at.is_(None)))
    if c is None:
        raise HTTPException(status_code=404, detail="Code enseignant invalide.")
    if not teacher.subject_id:
        raise HTTPException(status_code=422, detail="Renseigne d'abord la matière que tu enseignes dans ton profil.")
    mine = db.scalar(select(ClassTeacher).where(ClassTeacher.class_id == c.id, ClassTeacher.teacher_id == teacher.id))
    if mine is None:
        taken = db.scalar(select(ClassTeacher).where(ClassTeacher.class_id == c.id, ClassTeacher.subject_id == teacher.subject_id))
        if taken is not None:
            subject = db.get(Subject, teacher.subject_id)
            other = db.get(User, taken.teacher_id)
            raise HTTPException(
                status_code=409,
                detail=f"La classe a déjà un enseignant de {subject.name} ({other.full_name}). Un seul enseignant par matière.",
            )
        db.add(ClassTeacher(class_id=c.id, teacher_id=teacher.id, subject_id=teacher.subject_id))
        db.commit()
    return _class_out(db, c, user=teacher, staff=True)


@router.delete("/{class_id}/teachers/{teacher_id}", status_code=204)
def remove_teacher(class_id: int, teacher_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    if teacher_id != user.id:
        _require_manager(db, user, c)
    if teacher_id == c.teacher_id:
        raise HTTPException(status_code=400, detail="Le professeur principal ne peut pas quitter sa propre classe.")
    ct = db.scalar(select(ClassTeacher).where(ClassTeacher.class_id == c.id, ClassTeacher.teacher_id == teacher_id))
    if ct is None:
        raise HTTPException(status_code=404, detail="Enseignant introuvable dans cette classe.")
    db.delete(ct)
    db.commit()


# --- Corbeille ---

TRASH_DAYS = 30


@router.get("/trash")
def trash(user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    """Classes supprimées encore récupérables : les miennes, celles de mes établissements, toutes pour l'admin Edu-CI."""
    q = select(SchoolClass).where(SchoolClass.deleted_at.is_not(None)).order_by(SchoolClass.deleted_at.desc())
    if user.role != "admin":
        schools = school_admin_school_ids(db, user.id)
        q = q.where((SchoolClass.teacher_id == user.id) | (SchoolClass.school_id.in_(schools or [0]) & (SchoolClass.school_status == "approved")))
    return [{"id": c.id, "name": c.name, "level_label": level_label(c.level, c.serie),
             "deleted_at": c.deleted_at.isoformat(), "purge_at": (c.deleted_at + timedelta(days=TRASH_DAYS)).isoformat(),
             "member_count": db.scalar(select(func.count(ClassMembership.id)).where(ClassMembership.class_id == c.id))}
            for c in db.scalars(q)]


@router.delete("/{class_id}", status_code=204)
def delete_class(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    """Mise à la corbeille : la classe disparaît pour tous, élèves et travaux compris, et reste restaurable 30 jours."""
    c = own_class(db, user, class_id)
    _require_manager(db, user, c)
    c.deleted_at = utcnow()
    audit.record(db, user, "class.trashed", None, "", target_label=f"Classe {c.name} (n°{c.id})", class_id=c.id)
    db.commit()


@router.post("/{class_id}/restore")
def restore_class(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    c = db.get(SchoolClass, class_id)
    if c is None or c.deleted_at is None:
        raise HTTPException(status_code=404, detail="Classe introuvable dans la corbeille.")
    allowed = user.role == "admin" or c.teacher_id == user.id or (
        c.school_status == "approved" and c.school_id in school_admin_school_ids(db, user.id))
    if not allowed:
        raise HTTPException(status_code=404, detail="Classe introuvable dans la corbeille.")
    c.deleted_at = None
    audit.record(db, user, "class.restored", None, "", target_label=f"Classe {c.name} (n°{c.id})", class_id=c.id)
    db.commit()
    return _class_out(db, c, user=user, staff=True)


# --- Rattachement à un établissement ---

class SchoolLinkIn(BaseModel):
    school_id: int


@router.post("/{class_id}/school")
def attach_school(class_id: int, data: SchoolLinkIn, user: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    """Le professeur principal rattache sa classe à un établissement dont il est membre ; son administrateur valide
    (accepté d'office si le demandeur administre l'établissement)."""
    c = own_class(db, user, class_id)
    _require_owner(user, c)
    school = db.get(School, data.school_id)
    member = db.scalar(select(SchoolMember).where(SchoolMember.school_id == data.school_id, SchoolMember.user_id == user.id,
                                                  SchoolMember.status == "active"))
    if school is None or school.status != "active" or school.deleted_at is not None or member is None:
        raise HTTPException(status_code=404, detail="Établissement introuvable (ou tu n'en es pas encore membre validé).")
    c.school_id = school.id
    c.school_status = "approved" if member.role == "admin" else "pending"
    if c.school_status == "pending":
        from app.services.notifications import notify

        admins = db.scalars(select(SchoolMember.user_id).where(SchoolMember.school_id == school.id, SchoolMember.role == "admin",
                                                               SchoolMember.status == "active"))
        notify(db, list(admins), "Classe à rattacher", f"{user.full_name} demande à rattacher la classe {c.name}.", link="/school")
    audit.record(db, user, "class.school_requested", None, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=school.id,
                 status=c.school_status)
    db.commit()
    return _class_out(db, c, user=user, staff=True)


@router.delete("/{class_id}/school")
def detach_school(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    """Détache la classe : elle redevient indépendante, sans rien perdre (professeur principal ou administrateur de l'établissement)."""
    c = db.get(SchoolClass, class_id)
    if c is None or c.deleted_at is not None or c.school_id is None:
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    in_my_school = c.school_id in school_admin_school_ids(db, user.id)
    if not (user.role == "admin" or c.teacher_id == user.id or in_my_school):
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    audit.record(db, user, "class.school_detached", None, "", target_label=f"Classe {c.name} (n°{c.id})", school_id=c.school_id)
    c.school_id, c.school_status = None, None
    db.commit()
    return {"detail": "Classe détachée de l'établissement."}


@router.get("/{class_id}")
def class_detail(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    members = db.execute(
        select(User.id, User.full_name)
        .join(ClassMembership, ClassMembership.student_id == User.id)
        .where(ClassMembership.class_id == c.id)
        .order_by(User.full_name)
    ).all()
    return {**_class_out(db, c, user=user, staff=True), "members": [{"id": i, "full_name": n} for i, n in members]}


@router.delete("/{class_id}/members/{student_id}", status_code=204)
def remove_member(class_id: int, student_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    _require_manager(db, user, c)
    m = db.scalar(select(ClassMembership).where(ClassMembership.class_id == c.id, ClassMembership.student_id == student_id))
    if m is None:
        raise HTTPException(status_code=404, detail="Élève introuvable dans cette classe.")
    # Les étapes non faites des devoirs de cette classe (et leurs séances prévues) disparaissent :
    # plus de rappels pour une classe quittée. Le travail déjà fait reste dans l'historique.
    delete_pending_steps(db, list(db.scalars(select(Assignment.id).where(Assignment.class_id == c.id))), student_id)
    db.delete(m)
    db.commit()


@router.get("/{class_id}/self-assessments")
def class_self_assessments_route(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    """Auto-évaluations des démonstrations : réussite par critère et détail par élève (matière de l'enseignant)."""
    c = own_class(db, user, class_id)
    subject_id = teacher_subject_in_class(db, user.id, c.id) if _teaching(db, user, c) else None
    exclude = hidden_from_school(db, class_student_ids(db, c.id)) if _school_view(db, user, c) else set()
    return {"demonstrations": class_self_assessments(db, c.id, subject_id, exclude)}


@router.get("/{class_id}/results")
def class_results(class_id: int, user: User = Depends(require_roles("teacher", "school_admin", "admin")), db: Session = Depends(get_db)):
    """Résultats de la classe. Un enseignant ne voit que sa matière ; les administrateurs (Edu-CI, établissement) voient tout."""
    c = own_class(db, user, class_id)
    teaching = _teaching(db, user, c)
    subject_id = teacher_subject_in_class(db, user.id, c.id) if teaching else None
    members = db.scalars(
        select(User).join(ClassMembership, ClassMembership.student_id == User.id).where(ClassMembership.class_id == c.id).order_by(User.full_name)
    ).all()
    hidden = hidden_from_school(db, [m.id for m in members]) if _school_view(db, user, c) else set()
    members = [m for m in members if m.id not in hidden]
    aq = select(Assignment.id).where(Assignment.class_id == c.id)
    eq = select(MockExam.id).where(MockExam.class_id == c.id)
    if teaching:
        aq = aq.where(Assignment.teacher_id == user.id)
        eq = eq.where(MockExam.creator_id == user.id)
    assignment_ids = list(db.scalars(aq))
    exam_ids = list(db.scalars(eq))
    students = []
    wrong_by_lesson: dict[int, int] = {}
    for s in members:
        rows = [r for r in _latest_attempts(db, s.id) if subject_id is None or r[2].subject_id == subject_id]
        correct = sum(1 for a, _, _ in rows if a.is_correct)
        for a, ex, _ in rows:
            if not a.is_correct:
                wrong_by_lesson[ex.lesson_id] = wrong_by_lesson.get(ex.lesson_id, 0) + 1
        preps = db.scalars(
            select(AssignmentPreparation).where(
                AssignmentPreparation.student_id == s.id, AssignmentPreparation.assignment_id.in_(assignment_ids or [0])
            )
        ).all()
        scores = []
        if exam_ids:
            for a in db.scalars(
                select(MockExamAttempt).where(
                    MockExamAttempt.student_id == s.id, MockExamAttempt.exam_id.in_(exam_ids), MockExamAttempt.submitted_at.is_not(None)
                )
            ):
                if a.max_score:
                    scores.append(a.score / a.max_score)
        students.append(
            {
                "id": s.id,
                "full_name": s.full_name,
                "exercises_attempted": len(rows),
                "success_rate": round(correct / len(rows), 2) if rows else None,
                "preps_done": sum(1 for p in preps if p.status == "done"),
                "preps_total": len(preps),
                "mock_exam_average": round(sum(scores) / len(scores), 2) if scores else None,
            }
        )
    hard = []
    for lesson_id, n in sorted(wrong_by_lesson.items(), key=lambda kv: -kv[1])[:5]:
        lesson = db.get(Lesson, lesson_id)
        hard.append({"lesson_id": lesson_id, "lesson_title": lesson.title, "students_in_difficulty": n})
    subject = db.get(Subject, subject_id) if subject_id else None
    return {
        "class": _class_out(db, c, user=user, staff=True),
        "subject": {"id": subject.id, "name": subject.name} if subject else None,
        "students": students,
        "hard_lessons": hard,
        "hidden_by_parents": len(hidden),
    }
