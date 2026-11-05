import secrets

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
    SchoolClass,
    Subject,
    User,
)
from app.services.access import teacher_class_ids, teacher_subject_in_class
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
        if not db.scalar(select(SchoolClass.id).where((SchoolClass.join_code == code) | (SchoolClass.teacher_code == code))):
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
    if user is not None and user.role == "teacher":
        out["is_owner"] = c.teacher_id == user.id
        out["my_subject_id"] = teacher_subject_in_class(db, user.id, c.id)
    return out


def own_class(db: Session, user: User, class_id: int) -> SchoolClass:
    """Classe où l'enseignant intervient (ou toute classe pour un administrateur)."""
    c = db.get(SchoolClass, class_id)
    if c is None or (user.role != "admin" and c.id not in teacher_class_ids(db, user.id)):
        raise HTTPException(status_code=404, detail="Classe introuvable.")
    return c


def _require_owner(user: User, c: SchoolClass) -> None:
    if user.role != "admin" and c.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="Seul le professeur principal de la classe peut faire cela.")


@router.post("", status_code=201)
def create_class(data: ClassIn, teacher: User = Depends(require_roles("teacher")), db: Session = Depends(get_db)):
    if data.level not in LEVELS:
        raise HTTPException(status_code=422, detail="Niveau inconnu.")
    if not teacher.subject_id:
        raise HTTPException(status_code=422, detail="Renseigne d'abord la matière que tu enseignes dans ton profil.")
    allowed = SERIES.get(data.level)
    if allowed and data.serie not in allowed:
        raise HTTPException(status_code=422, detail=f"Choisis la série de la classe : {', '.join(allowed)}.")
    serie = data.serie if allowed else None
    c = SchoolClass(name=data.name.strip(), level=data.level, serie=serie, teacher_id=teacher.id, join_code=_new_code(db))
    db.add(c)
    db.flush()
    c.teacher_code = _new_code(db)
    db.add(ClassTeacher(class_id=c.id, teacher_id=teacher.id, subject_id=teacher.subject_id))
    db.commit()
    return _class_out(db, c, user=teacher, staff=True)


@router.get("")
def list_classes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "teacher":
        ids = teacher_class_ids(db, user.id)
        rows = db.scalars(select(SchoolClass).where(SchoolClass.id.in_(ids or [0])).order_by(SchoolClass.name))
        return [_class_out(db, c, user=user, staff=True) for c in rows]
    if user.role == "admin":
        return [_class_out(db, c, staff=True) for c in db.scalars(select(SchoolClass).order_by(SchoolClass.name))]
    if user.role == "student":
        rows = db.scalars(
            select(SchoolClass)
            .join(ClassMembership, ClassMembership.class_id == SchoolClass.id)
            .where(ClassMembership.student_id == user.id)
        )
        return [_class_out(db, c, staff=False) for c in rows]
    return []


@router.post("/join")
def join_class(data: JoinIn, student: User = Depends(require_roles("student")), _v: User = Depends(require_verified), db: Session = Depends(get_db)):
    c = db.scalar(select(SchoolClass).where(SchoolClass.join_code == data.code.strip().upper()))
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
    c = db.scalar(select(SchoolClass).where(SchoolClass.teacher_code == data.code.strip().upper()))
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
def remove_teacher(class_id: int, teacher_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    if teacher_id != user.id:
        _require_owner(user, c)
    if teacher_id == c.teacher_id:
        raise HTTPException(status_code=400, detail="Le professeur principal ne peut pas quitter sa propre classe.")
    ct = db.scalar(select(ClassTeacher).where(ClassTeacher.class_id == c.id, ClassTeacher.teacher_id == teacher_id))
    if ct is None:
        raise HTTPException(status_code=404, detail="Enseignant introuvable dans cette classe.")
    db.delete(ct)
    db.commit()


@router.get("/{class_id}")
def class_detail(class_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    members = db.execute(
        select(User.id, User.full_name)
        .join(ClassMembership, ClassMembership.student_id == User.id)
        .where(ClassMembership.class_id == c.id)
        .order_by(User.full_name)
    ).all()
    return {**_class_out(db, c, user=user, staff=True), "members": [{"id": i, "full_name": n} for i, n in members]}


@router.delete("/{class_id}/members/{student_id}", status_code=204)
def remove_member(class_id: int, student_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    c = own_class(db, user, class_id)
    _require_owner(user, c)
    m = db.scalar(select(ClassMembership).where(ClassMembership.class_id == c.id, ClassMembership.student_id == student_id))
    if m is None:
        raise HTTPException(status_code=404, detail="Élève introuvable dans cette classe.")
    # Les étapes non faites des devoirs de cette classe (et leurs séances prévues) disparaissent :
    # plus de rappels pour une classe quittée. Le travail déjà fait reste dans l'historique.
    delete_pending_steps(db, list(db.scalars(select(Assignment.id).where(Assignment.class_id == c.id))), student_id)
    db.delete(m)
    db.commit()


@router.get("/{class_id}/self-assessments")
def class_self_assessments_route(class_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Auto-évaluations des démonstrations : réussite par critère et détail par élève (matière de l'enseignant)."""
    c = own_class(db, user, class_id)
    subject_id = teacher_subject_in_class(db, user.id, c.id) if user.role == "teacher" else None
    return {"demonstrations": class_self_assessments(db, c.id, subject_id)}


@router.get("/{class_id}/results")
def class_results(class_id: int, user: User = Depends(require_roles("teacher", "admin")), db: Session = Depends(get_db)):
    """Résultats de la classe. Un enseignant ne voit que sa matière ; l'administrateur voit tout."""
    c = own_class(db, user, class_id)
    subject_id = teacher_subject_in_class(db, user.id, c.id) if user.role == "teacher" else None
    members = db.scalars(
        select(User).join(ClassMembership, ClassMembership.student_id == User.id).where(ClassMembership.class_id == c.id).order_by(User.full_name)
    ).all()
    aq = select(Assignment.id).where(Assignment.class_id == c.id)
    eq = select(MockExam.id).where(MockExam.class_id == c.id)
    if user.role == "teacher":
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
    }
