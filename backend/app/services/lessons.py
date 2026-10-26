"""Leçons LaTeX : droits, versions, publication et exercices.

Règles :
- bibliothèque Edu-CI (owner_id vide) : seul un administrateur la modifie ; un enseignant la publie telle
  quelle ou en fait une copie personnelle ;
- une version est figée : modifier le brouillon n'affecte ni les versions validées ni les publications ;
- les QCM de la version courante deviennent des exercices (correction automatique, examens blancs, tuteur).
"""
import json
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS
from app.models import (
    Attempt,
    ClassMembership,
    Course,
    Exercise,
    Lesson,
    LessonAsset,
    LessonVersion,
    Publication,
    Subject,
    User,
)
from app.services.access import teacher_class_ids
from app.services.latex_lesson import iter_blocks, legacy_to_latex, parse_lesson, search_text, source_hash, template


def is_library(lesson: Lesson) -> bool:
    return lesson.owner_id is None


def can_edit(user: User, lesson: Lesson) -> bool:
    if user.role == "admin":
        return True
    return user.role == "teacher" and lesson.owner_id == user.id


def require_edit(user: User, lesson: Lesson | None) -> Lesson:
    if lesson is None:
        raise HTTPException(status_code=404, detail="Leçon introuvable.")
    if not can_edit(user, lesson):
        if is_library(lesson) and user.role == "teacher":
            raise HTTPException(status_code=403, detail="Les leçons de la bibliothèque Edu-CI ne se modifient pas : fais-en une copie.")
        raise HTTPException(status_code=403, detail="Tu ne peux pas modifier cette leçon.")
    return lesson


def active_assets(db: Session, lesson_id: int) -> dict[str, int]:
    rows = db.execute(
        select(LessonAsset.path, LessonAsset.id).where(LessonAsset.lesson_id == lesson_id, LessonAsset.active.is_(True)).order_by(LessonAsset.id)
    ).all()
    return {path: asset_id for path, asset_id in rows}


def draft_source(db: Session, lesson: Lesson) -> str:
    """Brouillon courant ; à défaut, source de la dernière version ; à défaut, conversion de l'ancienne leçon."""
    if lesson.draft_latex:
        return lesson.draft_latex
    last = db.scalar(select(LessonVersion).where(LessonVersion.lesson_id == lesson.id).order_by(LessonVersion.number.desc()).limit(1))
    if last:
        return last.source_latex
    course = db.get(Course, lesson.course_id)
    subject = db.get(Subject, course.subject_id)
    serie = ", ".join(course.series or [])
    exercises = db.scalars(
        select(Exercise).where(Exercise.lesson_id == lesson.id, Exercise.archived.is_(False)).order_by(Exercise.id)
    ).all()
    if lesson.content.strip() or exercises:
        return legacy_to_latex(
            matiere=subject.name, niveau=LEVELS.get(course.level, course.level), serie=serie, chapitre=course.title,
            lecon=lesson.title, content=lesson.content, exercises=exercises,
        )
    return template(matiere=subject.name, niveau=LEVELS.get(course.level, course.level), serie=serie, chapitre=course.title, lecon=lesson.title)


def create_version(db: Session, lesson: Lesson, user: User, note: str = "") -> LessonVersion:
    from app.services.lesson_files import text_includes  # import local : évite une dépendance circulaire

    src = draft_source(db, lesson)
    assets = active_assets(db, lesson.id)
    parsed = parse_lesson(src, set(assets), text_includes(db, lesson.id))
    errors = [w for w in parsed.warnings if w["level"] == "error"]
    if errors:
        detail = "; ".join(f"ligne {w['line']} : {w['message']}" for w in errors[:5])
        raise HTTPException(status_code=422, detail=f"Corrige d'abord ces erreurs : {detail}")
    digest = source_hash(src, assets)
    last = db.scalar(select(LessonVersion).where(LessonVersion.lesson_id == lesson.id).order_by(LessonVersion.number.desc()).limit(1))
    if last and last.source_hash == digest:
        return last  # rien n'a changé depuis la dernière version
    # Fichiers figés avec la version : images utilisées, fichiers inclus, packages (.sty) et bibliographies.
    used = {
        p: a for p, a in assets.items()
        if p in parsed.images or p in parsed.includes or p.endswith((".sty", ".bib")) or any(b.get("path") == p for b in parsed.blocks)
    }
    version = LessonVersion(
        lesson_id=lesson.id,
        number=(last.number + 1) if last else 1,
        source_latex=src,
        source_hash=digest,
        blocks=parsed.blocks,
        meta=parsed.meta,
        assets=used,
        search_text=search_text(parsed),
        note=note.strip()[:300],
        created_by=user.id,
    )
    db.add(version)
    db.flush()
    return version


def make_current(db: Session, lesson: Lesson, version: LessonVersion) -> None:
    """La version devient celle de référence : titre, mots-clés et exercices de la leçon suivent."""
    meta = version.meta or {}
    lesson.current_version_id = version.id
    if meta.get("lecon"):
        lesson.title = meta["lecon"][:160]
    lesson.alt_titles = meta.get("titres_alternatifs", [])
    lesson.keywords = meta.get("mots_cles", [])
    lesson.source = meta.get("source", "")
    lesson.content = version.search_text
    sync_exercises(db, lesson, version)


def question_fields(b: dict) -> dict | None:
    """Bloc de question LaTeX -> champs d'exercice (corrigé par services/grading.py). None si inutilisable."""
    if b["type"] not in ("qcm", "vraifaux", "numerique", "courte", "etapes"):
        return None
    common = dict(question=b["statement"], explanation=b.get("correction") or "", difficulty=b.get("difficulty", 1))
    if b["type"] == "qcm":
        correct = [i for i, c in enumerate(b["choices"]) if c["correct"]]
        if len(b["choices"]) < 2 or not correct:
            return None
        choices = [c["text"] for c in b["choices"]]
        if len(correct) == 1 and not b.get("multi"):
            return {**common, "kind": "qcm", "choices": choices, "correct_index": correct[0], "answer": None}
        return {**common, "kind": "qcm_multi", "choices": choices, "correct_index": None, "answer": {"correct": correct, "scoring": b.get("scoring", "tout_ou_rien")}}
    if b["type"] == "vraifaux":
        if b.get("answer") not in ("vrai", "faux"):
            return None
        return {**common, "kind": "vrai_faux", "choices": ["Vrai", "Faux"], "correct_index": 0 if b["answer"] == "vrai" else 1, "answer": None}
    if b["type"] == "numerique":
        return {**common, "kind": "numerique", "choices": [], "correct_index": None, "answer": {"value": b["answer"], "tolerance": b.get("tolerance", "0"), "unit": b.get("unit", "")}}
    if b["type"] == "courte":
        if not b.get("accepted"):
            return None
        return {**common, "kind": "courte", "choices": [], "correct_index": None, "answer": {"accepted": b["accepted"]}}
    if b["type"] == "etapes":
        if len(b.get("steps", [])) < 2:
            return None
        return {**common, "kind": "ordre", "choices": b["steps"], "correct_index": None, "answer": {"display": b["display"]}}
    return None


def _answer_key(e) -> tuple:
    """Contenu d'une question indépendamment de l'ordre des choix (mélangés) : mêmes choix, mêmes bonnes réponses."""
    choices = list(e.choices or [])
    if e.kind in ("qcm", "qcm_multi"):
        good = [choices[e.correct_index]] if e.correct_index is not None and e.correct_index < len(choices) else \
            [choices[i] for i in (e.answer or {}).get("correct", []) if i < len(choices)]
        return (tuple(sorted(map(str, choices))), tuple(sorted(map(str, good))), (e.answer or {}).get("scoring"))
    return (tuple(map(str, choices)), e.correct_index, json.dumps(e.answer, sort_keys=True))


def sync_exercises(db: Session, lesson: Lesson, version: LessonVersion) -> None:
    """Questions de la version courante -> exercices. Les exercices retirés sont archivés (l'historique reste).

    Indices : ceux écrits dans le LaTeX font foi (statut « latex ») ; sinon les indices déjà validés sont
    conservés, mais repassent « à revoir » si l'énoncé ou la réponse a changé.
    """
    existing = {e.latex_key: e for e in db.scalars(select(Exercise).where(Exercise.lesson_id == lesson.id)) if e.latex_key}
    for e in db.scalars(select(Exercise).where(Exercise.lesson_id == lesson.id, Exercise.latex_key.is_(None))):
        e.archived = True  # anciennes questions remplacées par celles du source LaTeX
    seen = set()
    for _, b in iter_blocks(version.blocks):  # questions libres et questions des exercices
        fields = question_fields(b)
        if fields is None:
            continue
        fields["group_uid"] = b.get("exercise")
        seen.add(b["key"])
        ex = existing.get(b["key"])
        changed = ex is not None and (any(getattr(ex, k) != fields[k] for k in ("question", "kind")) or _answer_key(ex) != _answer_key(SimpleNamespace(**fields)))
        if b.get("hints"):
            fields.update(hints=b["hints"][:3], hints_status="latex", hint_drafts=None)
        elif ex is not None and ex.hints_status == "latex":
            fields.update(hints=[], hints_status="none")  # indices retirés du LaTeX
        elif ex is not None and changed and ex.hints_status in ("validated", "draft"):
            fields["hints_status"] = "to_review"
        if ex is None:
            db.add(Exercise(lesson_id=lesson.id, course_id=lesson.course_id, latex_key=b["key"], archived=False, **fields))
        else:
            for k, v in fields.items():
                setattr(ex, k, v)
            ex.archived = False
    for key, ex in existing.items():
        if key not in seen:
            ex.archived = True
    db.flush()


def exercise_ids_by_key(db: Session, lesson_id: int) -> dict[str, int]:
    return dict(db.execute(
        select(Exercise.latex_key, Exercise.id).where(Exercise.lesson_id == lesson_id, Exercise.latex_key.is_not(None), Exercise.archived.is_(False))
    ).all())


def unlocked_corrections(db: Session, student_id: int, lesson_id: int, blocks: list) -> set[int]:
    """Corrections détaillées que l'élève peut lire : il a répondu (juste ou non) à toutes les questions liées.
    Une correction sans question liée est consultable à la demande."""
    ids = exercise_ids_by_key(db, lesson_id)
    attempted = set(db.scalars(select(Attempt.exercise_id).where(Attempt.student_id == student_id, Attempt.exercise_id.in_(list(ids.values()) or [0]))))
    out = set()
    for _, b in iter_blocks(blocks, include_corrections=True):
        if b["type"] != "correction":
            continue
        needed = [ids[k] for k in b["questions"] if k in ids]
        if not b["questions"] or (needed and all(e in attempted for e in needed)):
            out.add(b["index"])
    return out


def shared_correction(db: Session, exercise: Exercise) -> int | None:
    """Numéro de la correction détaillée (hors question) qui corrige cet exercice, ou None."""
    lesson = db.get(Lesson, exercise.lesson_id)
    if lesson is None or not lesson.current_version_id or not exercise.latex_key:
        return None
    version = db.get(LessonVersion, lesson.current_version_id)
    for _, b in iter_blocks(version.blocks):
        if b.get("key") == exercise.latex_key and b["type"] in ("qcm", "vraifaux", "numerique", "courte", "etapes"):
            return b.get("shared_correction")
    return None


def reveal_corrections(blocks: list, full: list, unlocked: set[int]) -> list:
    """Remplace, dans les blocs envoyés à l'élève, les corrections débloquées par leur contenu complet."""
    by_index = {b["index"]: b for _, b in iter_blocks(full, include_corrections=True) if b["type"] == "correction"}
    out = []
    for b in blocks:
        if b["type"] == "correction" and b["index"] in unlocked and b["index"] in by_index:
            out.append({**by_index[b["index"]], "locked": False})
        elif b.get("items"):
            out.append({**b, "items": reveal_corrections(b["items"], full, unlocked)})
        else:
            out.append(b)
    return out


def student_class_ids(db: Session, student_id: int) -> list[int]:
    return list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == student_id)))


def visible_version(db: Session, user: User, lesson: Lesson) -> LessonVersion | None:
    """Version qu'un utilisateur peut lire, ou None (leçon non visible). Lève 404 si aucun accès.

    Élève : version publiée par son enseignant (prioritaire), sinon version validée de la bibliothèque.
    """
    if user.role in ("teacher", "admin") and (user.role == "admin" or lesson.owner_id in (None, user.id)):
        if lesson.current_version_id:
            return db.get(LessonVersion, lesson.current_version_id)
        last = db.scalar(select(LessonVersion).where(LessonVersion.lesson_id == lesson.id).order_by(LessonVersion.number.desc()).limit(1))
        return last
    class_ids = student_class_ids(db, user.id) if user.role == "student" else (teacher_class_ids(db, user.id) if user.role == "teacher" else [])
    pub = db.scalar(
        select(Publication).where(Publication.lesson_id == lesson.id, Publication.class_id.in_(class_ids or [0])).order_by(Publication.id.desc()).limit(1)
    )
    if pub:
        return db.get(LessonVersion, pub.version_id)
    if is_library(lesson) and lesson.status == "validated" and lesson.current_version_id:
        return db.get(LessonVersion, lesson.current_version_id)
    if is_library(lesson) and lesson.status == "validated" and lesson.current_version_id is None:
        return None  # ancienne leçon (texte), visible
    raise HTTPException(status_code=404, detail="Leçon introuvable.")


def library_lesson_filter():
    """Leçons visibles dans le catalogue public : bibliothèque, validées."""
    return (Lesson.owner_id.is_(None)) & (Lesson.status == "validated")


def count_lessons(db: Session, course_id: int) -> int:
    return db.scalar(select(func.count(Lesson.id)).where(Lesson.course_id == course_id, library_lesson_filter()))
